"""Admin refund desk: review customer refund requests, decide them, or refund directly.

Every mutation needs the admin role, a written reason (10+ chars) AND an explicit
`confirmed: true`, and leaves an order event naming the admin (principle 9: refunds
need explicit intent and a reconcilable record). Approving is the only step that
calls the payment provider; the money itself still settles asynchronously.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_admin
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import TokenPayload
from domains.payments import service
from domains.payments.errors import (
    OverRefundError,
    PaymentNotFoundError,
    PaymentProviderUnavailableError,
    RefundNotAllowedError,
    RefundNotConfirmedError,
    RefundRequestNotFoundError,
    RefundRequestNotOpenError,
    TooManyRefundRequestsError,
)
from domains.payments.models import Payment, RefundRequest, RefundRequestStatus
from domains.payments.schemas import (
    AdminRefundCreate,
    AdminRefundRequestResponse,
    RefundDecisionRequest,
)

router = APIRouter(prefix="/payments/admin", tags=["payments-admin"])


def _view(req: RefundRequest, order_id: UUID, payment_status: str) -> AdminRefundRequestResponse:
    return AdminRefundRequestResponse(
        id=req.id,
        payment_id=req.payment_id,
        amount_minor=req.amount_minor,
        reason=req.reason,
        note=req.note,
        status=req.status.value,
        decided_at=req.decided_at,
        created_at=req.created_at,
        order_id=order_id,
        payment_status=payment_status,
        requested_by=req.requested_by,
        decided_by=req.decided_by,
        decision_reason=req.decision_reason,
        payment_transaction_id=req.payment_transaction_id,
    )


def _view_decision(result: tuple[RefundRequest, Payment]) -> AdminRefundRequestResponse:
    req, payment = result
    return _view(req, payment.order_id, payment.status.value)


def _errors(exc: Exception) -> AppError:
    if isinstance(exc, RefundNotConfirmedError):
        return AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc))
    if isinstance(exc, PaymentNotFoundError):
        return AppError(status.HTTP_404_NOT_FOUND, "payment_not_found", str(exc))
    if isinstance(exc, RefundRequestNotFoundError):
        return AppError(status.HTTP_404_NOT_FOUND, "refund_request_not_found", str(exc))
    if isinstance(exc, RefundRequestNotOpenError):
        return AppError(status.HTTP_409_CONFLICT, "refund_request_not_open", str(exc))
    if isinstance(exc, RefundNotAllowedError):
        return AppError(status.HTTP_409_CONFLICT, "refund_not_allowed", str(exc))
    if isinstance(exc, OverRefundError):
        return AppError(status.HTTP_409_CONFLICT, "over_refund", str(exc))
    if isinstance(exc, TooManyRefundRequestsError):
        return AppError(status.HTTP_409_CONFLICT, "too_many_refund_requests", str(exc))
    if isinstance(exc, PaymentProviderUnavailableError):
        # The approval is recorded and the refund replays automatically: do not decide again.
        return AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "payment_provider_unavailable",
            "Approved and recorded; the provider did not answer. The refund is retried automatically.",
            meta={"payment_id": str(exc.payment_id)},
        )
    raise exc


@router.get("/refund-requests", response_model=PaginatedResponse[AdminRefundRequestResponse])
@limit("default")
async def list_refund_requests(
    request: Request,
    status_filter: RefundRequestStatus | None = Query(
        RefundRequestStatus.REQUESTED, alias="status"
    ),
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[AdminRefundRequestResponse]:
    """The work queue. Defaults to undecided requests, oldest first."""
    _ = request, payload
    rows, total = await service.list_refund_requests_admin(
        db, status_filter, params.page, params.page_size
    )
    return PaginatedResponse.build([_view(r, oid, st) for r, oid, st in rows], total, params)


@router.post("/refund-requests/{request_id}/approve", response_model=AdminRefundRequestResponse)
@limit("default")
async def approve_refund_request(
    request: Request,
    request_id: UUID,
    body: RefundDecisionRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminRefundRequestResponse:
    """Approve and send to the provider. The refund settles later (days for cards)."""
    _ = request
    try:
        return _view_decision(
            await service.approve_refund_request(
                db, request_id, body.reason, body.confirmed, actor=f"admin:{payload.sub}"
            )
        )
    except (
        RefundNotConfirmedError,
        RefundRequestNotFoundError,
        RefundRequestNotOpenError,
        RefundNotAllowedError,
        OverRefundError,
        PaymentProviderUnavailableError,
    ) as exc:
        raise _errors(exc) from exc


@router.post("/refund-requests/{request_id}/reject", response_model=AdminRefundRequestResponse)
@limit("default")
async def reject_refund_request(
    request: Request,
    request_id: UUID,
    body: RefundDecisionRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminRefundRequestResponse:
    _ = request
    try:
        return _view_decision(
            await service.reject_refund_request(
                db, request_id, body.reason, body.confirmed, actor=f"admin:{payload.sub}"
            )
        )
    except (RefundNotConfirmedError, RefundRequestNotFoundError, RefundRequestNotOpenError) as exc:
        raise _errors(exc) from exc


@router.post(
    "/{payment_id}/refunds",
    response_model=AdminRefundRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
@limit("default")
async def refund_directly(
    request: Request,
    payment_id: UUID,
    body: AdminRefundCreate,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminRefundRequestResponse:
    """Refund without a customer request (e.g. a duplicate charge). Same safeguards."""
    _ = request
    try:
        return _view_decision(
            await service.admin_refund(
                db,
                payment_id,
                body.amount_minor,
                body.refund_reason,
                body.note,
                body.reason,
                body.confirmed,
                actor=f"admin:{payload.sub}",
            )
        )
    except (
        RefundNotConfirmedError,
        PaymentNotFoundError,
        RefundNotAllowedError,
        OverRefundError,
        TooManyRefundRequestsError,
        PaymentProviderUnavailableError,
    ) as exc:
        raise _errors(exc) from exc
