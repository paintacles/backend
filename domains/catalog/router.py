"""Catalog routes: HTTP translation only — no queries, no business rules.

Every write requires the admin role. Reads are public but role-aware: admins
see every product in full; everyone else sees only active products, in the
storefront view (no provider ids, cost, safety raw, or sync internals).
"""

from typing import Literal, NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import SUPPORTED_CURRENCIES
from core.db import get_db
from core.dependencies import admin_session_is_live, require_admin
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import Role, TokenPayload, verify_token
from domains.admin import audit
from domains.admin.deps import current_admin
from domains.admin.models import Admin
from domains.catalog import artwork_service, repository, search_service, service
from domains.catalog.artwork_schemas import (
    ProductArtworkResponse,
    UploadGrantRequest,
    UploadGrantResponse,
)
from domains.catalog.errors import (
    BelowCostError,
    CollectionChangeUnconfirmedError,
    CollectionHasNoRuleError,
    CollectionNotFoundError,
    ExclusionNotFoundError,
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
    ProductInHighlightsError,
    ProductIsExcludedError,
    ProductIsPinnedError,
    ProductNotFoundError,
    ProductNotSellableError,
    ProviderOwnedFieldError,
    SkuConflictError,
    UploadMissingError,
    VariantNotDeletableError,
    VariantNotFoundError,
    VariantOrderMismatchError,
)
from domains.catalog.models import ProductStatus
from domains.catalog.product_types import ProductType, canonical_option_name
from domains.catalog.schemas import (
    INT4_MAX,
    ArchiveRequest,
    CollectionCreate,
    CollectionExclusionAdd,
    CollectionExclusionResponse,
    CollectionImageSet,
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
    PublicProductResponse,
    SearchInsightsResponse,
    SearchResponse,
    SuggestResponse,
    VariantAdd,
    VariantOrder,
    VariantResponse,
    VariantUpdate,
)
from domains.catalog.search_repository import InvalidFilterError, SearchFilters
from shared import handles
from shared.colour_family import FAMILIES as COLOUR_FAMILIES
from shared.fx import FxRate
from shared.storage import r2

router = APIRouter(prefix="/catalog", tags=["catalog"])

# What a product's print file may weigh when it is posted to the API itself (the body is read
# into memory). core.middleware.ARTWORK_BODY_LIMIT is this plus multipart framing.
MAX_INLINE_ARTWORK_BYTES = 10 * 1024 * 1024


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
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    try:
        product = await service.create(db, body)
    except (SkuConflictError, PositionConflictError) as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_conflict", str(exc)) from exc
    await audit.record(db, admin, "product_created", "product", product.id, slug=product.slug)
    return product


@router.get("/products", response_model=PaginatedResponse[ProductResponse | PublicProductResponse])
@limit("default")
async def list_products(
    request: Request,
    params: PaginationParams = Depends(pagination),
    artwork: Literal["present", "missing"] | None = None,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """`artwork=missing|present` (admin only) filters by whether the product has
    any print file."""
    # Resolved once: _optional_admin verifies a JWT, and the public view must
    # also exclude non-active products from the items AND the total.
    is_admin = await _optional_admin(request, db) is not None
    if artwork is not None and not is_admin:
        raise _error(status.HTTP_403_FORBIDDEN, "admin_required", "artwork filter is admin only")
    items, total = await service.list_products(
        db,
        params.page,
        params.page_size,
        None if is_admin else ProductStatus.ACTIVE,
        None if artwork is None else artwork == "present",
    )
    return PaginatedResponse.build([_view(p, is_admin, fx) for p in items], total, params)


MAX_SEARCH_TAGS = 4
MAX_SEARCH_OPTIONS = 3
MAX_SEARCH_COLOURS = 4


def _search_filters(
    tag: list[str],
    option: list[str],
    min_price: int | None,
    max_price: int | None,
    on_sale: bool | None,
    available: bool | None,
    status_filter: ProductStatus | None,
    min_rating: float | None = None,
    product_type: ProductType | None = None,
    colour: list[str] | None = None,
    collection_id: UUID | None = None,
    collection_clause=None,
) -> SearchFilters:
    def bad(message: str) -> AppError:
        return _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_search_filter", message)

    if len(tag) > MAX_SEARCH_TAGS:
        raise bad(f"at most {MAX_SEARCH_TAGS} tag filters")
    if len(option) > MAX_SEARCH_OPTIONS:
        raise bad(f"at most {MAX_SEARCH_OPTIONS} option filters")
    pairs = []
    for raw in option:
        name, sep, value = raw.partition(":")
        if not sep or not name.strip() or not value.strip():
            raise bad("option filters look like Size:Large")
        # Links made before names were canonical may say Colors:Red; they still filter.
        pairs.append((canonical_option_name(name), value.strip()))
    families = tuple(dict.fromkeys(c.strip().lower() for c in colour or []))
    if len(families) > MAX_SEARCH_COLOURS:
        raise bad(f"at most {MAX_SEARCH_COLOURS} colour filters")
    unknown = [c for c in families if c not in COLOUR_FAMILIES]
    if unknown:
        raise bad(f"unknown colour {unknown[0]!r}; one of {', '.join(COLOUR_FAMILIES)}")
    if min_price is not None and max_price is not None and min_price > max_price:
        raise bad("min_price is above max_price")
    return SearchFilters(
        tags=tuple(t.strip() for t in tag),
        options=tuple(pairs),
        min_price=min_price,
        max_price=max_price,
        on_sale=on_sale,
        available=available,
        status=status_filter,
        min_rating=min_rating,
        product_type=product_type.value if product_type else None,
        colour_families=families,
        collection_id=collection_id,
        collection_clause=collection_clause,
    )


@router.get("/search", response_model=SearchResponse)
@limit("default")
async def search_products(
    request: Request,
    params: PaginationParams = Depends(pagination),
    q: str | None = Query(None, max_length=200),
    tag: list[str] = Query([]),
    option: list[str] = Query([]),
    min_price: int | None = Query(None, ge=0, le=INT4_MAX),
    max_price: int | None = Query(None, ge=0, le=INT4_MAX),
    on_sale: bool | None = None,
    available: bool | None = None,
    min_rating: float | None = Query(None, ge=1, le=5),
    product_type: ProductType | None = Query(None, alias="type"),
    colour: list[str] = Query([]),
    collection: UUID | None = None,
    sort: Literal["relevance", "newest", "price_asc", "price_desc", "rating"] = "relevance",
    facets: bool = False,
    product_status: ProductStatus | None = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """Search products by words, with filters, sorting and optional facet counts.

    Words are stemmed and accent insensitive, `"quotes"` match a phrase, `-word` excludes,
    `or` widens, the last word also matches as a prefix, and common synonyms (tee, t-shirt)
    are searched together. If nothing matches exactly the close matches are returned with
    `fuzzy: true` and, when clear, a corrected `suggestion`. Price filters are in the
    `currency` asked for, in minor units, on the cheapest buyable variant. `min_rating` keeps products
    whose average of approved reviews is at least that (only products with enough reviews count),
    and `sort=rating` ranks by that average. The public sees live products only; `status` is admin only.

    `type` keeps one product type. `colour` (repeatable, up to 4) keeps products with a buyable
    variant in any of those colour families. `collection` searches within one collection, in the
    collection's own order when there are no words and `sort=relevance`.
    """
    is_admin = await _optional_admin(request, db) is not None
    if product_status is not None and not is_admin:
        raise _error(status.HTTP_403_FORBIDDEN, "admin_required", "status filter is admin only")
    collection_clause = None
    if collection is not None:
        try:
            collection_clause = await service.collection_scope(db, collection)
        except CollectionNotFoundError as exc:
            raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    try:
        filters = _search_filters(
            tag,
            option,
            min_price,
            max_price,
            on_sale,
            available,
            product_status if is_admin else ProductStatus.ACTIVE,
            min_rating,
            product_type,
            colour,
            collection,
            collection_clause,
        )
        result = await search_service.search(
            db,
            q,
            filters,
            sort,
            params.page,
            params.page_size,
            count_it=not is_admin,
            with_facets=facets,
            currency=fx.currency,
            rate=fx.rate,
        )
    except search_service.CurrencyUnavailableError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "currency_unavailable", str(exc)
        ) from exc
    except InvalidFilterError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_search_filter", str(exc)
        ) from exc
    page = PaginatedResponse.build(
        [_view(p, is_admin, fx) for p in result.products], result.total, params
    )
    return SearchResponse(
        **page.model_dump(),
        query=result.query,
        sort=sort,
        fuzzy=result.fuzzy,
        suggestion=result.suggestion,
        facets=result.facets,
    )


@router.get("/suggest", response_model=SuggestResponse)
@limit("default")
async def suggest_products(
    request: Request,
    q: str = Query("", max_length=200),
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """As-you-type suggestions: live products whose title or tags contain the text, with their
    first picture and "from" price in `currency`, and popular searches that start with it. With
    no text, the most searched terms (and no products). Nothing is counted or remembered."""
    _ = request
    return await search_service.suggest(db, q, fx.currency, fx.rate)


@router.get("/search/insights", response_model=SearchInsightsResponse)
@limit("default")
async def search_insights(
    request: Request,
    days: int = Query(30, ge=1, le=730),
    limit_: int = Query(50, alias="limit", ge=1, le=200),
    min_count: int = Query(2, ge=1, le=1000),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """What shoppers search for and what finds nothing, over the last `days` (admin). The data
    is per-day term counts with no identity; terms searched fewer than `min_count` times are
    not shown."""
    _ = request
    _ = payload
    return await search_service.insights(db, days, limit_, min_count)


RELATED_ON_MISS = 8


async def _unresolved(db: AsyncSession, fx: _Fx, code: str, handle: str) -> AppError:
    """404 for a handle that points at nothing, with what the visitor probably wanted.

    `meta.search_query` is the handle's words without its uid (the text to put in the search
    box) and `meta.related` is the first page of that search: live products only, priced for
    the display currency, as in a normal search. The storefront shows "that page does not
    exist, but here are related products". The lookup is not counted as a search.
    """
    query = handles.search_query(handle)
    related: list = []
    if query:
        result = await search_service.search(
            db,
            query,
            _search_filters([], [], None, None, None, None, ProductStatus.ACTIVE),
            "relevance",
            1,
            RELATED_ON_MISS,
            count_it=False,
            with_facets=False,
            currency=fx.currency,
            rate=fx.rate,
        )
        related = [_view(p, False, fx) for p in result.products]
    return AppError(
        status_code=status.HTTP_404_NOT_FOUND,
        code=code,
        message=f"not found: {handle}",
        meta={"search_query": query, "related": jsonable_encoder(related)},
    )


# NOTE: handle route precedes the UUID route — Starlette skips non-matching
# converters, but explicit order removes all doubt.
@router.get("/products/handle/{handle}", response_model=ProductResponse | PublicProductResponse)
@limit("default")
async def get_product_by_handle(
    request: Request,
    handle: str,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    is_admin = await _optional_admin(request, db) is not None
    try:
        product = await service.get_by_handle(db, handle)
    except ProductNotFoundError as exc:
        raise await _unresolved(db, fx, "product_not_found", handle) from exc
    if not is_admin and product.status != ProductStatus.ACTIVE:
        raise await _unresolved(db, fx, "product_not_found", handle)
    return _view(product, is_admin, fx)


@router.get("/products/handle/{handle}/storefront", response_model=PublicProductResponse)
@limit("default")
async def get_product_storefront(
    request: Request,
    handle: str,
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
        product = await service.get_by_handle(db, handle)
    except ProductNotFoundError as exc:
        raise await _unresolved(db, fx, "product_not_found", handle) from exc
    if product.status != ProductStatus.ACTIVE:
        raise await _unresolved(db, fx, "product_not_found", handle)
    return printify_sync.present_public(product, fx.rate, fx.currency)


@router.get("/products/{product_id}", response_model=ProductResponse | PublicProductResponse)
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
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    try:
        product = await service.update(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    await audit.record(
        db, admin, "product_updated", "product", product_id, fields=sorted(body.model_fields_set)
    )
    return product


@router.post("/products/{product_id}/publish", response_model=ProductResponse)
@limit("default")
async def publish_product(
    request: Request,
    product_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    try:
        product = await service.transition(db, product_id, ProductStatus.ACTIVE)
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
    await audit.record(db, admin, "product_published", "product", product_id)
    return product


@router.post("/products/{product_id}/archive", response_model=ProductResponse)
@limit("default")
async def archive_product(
    request: Request,
    product_id: UUID,
    body: ArchiveRequest | None = None,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    """Archive a product (terminal). A store highlight is refused with 409
    `product_in_highlights` (`meta.position` says where) so the UI can ask the admin; repeat
    with `{"remove_from_highlights": true}` to take it off the highlights and archive it."""
    _ = request
    try:
        product, removed_from = await service.transition_with_highlights(
            db,
            product_id,
            ProductStatus.ARCHIVED,
            remove_from_highlights=bool(body and body.remove_from_highlights),
        )
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except IllegalStatusTransitionError as exc:
        raise _error(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc
    except ProductInHighlightsError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "product_in_highlights",
            str(exc),
            meta={"position": exc.position},
        ) from exc
    await audit.record(
        db,
        admin,
        "product_archived",
        "product",
        product_id,
        removed_from_highlights=True if removed_from is not None else None,
        highlight_position=removed_from,
    )
    return product


@router.delete("/products/{product_id}", status_code=204)
@limit("default")
async def delete_product(
    request: Request,
    product_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.delete_draft(db, product_id)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except IllegalStatusTransitionError as exc:
        raise _error(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc
    await audit.record(db, admin, "product_deleted", "product", product_id)


@router.post("/products/{product_id}/images", response_model=ImageResponse, status_code=201)
@limit("default")
async def add_image(
    request: Request,
    product_id: UUID,
    body: ImageCreate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ImageResponse:
    _ = request
    try:
        image = await service.add_image(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ImageVariantMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "image_variant_mismatch", str(exc)
        ) from exc
    await audit.record(
        db,
        admin,
        "product_image_added",
        "product",
        product_id,
        image_id=str(image.id),
        url=image.url,
    )
    return image


@router.post("/products/{product_id}/images/renditions", status_code=202)
@limit("default")
async def rebuild_renditions(
    request: Request,
    product_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Rebuild the resized copies of every image of a product (for example after changing the
    configured widths, or to retry images that failed)."""
    _ = request
    try:
        queued = await service.requeue_renditions(db, product_id)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    await audit.record(db, admin, "image_renditions_rebuilt", "product", product_id, queued=queued)
    return {"queued": queued}


@router.post("/products/{product_id}/variants", response_model=VariantResponse, status_code=201)
@limit("default")
async def add_variant(
    request: Request,
    product_id: UUID,
    body: VariantAdd,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> VariantResponse:
    _ = request
    try:
        variant = await service.add_variant(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ProductArchivedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_archived", str(exc)) from exc
    except (SkuConflictError, PositionConflictError) as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_conflict", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "variant_added",
        "variant",
        variant.id,
        product_id=str(product_id),
        sku=variant.sku,
    )
    return variant


@router.put("/products/{product_id}/variants/order", response_model=list[VariantResponse])
@limit("default")
async def reorder_variants(
    request: Request,
    product_id: UUID,
    body: VariantOrder,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[VariantResponse]:
    """Set the complete display order. `variant_ids` must list every variant once."""
    _ = request
    try:
        variants = await service.reorder_variants(db, product_id, body.variant_ids)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ProductArchivedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_archived", str(exc)) from exc
    except VariantOrderMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "variant_order_mismatch", str(exc)
        ) from exc
    await audit.record(db, admin, "variants_reordered", "product", product_id)
    return variants


@router.patch("/variants/{variant_id}", response_model=VariantResponse)
@limit("default")
async def update_variant(
    request: Request,
    variant_id: UUID,
    body: VariantUpdate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> VariantResponse:
    _ = request
    try:
        variant, removed_from = await service.update_variant_with_highlights(
            db, variant_id, body, actor=f"admin:{admin.id}"
        )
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
    except ProductInHighlightsError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "product_in_highlights",
            str(exc),
            meta={"position": exc.position},
        ) from exc
    changed = sorted(
        body.model_fields_set
        - {"reason", "confirmed", "allow_below_cost", "remove_from_highlights"}
    )
    if changed:
        await audit.record(
            db,
            admin,
            "variant_updated",
            "variant",
            variant_id,
            fields=changed,
            reason=body.reason,
            removed_from_highlights=True if removed_from is not None else None,
            highlight_position=removed_from,
        )
    return variant


@router.delete("/variants/{variant_id}", status_code=204)
@limit("default")
async def delete_variant(
    request: Request,
    variant_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.delete_variant(db, variant_id)
    except VariantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "variant_not_found", str(exc)) from exc
    except VariantNotDeletableError as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_not_deletable", str(exc)) from exc
    await audit.record(db, admin, "variant_deleted", "variant", variant_id)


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


@router.post(
    "/products/{product_id}/artwork",
    response_model=ProductArtworkResponse,
    status_code=201,
)
@limit("default")
async def upload_product_artwork(
    request: Request,
    product_id: UUID,
    placement: str = Query(..., pattern=artwork_service.PLACEMENT_PATTERN),
    file: UploadFile = File(...),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductArtworkResponse:
    """Set the print file for one position (front, back, ...) of a product. The
    newest upload is the current file and is never replaced by a Printify sync."""
    _ = request
    data = await file.read(MAX_INLINE_ARTWORK_BYTES + 1)
    if len(data) > MAX_INLINE_ARTWORK_BYTES:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "artwork_rejected",
            f"file too large for a direct upload: max {MAX_INLINE_ARTWORK_BYTES} bytes; "
            "use POST /catalog/media/upload-grant for larger files",
        )
    content_type = file.content_type or "application/octet-stream"
    try:
        result = await artwork_service.upload_product_artwork(
            db, product_id, placement, data, content_type
        )
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except r2.StorageUnavailableError as exc:
        raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_unavailable", str(exc)) from exc
    except r2.StorageError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "artwork_rejected", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "product_artwork_uploaded",
        "product",
        product_id,
        placement=placement,
        content_type=content_type,
        bytes=len(data),
    )
    return result


@router.post("/collections", response_model=CollectionResponse, status_code=201)
@limit("default")
async def create_collection(
    request: Request,
    body: CollectionCreate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionResponse:
    _ = request
    collection = await service.create_collection(db, body)
    await audit.record(
        db, admin, "collection_created", "collection", collection.id, slug=collection.slug
    )
    return collection


@router.get("/collections", response_model=PaginatedResponse[CollectionResponse])
@limit("default")
async def list_collections(
    request: Request,
    params: PaginationParams = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[CollectionResponse]:
    is_admin = await _optional_admin(request, db) is not None
    items, total = await service.list_collections(
        db, params.page, params.page_size, public=not is_admin
    )
    return PaginatedResponse.build(items, total, params)


@router.get("/collections/handle/{handle}", response_model=CollectionResponse)
@limit("default")
async def get_collection_by_handle(
    request: Request,
    handle: str,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
) -> CollectionResponse:
    is_admin = await _optional_admin(request, db) is not None
    try:
        return await service.get_collection_by_handle(db, handle, public=not is_admin)
    except CollectionNotFoundError as exc:
        raise await _unresolved(db, fx, "collection_not_found", handle) from exc


@router.get("/collections/{collection_id}", response_model=CollectionResponse)
@limit("default")
async def get_collection(
    request: Request, collection_id: UUID, db: AsyncSession = Depends(get_db)
) -> CollectionResponse:
    is_admin = await _optional_admin(request, db) is not None
    try:
        return await service.get_collection(db, collection_id, public=not is_admin)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc


@router.get(
    "/collections/{collection_id}/products",
    response_model=PaginatedResponse[ProductResponse | PublicProductResponse],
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
        collection = await service.require_collection(db, collection_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    items, total = await service.collection_products(
        db, collection, params.page, params.page_size, None if is_admin else ProductStatus.ACTIVE
    )
    if not is_admin and total == 0:
        # To the public a collection with no active product does not exist, here as in the list
        # and the detail reads. The total is what they would count, so no second query.
        raise _error(
            status.HTTP_404_NOT_FOUND,
            "collection_not_found",
            str(CollectionNotFoundError(collection_id)),
        )
    return PaginatedResponse.build([_view(p, is_admin, fx) for p in items], total, params)


@router.post(
    "/collections/{collection_id}/products",
    response_model=CollectionMemberResponse,
    status_code=201,
    responses={
        200: {
            "model": CollectionMemberResponse,
            "description": "The product was already pinned to the collection.",
        }
    },
)
@limit("default")
async def add_collection_product(
    request: Request,
    response: Response,
    collection_id: UUID,
    body: CollectionMemberAdd,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionMemberResponse:
    """Pin a product to a collection (a rule-driven one becomes a hybrid). 201 when added,
    200 if it was already in. Without `position` it goes after the last member."""
    _ = request
    try:
        member, created = await service.add_member(
            db, collection_id, body.product_id, body.position
        )
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ProductIsExcludedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_is_excluded", str(exc)) from exc
    if created:
        await audit.record(
            db,
            admin,
            "collection_product_added",
            "collection",
            collection_id,
            product_id=str(body.product_id),
        )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return member


@router.delete("/collections/{collection_id}/products/{product_id}", status_code=204)
@limit("default")
async def remove_collection_product(
    request: Request,
    collection_id: UUID,
    product_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.remove_member(db, collection_id, product_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except MemberNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "member_not_found", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "collection_product_removed",
        "collection",
        collection_id,
        product_id=str(product_id),
    )


@router.put(
    "/collections/{collection_id}/products/order", response_model=list[CollectionMemberResponse]
)
@limit("default")
async def reorder_collection_products(
    request: Request,
    collection_id: UUID,
    body: CollectionMemberOrder,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[CollectionMemberResponse]:
    """Set the complete order of the pinned members. `product_ids` must list every pinned
    member once; products a rule adds are not members and follow the pinned ones."""
    _ = request
    try:
        members = await service.reorder_members(db, collection_id, body.product_ids)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except MemberOrderMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "member_order_mismatch", str(exc)
        ) from exc
    await audit.record(
        db, admin, "collection_products_reordered", "collection", collection_id, count=len(members)
    )
    return members


@router.post(
    "/collections/{collection_id}/exclusions",
    response_model=CollectionExclusionResponse,
    status_code=201,
    responses={
        200: {
            "model": CollectionExclusionResponse,
            "description": "The product was already excluded from the collection.",
        }
    },
)
@limit("default")
async def exclude_collection_product(
    request: Request,
    response: Response,
    collection_id: UUID,
    body: CollectionExclusionAdd,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionExclusionResponse:
    """Never show a product in a rule-driven collection, whatever its rule matches. 201 when
    added, 200 if it was already excluded. Pinned products must be unpinned first."""
    _ = request
    try:
        exclusion, product, created = await service.exclude_product(
            db, collection_id, body.product_id
        )
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except CollectionHasNoRuleError as exc:
        raise _error(status.HTTP_409_CONFLICT, "collection_has_no_rule", str(exc)) from exc
    except ProductIsPinnedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_is_pinned", str(exc)) from exc
    if created:
        await audit.record(
            db,
            admin,
            "collection_product_excluded",
            "collection",
            collection_id,
            product_id=str(body.product_id),
        )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return CollectionExclusionResponse(
        collection_id=exclusion.collection_id,
        product_id=product.id,
        slug=product.slug,
        title=product.title,
    )


@router.get(
    "/collections/{collection_id}/exclusions",
    response_model=PaginatedResponse[CollectionExclusionResponse],
)
@limit("default")
async def list_collection_exclusions(
    request: Request,
    collection_id: UUID,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[CollectionExclusionResponse]:
    """The products this collection's rule is told never to show (admin)."""
    _ = request
    _ = payload
    try:
        rows, total = await service.list_exclusions(
            db, collection_id, params.page, params.page_size
        )
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    items = [
        CollectionExclusionResponse(
            collection_id=e.collection_id, product_id=p.id, slug=p.slug, title=p.title
        )
        for e, p in rows
    ]
    return PaginatedResponse.build(items, total, params)


@router.delete("/collections/{collection_id}/exclusions/{product_id}", status_code=204)
@limit("default")
async def remove_collection_exclusion(
    request: Request,
    collection_id: UUID,
    product_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Let the rule show this product again (if it matches)."""
    _ = request
    try:
        await service.remove_exclusion(db, collection_id, product_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except ExclusionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "exclusion_not_found", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "collection_exclusion_removed",
        "collection",
        collection_id,
        product_id=str(product_id),
    )


@router.patch("/collections/{collection_id}", response_model=CollectionResponse)
@limit("default")
async def update_collection(
    request: Request,
    collection_id: UUID,
    body: CollectionUpdate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionResponse:
    """Rename, re-slug, or change the rule (null removes it). A rule change that would add or
    drop live products answers 409 `collection_change_unconfirmed` with the counts in `meta`;
    repeat it with `confirm: true` to apply. Links keep working: the uid in the handle is what identifies it."""
    _ = request
    try:
        collection = await service.update_collection(db, collection_id, body)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except CollectionChangeUnconfirmedError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT, "collection_change_unconfirmed", str(exc), meta=exc.meta
        ) from exc
    await audit.record(
        db,
        admin,
        "collection_updated",
        "collection",
        collection.id,
        changed=sorted(body.model_fields_set - {"confirm", "pin_current_matches"}),
        kind=collection.kind,
        pinned_matches=body.pin_current_matches or None,
        slug=collection.slug,
    )
    return collection


@router.delete("/collections/{collection_id}", status_code=204)
@limit("default")
async def delete_collection(
    request: Request,
    collection_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete the collection and its pinned members; the products are untouched."""
    _ = request
    try:
        slug = await service.delete_collection(db, collection_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    await audit.record(db, admin, "collection_deleted", "collection", collection_id, slug=slug)


@router.put("/collections/{collection_id}/images/{slot}", response_model=CollectionResponse)
@limit("default")
async def set_collection_image(
    request: Request,
    collection_id: UUID,
    slot: Literal["banner", "card"],
    body: CollectionImageSet,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionResponse:
    """Set or replace the collection's `banner` (its own page) or `card` (the tile on the home
    and collections pages). `alt` is required. Resized copies fill in shortly after; until then
    clients use `url`. Answers with the whole collection."""
    _ = request
    try:
        await service.set_collection_image(db, collection_id, slot, body)
        collection = await service.get_collection(db, collection_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    await audit.record(
        db, admin, "collection_image_set", "collection", collection_id, slot=slot, alt=body.alt
    )
    return collection


@router.delete("/collections/{collection_id}/images/{slot}", status_code=204)
@limit("default")
async def remove_collection_image(
    request: Request,
    collection_id: UUID,
    slot: Literal["banner", "card"],
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Clear a slot, so its fallback applies again (card: the first product's picture; banner:
    the card). Clearing an empty slot is fine."""
    _ = request
    try:
        removed = await service.remove_collection_image(db, collection_id, slot)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    if removed:
        await audit.record(
            db, admin, "collection_image_removed", "collection", collection_id, slot=slot
        )


@router.post("/media/upload-grant", response_model=UploadGrantResponse)
@limit("default")
async def upload_grant(
    request: Request,
    body: UploadGrantRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> UploadGrantResponse:
    """Signed PUT URL so a browser can send a large print file straight to storage, for one
    print position (`placement`) of a product (`product_id`).

    The object is not artwork until `POST /media/upload-grant/{id}/finalize`
    inspects it. The client must send the same Content-Type it asked for.
    """
    _ = request
    try:
        grant, url = await artwork_service.create_grant(
            db, body.product_id, body.placement, body.content_type, actor=f"admin:{admin.id}"
        )
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except r2.StorageUnavailableError as exc:
        raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_unavailable", str(exc)) from exc
    except r2.StorageError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "artwork_rejected", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "artwork_upload_granted",
        "product",
        body.product_id,
        grant_id=str(grant.id),
        content_type=body.content_type,
        placement=body.placement,
    )
    return UploadGrantResponse(
        grant_id=grant.id,
        product_id=body.product_id,
        placement=body.placement,
        storage_key=grant.storage_key,
        upload_url=url,
        expires_at=grant.expires_at,
        max_bytes=r2.MAX_BYTES,
    )


@router.post(
    "/media/upload-grant/{grant_id}/finalize",
    response_model=ProductArtworkResponse,
    responses={
        201: {
            "model": ProductArtworkResponse,
            "description": "A new revision of the print file was created.",
        }
    },
)
@limit("default")
async def finalize_upload(
    request: Request,
    response: Response,
    grant_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductArtworkResponse:
    """Inspect an uploaded object and register it as the product's newest file at the grant's
    print position.

    201 when a revision was created, 200 when the grant was already finalized or
    the bytes are already that position's current file.
    """
    _ = request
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
    await audit.record(
        db,
        admin,
        "artwork_upload_finalized",
        "product",
        asset.owner_id,
        asset_id=str(asset.id),
        placement=asset.placement,
        created=created,
    )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return asset
