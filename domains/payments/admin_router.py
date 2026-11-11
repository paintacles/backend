"""Admin refund desk: review customer refund requests, decide them, or refund directly.
Also the payment review desk: decide charges that must not count as an order's payment
(provider/order mismatches and duplicate charges).

Every mutation needs the admin role, a written reason (10+ chars) AND an explicit
`confirmed: true`, and leaves an order event naming the admin (principle 9: refunds
need explicit intent and a reconcilable record). Two actions need an owner: a direct refund
(no customer request behind it) and attesting that a flagged charge was handled outside
Paintacles, since neither has a second person's request or evidence to lean on. Approving is the only step that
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
from domains.admin.console_schemas import AdminPayment
from domains.admin.console_service import payment_view
from domains.admin.deps import require_owner
from domains.admin.errors import UnconfirmedError
from domains.admin.models import Admin
from domains.payments import service
from domains.payments.errors import (
    ChargeCheckUnavailableError,
    ChargeNotRefundableError,
    ManualRefundNotPendingError,
    OfflinePaymentNotAllowedError,
    OfflineReferenceReusedError,
    OrderNotPayableError,
    OverRefundError,
    PaymentNotFoundError,
    PaymentProviderUnavailableError,
    PaymentReviewNotFoundError,
    PaymentReviewNotOpenError,
    RefundNotAllowedError,
    RefundNotConfirmedError,
    RefundNotFoundError,
    RefundRequestNotFoundError,
    RefundRequestNotOpenError,
    ReviewRefundUnsupportedError,
    TooManyRefundRequestsError,
)
from domains.payments.models import (
    Payment,
    PaymentReview,
    PaymentReviewKind,
    PaymentReviewStatus,
    RefundRequest,
    RefundRequestStatus,
)
from domains.payments.repository import ReviewRow
from domains.payments.schemas import (
    AdminPaymentReviewResponse,
    AdminRefundCreate,
    AdminRefundRequestResponse,
    ManualRefundSentRequest,
    OfflinePaymentRequest,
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
    if isinstance(exc, PaymentReviewNotFoundError):
        return AppError(status.HTTP_404_NOT_FOUND, "review_not_found", str(exc))
    if isinstance(exc, PaymentReviewNotOpenError):
        return AppError(
            status.HTTP_409_CONFLICT,
            "review_not_open",
            str(exc),
            meta={"status": exc.status},
        )
    if isinstance(exc, ChargeNotRefundableError):
        return AppError(
            status.HTTP_409_CONFLICT,
            "charge_not_refundable",
            "The provider no longer shows this charge as captured for the flagged amount. "
            "Nothing was changed. If the money was already returned, close the review as handled "
            "externally.",
            meta={"provider_status": exc.provider_status},
        )
    if isinstance(exc, ReviewRefundUnsupportedError):
        return AppError(
            status.HTTP_409_CONFLICT,
            "refund_not_supported",
            f"Paintacles cannot refund this charge itself ({exc.why}). Refund it in the provider "
            "dashboard, then close the review as handled externally.",
        )
    if isinstance(exc, ChargeCheckUnavailableError):
        # Raised BEFORE anything is recorded: unlike the approval case below, retry freely.
        return AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "payment_provider_unavailable",
            "The provider did not answer. Nothing was changed; try again shortly.",
            meta={"payment_id": str(exc.payment_id)},
        )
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
    owner: Admin = Depends(require_owner),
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
                actor=f"admin:{owner.id}",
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


# -- offline payments and their manual refunds -------------------------------------------------


@router.post("/orders/{order_id}/offline", response_model=AdminPayment)
@limit("default")
async def record_offline_payment(
    request: Request,
    order_id: UUID,
    body: OfflinePaymentRequest,
    owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> AdminPayment:
    """Record money received outside the card processor for an admin-created order. Owner only.
    The amount is the order total. The order is paid exactly as after a card payment."""
    _ = request
    try:
        payment = await service.record_offline_payment(
            db, owner, order_id, body.method, body.reference, body.reason, body.confirmed
        )
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc
    except OrderNotPayableError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "order_not_found", str(exc)) from exc
    except OfflinePaymentNotAllowedError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "offline_payment_not_allowed",
            "An offline payment can be recorded only on an admin-created order that is waiting "
            "for payment and has no payment in progress.",
            meta={"state": exc.state},
        ) from exc
    except OfflineReferenceReusedError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "offline_reference_reused",
            "This reference already paid another order. Use the reference of this payment.",
        ) from exc
    return payment_view(payment)


@router.post("/refunds/{transaction_id}/manual-sent", response_model=AdminPayment)
@limit("default")
async def confirm_manual_refund(
    request: Request,
    transaction_id: UUID,
    body: ManualRefundSentRequest,
    owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> AdminPayment:
    """Confirm that the owner sent the money for a refund on an offline payment. Owner only.
    Only now does the payment read as refunded."""
    _ = request
    try:
        payment = await service.confirm_manual_refund(
            db, owner, transaction_id, body.method, body.reference, body.reason, body.confirmed
        )
    except UnconfirmedError as exc:
        raise AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc
    except RefundNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "refund_not_found", str(exc)) from exc
    except ManualRefundNotPendingError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "manual_refund_not_pending",
            "This is not a manual refund that is still waiting to be sent.",
            meta={"status": exc.status},
        ) from exc
    return payment_view(payment)


# -- payment reviews -----------------------------------------------------------------------


def _review_view(row: ReviewRow) -> AdminPaymentReviewResponse:
    r: PaymentReview = row.review
    return AdminPaymentReviewResponse(
        id=r.id,
        kind=r.kind.value,
        status=r.status.value,
        why=r.why,
        payment_id=r.payment_id,
        order_id=row.order_id,
        payment_status=row.payment_status,
        expected_minor=row.expected_minor,
        charged_minor=r.charged_minor,
        charged_currency=r.charged_currency,
        provider_charge_ref=row.provider_charge_ref,
        refund_transaction_id=r.refund_txn_id,
        refund_status=row.refund_status,
        decided_by=r.decided_by,
        decision_reason=r.decision_reason,
        decided_at=r.decided_at,
        resolved_at=r.resolved_at,
        created_at=r.created_at,
    )


@router.get("/reviews", response_model=PaginatedResponse[AdminPaymentReviewResponse])
@limit("default")
async def list_reviews(
    request: Request,
    status_filter: PaymentReviewStatus | None = Query(PaymentReviewStatus.OPEN, alias="status"),
    kind: PaymentReviewKind | None = Query(None),
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[AdminPaymentReviewResponse]:
    """Charges waiting for a decision (default), or any status. Oldest first."""
    _ = request, payload
    rows, total = await service.list_reviews_admin(
        db, status_filter, kind, params.page, params.page_size
    )
    return PaginatedResponse.build([_review_view(r) for r in rows], total, params)


@router.get("/reviews/{review_id}", response_model=AdminPaymentReviewResponse)
@limit("default")
async def get_review(
    request: Request,
    review_id: UUID,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminPaymentReviewResponse:
    _ = request, payload
    try:
        return _review_view(await service.get_review_admin(db, review_id))
    except PaymentReviewNotFoundError as exc:
        raise _errors(exc) from exc


async def _review_after(db: AsyncSession, review: PaymentReview) -> AdminPaymentReviewResponse:
    return _review_view(await service.get_review_admin(db, review.id))


@router.post("/reviews/{review_id}/refund", response_model=AdminPaymentReviewResponse)
@limit("default")
async def refund_review(
    request: Request,
    review_id: UUID,
    body: RefundDecisionRequest,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminPaymentReviewResponse:
    """Return the captured charge through the provider. Settles later (days for cards)."""
    _ = request
    try:
        review, _payment = await service.refund_review(
            db, review_id, body.reason, body.confirmed, actor=f"admin:{payload.sub}"
        )
        return await _review_after(db, review)
    except (
        RefundNotConfirmedError,
        PaymentReviewNotFoundError,
        PaymentReviewNotOpenError,
        ChargeNotRefundableError,
        ReviewRefundUnsupportedError,
        PaymentProviderUnavailableError,
    ) as exc:
        raise _errors(exc) from exc


@router.post("/reviews/{review_id}/close-external", response_model=AdminPaymentReviewResponse)
@limit("default")
async def close_review_external(
    request: Request,
    review_id: UUID,
    body: RefundDecisionRequest,
    owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> AdminPaymentReviewResponse:
    """Attest the money was handled outside Paintacles. The reason must say what was done."""
    _ = request
    try:
        review, _payment = await service.close_review_external(
            db, review_id, body.reason, body.confirmed, actor=f"admin:{owner.id}"
        )
        return await _review_after(db, review)
    except (
        RefundNotConfirmedError,
        PaymentReviewNotFoundError,
        PaymentReviewNotOpenError,
    ) as exc:
        raise _errors(exc) from exc
