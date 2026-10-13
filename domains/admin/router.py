"""Admin routes. All writes need reason + confirmed=true; all reads and
writes need the admin role.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_admin
from core.errors import AppError
from core.rate_limit import limit
from core.security import TokenPayload
from domains.admin import service
from domains.admin.errors import OverrideNotAllowedError, UnconfirmedError
from domains.admin.schemas import (
    CancelAfterRouteRequest,
    ForceFulfillRequest,
    OverrideTotalRequest,
    ReviewQueueResponse,
)
from domains.fulfillment.errors import (
    CancelNotAllowedError,
    FulfillmentNotFoundError,
    IllegalFulfillmentTransitionError,
)
from domains.fulfillment.schemas import FulfillmentResponse
from domains.orders.errors import OrderNotFoundError
from domains.orders.schemas import OrderResponse
from shared.providers import ProviderError

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/review-queue", response_model=ReviewQueueResponse)
@limit("default")
async def review_queue(
    request: Request,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ReviewQueueResponse:
    _ = request
    _ = payload
    return ReviewQueueResponse(items=await service.review_queue(db))


@router.post("/orders/{order_id}/override-total", response_model=OrderResponse)
@limit("default")
async def override_total(
    request: Request,
    order_id: UUID,
    body: OverrideTotalRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    _ = request
    try:
        return await service.override_total(
            db,
            order_id,
            body.new_total_minor,
            body.reason,
            body.confirmed,
            actor=f"admin:{payload.sub}",
        )
    except OrderNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "order_not_found", str(exc)) from exc
    except OverrideNotAllowedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "override_not_allowed", str(exc)) from exc
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc


@router.post("/orders/{order_id}/force-fulfilled", response_model=FulfillmentResponse)
@limit("default")
async def force_fulfilled(
    request: Request,
    order_id: UUID,
    body: ForceFulfillRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FulfillmentResponse:
    _ = request
    try:
        return await service.force_fulfilled(
            db, order_id, body.reason, body.confirmed, actor=f"admin:{payload.sub}"
        )
    except FulfillmentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "fulfillment_not_found", str(exc)) from exc
    except IllegalFulfillmentTransitionError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc


@router.post("/orders/{order_id}/cancel-after-route", response_model=FulfillmentResponse)
@limit("default")
async def cancel_after_route(
    request: Request,
    order_id: UUID,
    body: CancelAfterRouteRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> FulfillmentResponse:
    _ = request
    try:
        return await service.cancel_after_route(
            db, order_id, body.reason, body.confirmed, actor=f"admin:{payload.sub}"
        )
    except FulfillmentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "fulfillment_not_found", str(exc)) from exc
    except CancelNotAllowedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cancel_not_allowed", str(exc)) from exc
    except ProviderError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "provider_cancel_failed", str(exc)) from exc
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc
