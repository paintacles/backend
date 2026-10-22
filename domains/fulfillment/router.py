"""Fulfillment routes. Routing/cancel are admin operations (touching
external providers); fulfillment reads are owner-scoped via the order.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_admin, require_customer
from core.errors import AppError
from core.rate_limit import limit
from core.security import TokenPayload
from domains.fulfillment import service
from domains.fulfillment.errors import (
    AlreadyRoutedError,
    CancelNotAllowedError,
    FulfillmentNotFoundError,
    GiftHoldActiveError,
    GiftNeedsOwnerError,
    HoldActiveError,
    HoldNotElapsedError,
    IllegalFulfillmentTransitionError,
    MissingPrintFilesError,
    MissingProviderRefsError,
    MissingVariantMapError,
)
from domains.fulfillment.schemas import (
    FulfillmentResponse,
    VariantMapResponse,
    VariantMapUpsert,
)
from domains.orders.errors import OrderNotFoundError
from domains.payments.errors import OrderNotPayableError

router = APIRouter(prefix="/fulfillment", tags=["fulfillment"])


@router.post("/orders/{order_id}/route", response_model=FulfillmentResponse, status_code=201)
@limit("default")
async def route_order(
    request: Request,
    order_id: UUID,
    confirm_early_release: bool = False,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FulfillmentResponse:
    _ = request
    try:
        return await service.route(
            db, order_id, actor=f"admin:{payload.sub}", early_release=confirm_early_release
        )
    except OrderNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "order_not_found", str(exc)) from exc
    except (HoldActiveError, HoldNotElapsedError) as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "hold_active",
            str(exc),
            meta={"release_at": exc.release_at.isoformat()},
        ) from exc
    except GiftHoldActiveError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "gift_hold_active",
            str(exc),
            meta={"release_at": exc.release_at.isoformat()},
        ) from exc
    except GiftNeedsOwnerError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "gift_needs_owner", str(exc)) from exc
    except (IllegalFulfillmentTransitionError, AlreadyRoutedError) as exc:
        raise AppError(status.HTTP_409_CONFLICT, "route_not_allowed", str(exc)) from exc
    except OrderNotPayableError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "order_not_paid", str(exc)) from exc
    except (MissingVariantMapError, MissingPrintFilesError, MissingProviderRefsError) as exc:
        raise AppError(status.HTTP_409_CONFLICT, "unroutable", str(exc)) from exc


@router.post("/orders/{order_id}/cancel", response_model=FulfillmentResponse)
@limit("default")
async def cancel_fulfillment(
    request: Request,
    order_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FulfillmentResponse:
    _ = request
    try:
        return await service.cancel(db, order_id, actor=f"admin:{payload.sub}")
    except FulfillmentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "fulfillment_not_found", str(exc)) from exc
    except CancelNotAllowedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cancel_not_allowed", str(exc)) from exc


@router.get("/orders/{order_id}", response_model=FulfillmentResponse)
@limit("default")
async def get_fulfillment(
    request: Request,
    order_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> FulfillmentResponse:
    _ = request
    try:
        return await service.get_for_customer(db, UUID(payload.sub), order_id)
    except OrderNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "order_not_found", str(exc)) from exc
    except FulfillmentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "fulfillment_not_found", str(exc)) from exc


@router.put("/variant-map", response_model=VariantMapResponse)
@limit("default")
async def upsert_variant_map(
    request: Request,
    body: VariantMapUpsert,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> VariantMapResponse:
    _ = request
    _ = payload
    return await service.upsert_variant_map(
        db,
        body.variant_id,
        body.provider,
        body.provider_variant_id,
        body.print_files,
        body.provider_refs,
    )
