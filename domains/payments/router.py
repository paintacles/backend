"""Payment routes. Amounts come from orders; the client only names which
order to pay and (for refunds) how much with what reason.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_customer
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import TokenPayload
from domains.billing.errors import CardNotFoundError
from domains.orders.errors import (
    IllegalOrderTransitionError,
    OrderNotFoundError,
    UnsupportedCurrencyError,
)
from domains.payments import service
from domains.payments.errors import (
    AuthorizationMismatchError,
    AuthorizationRejectedError,
    OrderNotPayableError,
    OverRefundError,
    PaymentInProgressError,
    PaymentNotAwaitingActionError,
    PaymentNotFoundError,
    PaymentProviderUnavailableError,
    PaymentUnderReviewError,
    RefundNotAllowedError,
    RefundRequestNotFoundError,
    RefundRequestNotOpenError,
    TooManyAttemptsError,
    TooManyRefundRequestsError,
)
from domains.payments.schemas import (
    AuthorizeRequest,
    PaymentResponse,
    PayOrderRequest,
    RefundRequestCreate,
    RefundRequestResponse,
    TransactionResponse,
)
from domains.promotions.errors import PromotionHoldLapsedError

router = APIRouter(prefix="/payments", tags=["payments"])


def _unavailable(exc: PaymentProviderUnavailableError) -> AppError:
    # Outcome unknown (the intent is durable and the sweep resolves it). Never "failed".
    return AppError(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "payment_provider_unavailable",
        "The payment provider did not respond. Do not retry yet; check the payment status shortly.",
        meta={"payment_id": str(exc.payment_id)},
    )


@router.post("/orders/{order_id}/pay", response_model=PaymentResponse, status_code=201)
@limit("card")
@limit("card_ip")
async def pay_order(
    request: Request,
    order_id: UUID,
    body: PayOrderRequest,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaymentResponse:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        return await service.initiate(
            db,
            customer_id,
            order_id,
            actor=f"customer:{customer_id}",
            card=body.card,
            saved_card_id=body.saved_card_id,
            save_card=body.save_card,
        )
    except OrderNotPayableError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "order_not_payable", str(exc)) from exc
    except PromotionHoldLapsedError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "promotion_hold_lapsed",
            "The offer on this order is no longer available. Cancel the order and check out again.",
        ) from exc
    except (OrderNotFoundError, IllegalOrderTransitionError) as exc:
        raise AppError(status.HTTP_409_CONFLICT, "order_not_payable", str(exc)) from exc
    except UnsupportedCurrencyError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "unsupported_currency",
            str(exc),
            field="currency",
        ) from exc
    except CardNotFoundError as exc:
        raise AppError(
            status.HTTP_404_NOT_FOUND,
            "card_not_found",
            "Saved card not found",
            field="saved_card_id",
        ) from exc
    except PaymentInProgressError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "payment_in_progress", str(exc)) from exc
    except PaymentUnderReviewError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "payment_under_review",
            "This payment needs a manual review before it can continue. Please contact support.",
        ) from exc
    except TooManyAttemptsError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "too_many_attempts", str(exc)) from exc
    except PaymentProviderUnavailableError as exc:
        raise _unavailable(exc) from exc


@router.post("/{payment_id}/authorize", response_model=PaymentResponse)
@limit("card")
@limit("card_ip")
async def authorize_payment(
    request: Request,
    payment_id: UUID,
    body: AuthorizeRequest,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaymentResponse:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        return await service.continue_authorization(
            db, customer_id, payment_id, body, actor=f"customer:{customer_id}"
        )
    except PaymentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "payment_not_found", str(exc)) from exc
    except PaymentNotAwaitingActionError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "payment_not_awaiting_action", str(exc)) from exc
    except AuthorizationMismatchError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "authorization_type_mismatch",
            str(exc),
            meta={"expected": exc.expected},
        ) from exc
    except AuthorizationRejectedError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "authorization_rejected",
            "The authorization was rejected. Check it and try again.",
        ) from exc
    except TooManyAttemptsError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "too_many_attempts", str(exc)) from exc
    except PaymentProviderUnavailableError as exc:
        raise _unavailable(exc) from exc


@router.get("/orders/{order_id}", response_model=PaymentResponse)
@limit("default")
async def get_payment(
    request: Request,
    order_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaymentResponse:
    _ = request
    try:
        return await service.get_for_order(db, UUID(payload.sub), order_id)
    except PaymentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "payment_not_found", str(exc)) from exc


@router.post(
    "/{payment_id}/refund-requests",
    response_model=RefundRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
@limit("default")
async def request_refund(
    request: Request,
    payment_id: UUID,
    body: RefundRequestCreate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> RefundRequestResponse:
    """Ask for a refund. Moves no money: an admin decides."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        return await service.request_refund(
            db,
            customer_id,
            payment_id,
            body.amount_minor,
            body.reason,
            body.note,
            actor=f"customer:{customer_id}",
        )
    except PaymentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "payment_not_found", str(exc)) from exc
    except RefundNotAllowedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "refund_not_allowed", str(exc)) from exc
    except OverRefundError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "over_refund", str(exc)) from exc
    except TooManyRefundRequestsError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "too_many_refund_requests", str(exc)) from exc


@router.get(
    "/{payment_id}/refund-requests", response_model=PaginatedResponse[RefundRequestResponse]
)
@limit("default")
async def list_refund_requests(
    request: Request,
    payment_id: UUID,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[RefundRequestResponse]:
    _ = request
    try:
        items, total = await service.list_my_refund_requests(
            db, UUID(payload.sub), payment_id, params.page, params.page_size
        )
    except PaymentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "payment_not_found", str(exc)) from exc
    return PaginatedResponse.build(items, total, params)


@router.post(
    "/{payment_id}/refund-requests/{request_id}/cancel", response_model=RefundRequestResponse
)
@limit("default")
async def cancel_refund_request(
    request: Request,
    payment_id: UUID,
    request_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> RefundRequestResponse:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        return await service.cancel_refund_request(
            db, customer_id, payment_id, request_id, actor=f"customer:{customer_id}"
        )
    except (PaymentNotFoundError, RefundRequestNotFoundError) as exc:
        raise AppError(
            status.HTTP_404_NOT_FOUND, "refund_request_not_found", "Refund request not found"
        ) from exc
    except RefundRequestNotOpenError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "refund_request_not_open", str(exc)) from exc


@router.get("/{payment_id}/transactions", response_model=PaginatedResponse[TransactionResponse])
@limit("default")
async def list_transactions(
    request: Request,
    payment_id: UUID,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[TransactionResponse]:
    _ = request
    try:
        items, total = await service.transactions(
            db, UUID(payload.sub), payment_id, params.page, params.page_size
        )
    except PaymentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "payment_not_found", str(exc)) from exc
    return PaginatedResponse.build(items, total, params)
