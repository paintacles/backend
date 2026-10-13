"""Catalog routes: HTTP translation only — no queries, no business rules.

Auth note: admin guards land with the admin surface (plan task 17);
until then writes are open in dev. Reads are public by design.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams
from core.rate_limit import limit
from domains.catalog import service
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

router = APIRouter(prefix="/catalog", tags=["catalog"])


def _error(status_code: int, code: str, message: str) -> AppError:
    return AppError(status_code=status_code, code=code, message=message)


@router.post("/products", response_model=ProductResponse, status_code=201)
@limit("default")
async def create_product(
    request: Request,
    body: ProductCreate,
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    try:
        return await service.create(db, body)
    except SlugConflictError as exc:
        raise _error(status.HTTP_409_CONFLICT, "slug_conflict", str(exc)) from exc
    except (SkuConflictError, PositionConflictError) as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_conflict", str(exc)) from exc


@router.get("/products", response_model=PaginatedResponse[ProductResponse])
@limit("default")
async def list_products(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[ProductResponse]:
    _ = request
    params = PaginationParams(page=page, page_size=page_size)
    items, total = await service.list_products(db, params.page, params.page_size)
    return PaginatedResponse.build(items, total, params)


# NOTE: slug route precedes the UUID route — Starlette skips non-matching
# converters, but explicit order removes all doubt.
@router.get("/products/slug/{slug}", response_model=ProductResponse)
@limit("default")
async def get_product_by_slug(
    request: Request,
    slug: str,
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    try:
        return await service.get_by_slug(db, slug)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc


@router.get("/products/{product_id}", response_model=ProductResponse)
@limit("default")
async def get_product(
    request: Request,
    product_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    try:
        return await service.get_by_id(db, product_id)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc


@router.patch("/products/{product_id}", response_model=ProductResponse)
@limit("default")
async def update_product(
    request: Request,
    product_id: UUID,
    body: ProductUpdate,
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    try:
        return await service.update(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc


@router.post("/products/{product_id}/publish", response_model=ProductResponse)
@limit("default")
async def publish_product(
    request: Request,
    product_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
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
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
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
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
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
    db: AsyncSession = Depends(get_db),
) -> ImageResponse:
    _ = request
    try:
        return await service.add_image(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ImageVariantMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "image_variant_mismatch", str(exc)
        ) from exc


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


@router.get("/collections", response_model=list[CollectionResponse])
@limit("default")
async def list_collections(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
) -> list[CollectionResponse]:
    _ = request
    return await service.list_collections(db, page, page_size)
