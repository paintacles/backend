"""Catalog routes: HTTP translation only — no queries, no business rules.

Every write requires the admin role. Reads are public but role-aware: admins
see every product in full; everyone else sees only active products, in the
storefront view (no provider ids, cost, safety raw, or sync internals).
"""

from typing import NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import SUPPORTED_CURRENCIES
from core.db import get_db
from core.dependencies import admin_session_is_live, require_admin, require_customer
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import Role, TokenPayload, verify_token
from domains.catalog import artwork_service, repository, service
from domains.catalog.artwork_schemas import (
    ArtworkResponse,
    OrderArtworkResponse,
    UploadGrantRequest,
    UploadGrantResponse,
)
from domains.catalog.errors import (
    BelowCostError,
    CollectionChangeUnconfirmedError,
    CollectionNotFoundError,
    GrantExpiredError,
    GrantNotFoundError,
    GrantRejectedError,
    IllegalStatusTransitionError,
    ImageVariantMismatchError,
    InvalidVariantError,
    MemberNotFoundError,
    MemberOrderMismatchError,
    PositionConflictError,
    PriceChangeUnconfirmedError,
    ProductArchivedError,
    ProductNotFoundError,
    ProductNotSellableError,
    ProviderOwnedFieldError,
    SkuConflictError,
    SlugConflictError,
    UploadMissingError,
    VariantNotDeletableError,
    VariantNotFoundError,
    VariantOrderMismatchError,
)
from domains.catalog.models import ProductStatus
from domains.catalog.schemas import (
    CollectionCreate,
    CollectionMemberAdd,
    CollectionMemberOrder,
    CollectionMemberResponse,
    CollectionResponse,
    CollectionUpdate,
    ImageCreate,
    ImageResponse,
    PriceChangeResponse,
    ProductCreate,
    ProductResponse,
    ProductUpdate,
    VariantAdd,
    VariantOrder,
    VariantResponse,
    VariantUpdate,
)
from domains.orders.errors import OrderNotFoundError
from shared.fx import FxRate
from shared.storage import r2

router = APIRouter(prefix="/catalog", tags=["catalog"])


def _error(status_code: int, code: str, message: str) -> AppError:
    return AppError(status_code=status_code, code=code, message=message)


async def _optional_admin(request: Request, db: AsyncSession) -> TokenPayload | None:
    """Best-effort admin identity for role-aware reads. Never raises:
    missing/invalid tokens, and admin tokens whose session ended, read as public."""
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    try:
        payload = verify_token(token)
    except Exception:  # noqa: BLE001 — any token problem reads as public
        return None
    if payload.role != Role.ADMIN or not await admin_session_is_live(db, payload):
        return None
    return payload


class _Fx(NamedTuple):
    currency: str
    rate: FxRate | None


async def storefront_currency(currency: str = "USD", db: AsyncSession = Depends(get_db)) -> _Fx:
    """`?currency=` for storefront reads: validated, with its rate loaded (None for USD).
    A supported currency without a rate is not an error: the page renders with every
    variant unavailable (`currency_unavailable`), so the UI can say so."""
    code = currency.strip().upper()
    if code not in SUPPORTED_CURRENCIES:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "unsupported_currency",
            f"unsupported currency: {currency[:8]}",
            field="currency",
        )
    return _Fx(code, None if code == "USD" else await repository.get_rate(db, code))


def _view(product, is_admin: bool, fx: _Fx | None = None):
    """Admins see the full product; everyone else gets the storefront view
    (no provider ids, cost, safety raw, or sync internals)."""
    if is_admin:
        return product
    from domains.catalog import printify_sync

    fx = fx or _Fx("USD", None)
    return printify_sync.present_public(product, fx.rate, fx.currency)


def _require_visible(product, is_admin: bool, ref: object) -> None:
    """Drafts and archived products do not exist for the public: 404, the same
    answer as an unknown id, so nothing about unpublished work leaks."""
    if not is_admin and product.status != ProductStatus.ACTIVE:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", f"product not found: {ref}")


@router.post("/products", response_model=ProductResponse, status_code=201)
@limit("default")
async def create_product(
    request: Request,
    body: ProductCreate,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    _ = payload
    try:
        return await service.create(db, body)
    except SlugConflictError as exc:
        raise _error(status.HTTP_409_CONFLICT, "slug_conflict", str(exc)) from exc
    except (SkuConflictError, PositionConflictError) as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_conflict", str(exc)) from exc


@router.get("/products", response_model=PaginatedResponse[ProductResponse | dict])
@limit("default")
async def list_products(
    request: Request,
    params: PaginationParams = Depends(pagination),
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    # Resolved once: _optional_admin verifies a JWT, and the public view must
    # also exclude non-active products from the items AND the total.
    is_admin = await _optional_admin(request, db) is not None
    items, total = await service.list_products(
        db, params.page, params.page_size, None if is_admin else ProductStatus.ACTIVE
    )
    return PaginatedResponse.build([_view(p, is_admin, fx) for p in items], total, params)


# NOTE: slug route precedes the UUID route — Starlette skips non-matching
# converters, but explicit order removes all doubt.
@router.get("/products/slug/{slug}", response_model=ProductResponse | dict)
@limit("default")
async def get_product_by_slug(
    request: Request,
    slug: str,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    is_admin = await _optional_admin(request, db) is not None
    try:
        product = await service.get_by_slug(db, slug)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    _require_visible(product, is_admin, slug)
    return _view(product, is_admin, fx)


@router.get("/products/slug/{slug}/storefront", response_model=dict)
@limit("default")
async def get_product_storefront(
    request: Request,
    slug: str,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
) -> dict:
    """Customer-safe view: options/size_guide/variants/images only.

    Provider ids, cost, safety raw, and sync internals never leave the
    server here (see printify_sync.present_public). Non-active products 404.
    """
    _ = request
    from domains.catalog import printify_sync

    try:
        product = await service.get_by_slug(db, slug)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    if product.status != ProductStatus.ACTIVE:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", slug)
    return printify_sync.present_public(product, fx.rate, fx.currency)


@router.get("/products/{product_id}", response_model=ProductResponse | dict)
@limit("default")
async def get_product(
    request: Request,
    product_id: UUID,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    is_admin = await _optional_admin(request, db) is not None
    try:
        product = await service.get_by_id(db, product_id)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    _require_visible(product, is_admin, product_id)
    return _view(product, is_admin, fx)


@router.patch("/products/{product_id}", response_model=ProductResponse)
@limit("default")
async def update_product(
    request: Request,
    product_id: UUID,
    body: ProductUpdate,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    _ = payload
    try:
        return await service.update(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc


@router.post("/products/{product_id}/publish", response_model=ProductResponse)
@limit("default")
async def publish_product(
    request: Request,
    product_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    _ = payload
    try:
        return await service.transition(db, product_id, ProductStatus.ACTIVE)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except IllegalStatusTransitionError as exc:
        raise _error(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc
    except ProductNotSellableError as exc:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="product_not_sellable",
            message=str(exc),
            meta={"reasons": exc.reasons},
        ) from exc


@router.post("/products/{product_id}/archive", response_model=ProductResponse)
@limit("default")
async def archive_product(
    request: Request,
    product_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    _ = payload
    try:
        return await service.transition(db, product_id, ProductStatus.ARCHIVED)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except IllegalStatusTransitionError as exc:
        raise _error(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc


@router.delete("/products/{product_id}", status_code=204)
@limit("default")
async def delete_product(
    request: Request,
    product_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    _ = payload
    try:
        await service.delete_draft(db, product_id)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except IllegalStatusTransitionError as exc:
        raise _error(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc


@router.post("/products/{product_id}/images", response_model=ImageResponse, status_code=201)
@limit("default")
async def add_image(
    request: Request,
    product_id: UUID,
    body: ImageCreate,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ImageResponse:
    _ = request
    _ = payload
    try:
        return await service.add_image(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ImageVariantMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "image_variant_mismatch", str(exc)
        ) from exc


@router.post("/products/{product_id}/images/renditions", status_code=202)
@limit("default")
async def rebuild_renditions(
    request: Request,
    product_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Rebuild the resized copies of every image of a product (for example after changing the
    configured widths, or to retry images that failed)."""
    _ = request
    _ = payload
    try:
        return {"queued": await service.requeue_renditions(db, product_id)}
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc


@router.post("/products/{product_id}/variants", response_model=VariantResponse, status_code=201)
@limit("default")
async def add_variant(
    request: Request,
    product_id: UUID,
    body: VariantAdd,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> VariantResponse:
    _ = request
    _ = payload
    try:
        return await service.add_variant(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ProductArchivedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_archived", str(exc)) from exc
    except (SkuConflictError, PositionConflictError) as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_conflict", str(exc)) from exc


@router.put("/products/{product_id}/variants/order", response_model=list[VariantResponse])
@limit("default")
async def reorder_variants(
    request: Request,
    product_id: UUID,
    body: VariantOrder,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[VariantResponse]:
    """Set the complete display order. `variant_ids` must list every variant once."""
    _ = request
    _ = payload
    try:
        return await service.reorder_variants(db, product_id, body.variant_ids)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ProductArchivedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_archived", str(exc)) from exc
    except VariantOrderMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "variant_order_mismatch", str(exc)
        ) from exc


@router.patch("/variants/{variant_id}", response_model=VariantResponse)
@limit("default")
async def update_variant(
    request: Request,
    variant_id: UUID,
    body: VariantUpdate,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> VariantResponse:
    _ = request
    try:
        return await service.update_variant(db, variant_id, body, actor=f"admin:{payload.sub}")
    except VariantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "variant_not_found", str(exc)) from exc
    except ProductArchivedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_archived", str(exc)) from exc
    except PositionConflictError as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_conflict", str(exc)) from exc
    except ProviderOwnedFieldError as exc:
        raise AppError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="provider_owned_field",
            message=str(exc),
            field=exc.field,
        ) from exc
    except PriceChangeUnconfirmedError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc
    except BelowCostError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "below_cost", str(exc)) from exc
    except ProductNotSellableError as exc:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="product_not_sellable",
            message=str(exc),
            meta={"reasons": exc.reasons},
        ) from exc
    except InvalidVariantError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_variant", str(exc)) from exc


@router.delete("/variants/{variant_id}", status_code=204)
@limit("default")
async def delete_variant(
    request: Request,
    variant_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    _ = payload
    try:
        await service.delete_variant(db, variant_id)
    except VariantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "variant_not_found", str(exc)) from exc
    except VariantNotDeletableError as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_not_deletable", str(exc)) from exc


@router.get(
    "/variants/{variant_id}/price-history", response_model=PaginatedResponse[PriceChangeResponse]
)
@limit("default")
async def variant_price_history(
    request: Request,
    variant_id: UUID,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[PriceChangeResponse]:
    """Who changed this variant's price, when, why, and from what to what."""
    _ = request
    _ = payload
    try:
        items, total = await service.price_history(db, variant_id, params.page, params.page_size)
    except VariantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "variant_not_found", str(exc)) from exc
    return PaginatedResponse.build(items, total, params)


@router.post("/variants/{variant_id}/artwork", response_model=ArtworkResponse, status_code=201)
@limit("default")
async def upload_artwork(
    request: Request,
    variant_id: UUID,
    file: UploadFile = File(...),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ArtworkResponse:
    _ = request
    _ = payload
    # Bounded read: never pull more than one byte past the limit into memory.
    data = await file.read(r2.MAX_BYTES + 1)
    if len(data) > r2.MAX_BYTES:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "artwork_rejected",
            f"file too large: max {r2.MAX_BYTES} bytes",
        )
    content_type = file.content_type or "application/octet-stream"
    try:
        return await artwork_service.upload_asset(db, "variant", variant_id, data, content_type)
    except VariantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "variant_not_found", str(exc)) from exc
    except r2.StorageUnavailableError as exc:
        raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_unavailable", str(exc)) from exc
    except r2.StorageError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "artwork_rejected", str(exc)) from exc


@router.get("/orders/{order_id}/artwork", response_model=list[OrderArtworkResponse])
@limit("default")
async def order_artwork(
    request: Request,
    order_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> list[OrderArtworkResponse]:
    _ = request
    try:
        return await artwork_service.list_order_artwork(db, UUID(payload.sub), order_id)
    except OrderNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "order_not_found", str(exc)) from exc


@router.post("/collections", response_model=CollectionResponse, status_code=201)
@limit("default")
async def create_collection(
    request: Request,
    body: CollectionCreate,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionResponse:
    _ = request
    _ = payload
    try:
        return await service.create_collection(db, body)
    except SlugConflictError as exc:
        raise _error(status.HTTP_409_CONFLICT, "slug_conflict", str(exc)) from exc


@router.get("/collections", response_model=PaginatedResponse[CollectionResponse])
@limit("default")
async def list_collections(
    request: Request,
    params: PaginationParams = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[CollectionResponse]:
    _ = request
    items, total = await service.list_collections(db, params.page, params.page_size)
    return PaginatedResponse.build(items, total, params)


@router.get("/collections/slug/{slug}", response_model=CollectionResponse)
@limit("default")
async def get_collection_by_slug(
    request: Request, slug: str, db: AsyncSession = Depends(get_db)
) -> CollectionResponse:
    _ = request
    try:
        return await service.get_collection_by_slug(db, slug)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc


@router.get("/collections/{collection_id}", response_model=CollectionResponse)
@limit("default")
async def get_collection(
    request: Request, collection_id: UUID, db: AsyncSession = Depends(get_db)
) -> CollectionResponse:
    _ = request
    try:
        return await service.get_collection(db, collection_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc


@router.get(
    "/collections/{collection_id}/products",
    response_model=PaginatedResponse[ProductResponse | dict],
)
@limit("default")
async def list_collection_products(
    request: Request,
    collection_id: UUID,
    params: PaginationParams = Depends(pagination),
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """The collection's products. Like every product read: admins see all of them
    in full, everyone else only active products in the storefront view."""
    is_admin = await _optional_admin(request, db) is not None
    try:
        collection = await service.get_collection(db, collection_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    items, total = await service.collection_products(
        db, collection, params.page, params.page_size, None if is_admin else ProductStatus.ACTIVE
    )
    return PaginatedResponse.build([_view(p, is_admin, fx) for p in items], total, params)


@router.post(
    "/collections/{collection_id}/products",
    response_model=CollectionMemberResponse,
    status_code=201,
)
@limit("default")
async def add_collection_product(
    request: Request,
    response: Response,
    collection_id: UUID,
    body: CollectionMemberAdd,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionMemberResponse:
    """Pin a product to a collection (a rule-driven one becomes a hybrid). 201 when added,
    200 if it was already in. Without `position` it goes after the last member."""
    _ = request
    _ = payload
    try:
        member, created = await service.add_member(
            db, collection_id, body.product_id, body.position
        )
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return member


@router.delete("/collections/{collection_id}/products/{product_id}", status_code=204)
@limit("default")
async def remove_collection_product(
    request: Request,
    collection_id: UUID,
    product_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    _ = payload
    try:
        await service.remove_member(db, collection_id, product_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except MemberNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "member_not_found", str(exc)) from exc


@router.put(
    "/collections/{collection_id}/products/order", response_model=list[CollectionMemberResponse]
)
@limit("default")
async def reorder_collection_products(
    request: Request,
    collection_id: UUID,
    body: CollectionMemberOrder,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[CollectionMemberResponse]:
    """Set the complete order of the pinned members. `product_ids` must list every pinned
    member once; products a rule adds are not members and follow the pinned ones."""
    _ = request
    _ = payload
    try:
        return await service.reorder_members(db, collection_id, body.product_ids)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except MemberOrderMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "member_order_mismatch", str(exc)
        ) from exc


@router.patch("/collections/{collection_id}", response_model=CollectionResponse)
@limit("default")
async def update_collection(
    request: Request,
    collection_id: UUID,
    body: CollectionUpdate,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionResponse:
    """Rename, re-slug, or change the rule (null removes it). A rule change that would add or
    drop live products answers 409 `collection_change_unconfirmed` with the counts in `meta`;
    repeat it with `confirm: true` to apply. Old slugs stop resolving."""
    _ = request
    _ = payload
    try:
        return await service.update_collection(db, collection_id, body)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except SlugConflictError as exc:
        raise _error(status.HTTP_409_CONFLICT, "slug_conflict", str(exc)) from exc
    except CollectionChangeUnconfirmedError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT, "collection_change_unconfirmed", str(exc), meta=exc.meta
        ) from exc


@router.delete("/collections/{collection_id}", status_code=204)
@limit("default")
async def delete_collection(
    request: Request,
    collection_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete the collection and its pinned members; the products are untouched."""
    _ = request
    _ = payload
    try:
        await service.delete_collection(db, collection_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc


@router.post("/media/upload-grant", response_model=UploadGrantResponse)
@limit("default")
async def upload_grant(
    request: Request,
    body: UploadGrantRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> UploadGrantResponse:
    """Signed PUT URL so a browser can send large artwork straight to storage.

    The object is not artwork until `POST /media/upload-grant/{id}/finalize`
    inspects it. The client must send the same Content-Type it asked for.
    """
    _ = request
    try:
        grant, url = await artwork_service.create_grant(
            db, body.variant_id, body.content_type, actor=f"admin:{payload.sub}"
        )
    except VariantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "variant_not_found", str(exc)) from exc
    except r2.StorageUnavailableError as exc:
        raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_unavailable", str(exc)) from exc
    except r2.StorageError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "artwork_rejected", str(exc)) from exc
    return UploadGrantResponse(
        grant_id=grant.id,
        storage_key=grant.storage_key,
        upload_url=url,
        expires_at=grant.expires_at,
        max_bytes=r2.MAX_BYTES,
    )


@router.post("/media/upload-grant/{grant_id}/finalize", response_model=ArtworkResponse)
@limit("default")
async def finalize_upload(
    request: Request,
    response: Response,
    grant_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ArtworkResponse:
    """Inspect an uploaded object and register it as the variant's newest artwork.

    201 when a revision was created, 200 when the grant was already finalized or
    the bytes are already the variant's current artwork.
    """
    _ = request
    _ = payload
    try:
        asset, created = await artwork_service.finalize_grant(db, grant_id)
    except GrantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "grant_not_found", str(exc)) from exc
    except GrantExpiredError as exc:
        raise _error(status.HTTP_410_GONE, "grant_expired", str(exc)) from exc
    except GrantRejectedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "grant_rejected", str(exc)) from exc
    except UploadMissingError as exc:
        raise _error(status.HTTP_409_CONFLICT, "upload_missing", str(exc)) from exc
    except r2.StorageUnavailableError as exc:
        raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_unavailable", str(exc)) from exc
    except r2.StorageError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "artwork_rejected", str(exc)) from exc
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return asset
