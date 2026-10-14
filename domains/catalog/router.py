"""Catalog routes: HTTP translation only — no queries, no business rules.

Auth note: admin guards land with the admin surface (plan task 17);
until then writes are open in dev. Reads are public by design.
"""

import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_admin, require_customer
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams
from core.rate_limit import limit
from core.security import Role, TokenPayload, verify_token
from domains.catalog import artwork_service, service
from domains.catalog.artwork_schemas import (
    ArtworkResponse,
    OrderArtworkResponse,
    UploadGrantRequest,
    UploadGrantResponse,
)
from domains.catalog.errors import (
    IllegalStatusTransitionError,
    ImageVariantMismatchError,
    PositionConflictError,
    ProductNotFoundError,
    SkuConflictError,
    SlugConflictError,
)
from domains.catalog.models import ProductStatus
from domains.catalog.schemas import (
    CollectionCreate,
    CollectionResponse,
    ImageCreate,
    ImageResponse,
    ProductCreate,
    ProductResponse,
    ProductUpdate,
)
from domains.orders.errors import OrderNotFoundError
from shared.storage import r2

router = APIRouter(prefix="/catalog", tags=["catalog"])


def _error(status_code: int, code: str, message: str) -> AppError:
    return AppError(status_code=status_code, code=code, message=message)


def _optional_admin(request: Request) -> TokenPayload | None:
    """Best-effort admin identity for role-aware reads. Never raises:
    missing/invalid tokens read as public."""
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    try:
        payload = verify_token(token)
    except Exception:  # noqa: BLE001 — any token problem reads as public
        return None
    return payload if payload.role == Role.ADMIN else None


def _view(product, request: Request):
    """Admins see the full product; everyone else gets the storefront view
    (no provider ids, cost, safety raw, or sync internals)."""
    if _optional_admin(request) is not None:
        return product
    from domains.catalog import printify_sync

    return printify_sync.present_public(product)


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
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
):
    params = PaginationParams(page=page, page_size=page_size)
    items, total = await service.list_products(db, params.page, params.page_size)
    return PaginatedResponse.build([_view(p, request) for p in items], total, params)


# NOTE: slug route precedes the UUID route — Starlette skips non-matching
# converters, but explicit order removes all doubt.
@router.get("/products/slug/{slug}", response_model=ProductResponse | dict)
@limit("default")
async def get_product_by_slug(
    request: Request,
    slug: str,
    db: AsyncSession = Depends(get_db),
):
    try:
        return _view(await service.get_by_slug(db, slug), request)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc


@router.get("/products/slug/{slug}/storefront", response_model=dict)
@limit("default")
async def get_product_storefront(
    request: Request,
    slug: str,
    db: AsyncSession = Depends(get_db),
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
    return printify_sync.present_public(product)


@router.get("/products/{product_id}", response_model=ProductResponse | dict)
@limit("default")
async def get_product(
    request: Request,
    product_id: UUID,
    db: AsyncSession = Depends(get_db),
):
    try:
        return _view(await service.get_by_id(db, product_id), request)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc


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
    data = await file.read()
    content_type = file.content_type or "application/octet-stream"
    try:
        return await artwork_service.upload_asset(db, "variant", variant_id, data, content_type)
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
    db: AsyncSession = Depends(get_db),
) -> CollectionResponse:
    _ = request
    try:
        return await service.create_collection(db, body)
    except SlugConflictError as exc:
        raise _error(status.HTTP_409_CONFLICT, "slug_conflict", str(exc)) from exc


@router.get("/collections", response_model=PaginatedResponse[CollectionResponse])
@limit("default")
async def list_collections(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[CollectionResponse]:
    _ = request
    params = PaginationParams(page=page, page_size=page_size)
    items, total = await service.list_collections(db, params.page, params.page_size)
    return PaginatedResponse.build(items, total, params)


@router.post("/media/upload-grant", response_model=UploadGrantResponse)
@limit("default")
async def upload_grant(
    request: Request,
    body: UploadGrantRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> UploadGrantResponse:
    """Presigned PUT URL for large artwork (browser → R2 direct). Only the
    content type is validated here; bytes validate at finalize/upload time."""
    _ = request
    _ = payload
    _ = db
    if body.content_type not in r2.ALLOWED_CONTENT_TYPES:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "artwork_rejected",
            f"content type not allowed: {body.content_type}",
        )
    key = f"uploads/{secrets.token_hex(16)}"
    try:
        url = r2.presigned_upload_url(key, body.content_type)
    except r2.StorageError as exc:
        raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_unavailable", str(exc)) from exc
    return UploadGrantResponse(storage_key=key, upload_url=url)
