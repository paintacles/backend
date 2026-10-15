"""Order routes. Checkout requires Idempotency-Key; without it the route
refuses (400) rather than risking a double order on retry.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_customer
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams
from core.rate_limit import limit
from core.security import TokenPayload
from domains.customers.errors import AddressNotFoundError
from domains.orders import service
from domains.orders.errors import (
    CartConvertedError,
    CartEmptyError,
    CartNotFoundError,
    IllegalOrderTransitionError,
    OrderNotFoundError,
    UnsupportedCurrencyError,
    VariantUnavailableError,
)
from domains.orders.schemas import (
    CartItemAdd,
    CartResponse,
    CheckoutRequest,
    OrderResponse,
    customer_view,
)

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("/carts", response_model=CartResponse, status_code=201)
@limit("default")
async def create_cart(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    _ = request
    return await service.create_cart(db, UUID(payload.sub))


@router.post("/carts/{cart_id}/items", response_model=CartResponse)
@limit("default")
async def add_item(
    request: Request,
    cart_id: UUID,
    body: CartItemAdd,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    _ = request
    try:
        return await service.add_item(db, UUID(payload.sub), cart_id, body)
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    except CartConvertedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cart_converted", str(exc)) from exc
    except VariantUnavailableError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "variant_unavailable", str(exc)) from exc


@router.post("/checkout", response_model=OrderResponse, status_code=201)
@limit("checkout")
async def checkout(
    request: Request,
    body: CheckoutRequest,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
) -> OrderResponse:
    _ = request
    if not idempotency_key:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "idempotency_key_required",
            "Idempotency-Key header is required",
        )
    customer_id = UUID(payload.sub)
    try:
        order, _ = await service.checkout(
            db, customer_id, body, idempotency_key, actor=f"customer:{customer_id}"
        )
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    except (CartConvertedError, CartEmptyError) as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cart_unusable", str(exc)) from exc
    except AddressNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "address_not_found", str(exc)) from exc
    except VariantUnavailableError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "variant_unavailable", str(exc)) from exc
    except UnsupportedCurrencyError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "unsupported_currency",
            str(exc),
            field="currency",
        ) from exc
    return customer_view(order)


@router.get("", response_model=PaginatedResponse[OrderResponse])
@limit("default")
async def list_orders(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[OrderResponse]:
    _ = request
    params = PaginationParams(page=page, page_size=page_size)
    items, total = await service.list_orders(db, UUID(payload.sub), params.page, params.page_size)
    return PaginatedResponse.build([customer_view(o) for o in items], total, params)


@router.get("/{order_id}", response_model=OrderResponse)
@limit("default")
async def get_order(
    request: Request,
    order_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    _ = request
    try:
        return customer_view(await service.get_order(db, UUID(payload.sub), order_id))
    except OrderNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "order_not_found", str(exc)) from exc


@router.post("/{order_id}/cancel", response_model=OrderResponse)
@limit("default")
async def cancel_order(
    request: Request,
    order_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        return customer_view(
            await service.cancel(db, customer_id, order_id, actor=f"customer:{customer_id}")
        )
    except OrderNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "order_not_found", str(exc)) from exc
    except IllegalOrderTransitionError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc
