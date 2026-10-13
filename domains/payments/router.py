"""Payment routes. Amounts come from orders; the client only names which
order to pay and (for refunds) how much with what reason.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_customer
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams
from core.rate_limit import limit
from core.security import TokenPayload
from domains.orders.errors import IllegalOrderTransitionError, OrderNotFoundError
from domains.payments import service
from domains.payments.errors import (
    OrderNotPayableError,
    OverRefundError,
    PaymentNotFoundError,
    RefundNotAllowedError,
)
from domains.payments.schemas import PaymentResponse, RefundRequest, TransactionResponse

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post("/orders/{order_id}/pay", response_model=PaymentResponse, status_code=201)
@limit("checkout")
async def pay_order(
    request: Request,
    order_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaymentResponse:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        return await service.initiate(db, customer_id, order_id, actor=f"customer:{customer_id}")
    except OrderNotPayableError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "order_not_payable", str(exc)) from exc
    except (OrderNotFoundError, IllegalOrderTransitionError) as exc:
        raise AppError(status.HTTP_409_CONFLICT, "order_not_payable", str(exc)) from exc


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


@router.post("/{payment_id}/refund", response_model=PaymentResponse)
@limit("default")
async def refund_payment(
    request: Request,
    payment_id: UUID,
    body: RefundRequest,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaymentResponse:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        return await service.refund(
            db,
            customer_id,
            payment_id,
            body.amount_minor,
            body.reason,
            actor=f"customer:{customer_id}",
        )
    except PaymentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "payment_not_found", str(exc)) from exc
    except RefundNotAllowedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "refund_not_allowed", str(exc)) from exc
    except OverRefundError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "over_refund", str(exc)) from exc


@router.get("/{payment_id}/transactions", response_model=PaginatedResponse[TransactionResponse])
@limit("default")
async def list_transactions(
    request: Request,
    payment_id: UUID,
    page: int = 1,
    page_size: int = 20,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[TransactionResponse]:
    _ = request
    params = PaginationParams(page=page, page_size=page_size)
    try:
        items, total = await service.transactions(
            db, UUID(payload.sub), payment_id, params.page, params.page_size
        )
    except PaymentNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "payment_not_found", str(exc)) from exc
    return PaginatedResponse.build(items, total, params)
