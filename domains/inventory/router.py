"""Inventory routes. Sync requires an admin token (role check works today —
no users table needed); reads are public.
"""

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_admin
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import TokenPayload
from domains.inventory import service
from domains.inventory.errors import LocationMissingError, UnknownProviderError
from domains.inventory.schemas import (
    AvailabilityResponse,
    LevelResponse,
    LocationResponse,
    SyncRequest,
)

router = APIRouter(prefix="/inventory", tags=["inventory"])


@router.get("/locations", response_model=list[LocationResponse])
@limit("default")
async def list_locations(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> list[LocationResponse]:
    _ = request
    return await service.ensure_locations(db)


@router.post("/sync", response_model=dict)
@limit("default")
async def sync_levels(
    request: Request,
    body: SyncRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    _ = request
    _ = payload
    try:
        touched = await service.sync_levels(db, body.provider, body.levels)
    except UnknownProviderError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_provider", str(exc)) from exc
    except LocationMissingError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "location_missing", str(exc)) from exc
    return {"touched": touched}


@router.get("/availability/{sku}", response_model=AvailabilityResponse)
@limit("default")
async def availability(
    request: Request,
    sku: str,
    db: AsyncSession = Depends(get_db),
) -> AvailabilityResponse:
    _ = request
    total, by_provider = await service.availability(db, sku)
    return AvailabilityResponse(sku=sku, total=total, by_provider=by_provider)


@router.get("/levels/{sku}", response_model=PaginatedResponse[LevelResponse])
@limit("default")
async def levels(
    request: Request,
    sku: str,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[LevelResponse]:
    _ = request
    _ = payload
    rows = await service.levels(db, sku)
    start = (params.page - 1) * params.page_size
    items = [
        LevelResponse(sku=sku, provider=provider, quantity=qty, updated_at=updated)
        for provider, qty, updated in rows[start : start + params.page_size]
    ]
    return PaginatedResponse.build(items, len(rows), params)
