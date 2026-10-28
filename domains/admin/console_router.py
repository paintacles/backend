"""Admin console routes that span domains: orders, customer support actions, the dashboard and
background-job health. All need an admin; reads are free, writes are reasoned + confirmed."""

from collections.abc import Awaitable
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from domains.admin import console_service as service
from domains.admin.console_schemas import (
    AdminOrderDetail,
    AdminOrderSummary,
    DashboardResponse,
    DeadLetterRow,
    OutboxSummary,
    SuppressionRow,
)
from domains.admin.deps import current_admin
from domains.admin.errors import UnconfirmedError
from domains.admin.models import Admin
from domains.admin.schemas import ReasonedRequest
from domains.orders.errors import (
    IllegalOrderTransitionError,
    OrderInProductionError,
    OrderNotFoundError,
)
from domains.orders.models import OrderStatus

router = APIRouter(prefix="/admin", tags=["admin-console"])

_STATUSES = {s.value for s in OrderStatus}


def _unconfirmed(exc: UnconfirmedError) -> AppError:
    """Build a 422 AppError for actions requiring explicit confirmation.

    :param exc: Raised UnconfirmedError instance.
    :return: AppError with status 422 Unprocessable Content.
    """
    return AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc))


def _not_found(code: str, exc: Exception) -> AppError:
    """Build a 404 AppError with a custom machine-readable code.

    :param code: Domain error code string.
    :param exc: Raised exception instance.
    :return: AppError with status 404 Not Found.
    """
    return AppError(status.HTTP_404_NOT_FOUND, code, str(exc))


# -- orders ---------------------------------------------------------------------------------


@router.get("/orders", response_model=PaginatedResponse[AdminOrderSummary])
@limit("default")
async def list_orders(
    request: Request,
    status_filter: str | None = None,
    email: str | None = None,
    number: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    params: PaginationParams = Depends(pagination),
    _admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[AdminOrderSummary]:
    """Find orders. `status_filter` is an order status; `email` and `number` match by prefix."""
    _ = request
    if status_filter is not None and status_filter not in _STATUSES:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "invalid_status",
            f"status must be one of {sorted(_STATUSES)}",
            field="status_filter",
        )
    items, total = await service.list_orders(
        db,
        status=status_filter,
        email=email,
        number=number,
        since=since,
        until=until,
        limit=params.page_size,
        offset=(params.page - 1) * params.page_size,
    )
    return PaginatedResponse.build(items, total, params)


@router.get("/orders/{order_id}", response_model=AdminOrderDetail)
@limit("default")
async def get_order(
    request: Request,
    order_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminOrderDetail:
    """The whole order. Includes the recipient's phone, and that read is logged."""
    _ = request
    try:
        return await service.get_order(db, admin, order_id)
    except OrderNotFoundError as exc:
        raise _not_found("order_not_found", exc) from None


@router.post("/orders/{order_id}/cancel", response_model=dict)
@limit("default")
async def cancel_order(
    request: Request,
    order_id: UUID,
    body: ReasonedRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Cancel an unpaid or paid-but-not-yet-printing order; a paid one is refunded in full
    automatically. Orders already in production use the fulfillment cancel."""
    _ = request
    try:
        cancelled_id = await service.cancel_order(db, admin, order_id, body.reason, body.confirmed)
    except UnconfirmedError as exc:
        raise _unconfirmed(exc) from None
    except OrderNotFoundError as exc:
        raise _not_found("order_not_found", exc) from None
    except OrderInProductionError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "order_in_production", str(exc)) from None
    except IllegalOrderTransitionError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from None
    return {"order_id": str(cancelled_id), "status": "cancelled"}


# -- customer support -----------------------------------------------------------------------


async def _customer_action(call: Awaitable[None]) -> None:
    """Execute a customer support action coroutine, translating common domain errors.

    :param call: Awaitable coroutine to execute.
    """
    try:
        await call
    except UnconfirmedError as exc:
        raise _unconfirmed(exc) from None
    except service.CustomerNotFoundError as exc:
        raise _not_found("customer_not_found", exc) from None


@router.post("/customers/{customer_id}/sign-out", status_code=204)
@limit("default")
async def sign_customer_out(
    request: Request,
    customer_id: UUID,
    body: ReasonedRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """End every session of the customer (their tokens stop working at once)."""
    _ = request
    await _customer_action(
        service.sign_customer_out(db, admin, customer_id, body.reason, body.confirmed)
    )


@router.post("/customers/{customer_id}/unlock", status_code=204)
@limit("default")
async def unlock_customer(
    request: Request,
    customer_id: UUID,
    body: ReasonedRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Lift the sign-in pause after too many wrong passwords."""
    _ = request
    await _customer_action(
        service.unlock_customer(db, admin, customer_id, body.reason, body.confirmed)
    )


@router.post("/customers/{customer_id}/confirm-email", status_code=204)
@limit("default")
async def confirm_customer_email(
    request: Request,
    customer_id: UUID,
    body: ReasonedRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Mark the customer's email confirmed (so they can check out) when they cannot use the link."""
    _ = request
    await _customer_action(
        service.confirm_customer_email(db, admin, customer_id, body.reason, body.confirmed)
    )


# -- dashboard and jobs ---------------------------------------------------------------------


@router.get("/dashboard", response_model=DashboardResponse)
@limit("default")
async def dashboard(
    request: Request,
    days: int = 30,
    _admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> DashboardResponse:
    """Orders by status and paid totals per currency for the last `days` (1 to 365), plus what
    needs attention right now."""
    _ = request
    if not 1 <= days <= 365:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "invalid_days",
            "days must be 1 to 365",
            field="days",
        )
    return await service.dashboard(db, days)


@router.get("/ops/dead-letters", response_model=PaginatedResponse[DeadLetterRow])
@limit("default")
async def dead_letters(
    request: Request,
    task: str | None = None,
    params: PaginationParams = Depends(pagination),
    _admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[DeadLetterRow]:
    """Background jobs that failed and need a person (the payload is never shown)."""
    _ = request
    rows, total = await service.list_dead_letters(
        db, task, params.page_size, (params.page - 1) * params.page_size
    )
    return PaginatedResponse.build([DeadLetterRow.model_validate(r) for r in rows], total, params)


@router.get("/ops/outbox", response_model=OutboxSummary)
@limit("default")
async def outbox(
    request: Request,
    _admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> OutboxSummary:
    """Task queue health: counts by status and how long the oldest pending task has waited."""
    _ = request
    return await service.outbox_summary(db)


@router.post("/ops/dead-letters/{dead_letter_id}/dismiss", status_code=204)
@limit("default")
async def dismiss_dead_letter(
    request: Request,
    dead_letter_id: UUID,
    body: ReasonedRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.dismiss_dead_letter(db, admin, dead_letter_id, body.reason, body.confirmed)
    except UnconfirmedError as exc:
        raise _unconfirmed(exc) from None
    except service.DeadLetterNotFoundError as exc:
        raise _not_found("dead_letter_not_found", exc) from None


@router.post("/ops/dead-letters/{dead_letter_id}/replay", status_code=204)
@limit("default")
async def replay_dead_letter(
    request: Request,
    dead_letter_id: UUID,
    body: ReasonedRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Queue a failed email again (e.g. after the provider account is fixed). Other jobs are
    re-driven by repeating the action that created them."""
    _ = request
    try:
        await service.replay_notification(db, admin, dead_letter_id, body.reason, body.confirmed)
    except UnconfirmedError as exc:
        raise _unconfirmed(exc) from None
    except service.DeadLetterNotFoundError as exc:
        raise _not_found("dead_letter_not_found", exc) from None
    except service.ReplayUnavailableError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "replay_unavailable", str(exc)) from None


# -- email suppressions -------------------------------------------------------------------------


@router.get("/notify/suppressions", response_model=PaginatedResponse[SuppressionRow])
@limit("default")
async def list_suppressions(
    request: Request,
    email: str | None = None,
    params: PaginationParams = Depends(pagination),
    _admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[SuppressionRow]:
    """Addresses we stopped writing to after a bounce, complaint or block."""
    _ = request
    rows, total = await service.list_suppressions(
        db, email, params.page_size, (params.page - 1) * params.page_size
    )
    return PaginatedResponse.build([SuppressionRow.model_validate(r) for r in rows], total, params)


@router.post("/notify/suppressions/{suppression_id}/lift", status_code=204)
@limit("default")
async def lift_suppression(
    request: Request,
    suppression_id: UUID,
    body: ReasonedRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Allow mail to an address again, once its owner has fixed the cause."""
    _ = request
    try:
        await service.lift_suppression(db, admin, suppression_id, body.reason, body.confirmed)
    except UnconfirmedError as exc:
        raise _unconfirmed(exc) from None
    except service.SuppressionNotFoundError as exc:
        raise _not_found("suppression_not_found", exc) from None
