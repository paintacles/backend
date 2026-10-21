"""Order routes. Checkout requires Idempotency-Key; without it the route
refuses (400) rather than risking a double order on retry.

Flow: carts (one active cart per customer) -> quote (the price before an order exists)
-> checkout (the order, with the total the customer saw as a guard) -> pay -> a short hold
during which the customer can still cancel for an automatic full refund -> print.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import order_hold_minutes
from core.db import get_db
from core.dependencies import require_customer
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import TokenPayload
from domains.customers.errors import AddressNotFoundError, EmailNotVerifiedError
from domains.fulfillment import repository as fulfillment_repo
from domains.fulfillment.errors import DestinationNotServedError, ShippingUnavailableError
from domains.orders import service
from domains.orders.errors import (
    CartConvertedError,
    CartEmptyError,
    CartItemNotFoundError,
    CartNotFoundError,
    IllegalOrderTransitionError,
    OrderInProductionError,
    OrderNotFoundError,
    PriceChangedError,
    UnsupportedCurrencyError,
    VariantUnavailableError,
)
from domains.orders.schemas import (
    CartItemAdd,
    CartItemSet,
    CartMergeRequest,
    CartMergeResponse,
    CartPreviewRequest,
    CartPreviewResponse,
    CartResponse,
    CartSkippedLine,
    CheckoutRequest,
    FulfillmentSummary,
    GiftUpdate,
    OrderResponse,
    QuoteLineResponse,
    QuoteRequest,
    QuoteResponse,
    UnavailableLine,
    customer_view,
)
from domains.promotions.errors import CodeInvalidError, PromotionNotApplicableError
from domains.promotions.schemas import CodeApply

router = APIRouter(prefix="/orders", tags=["orders"])


def _unsupported(exc: UnsupportedCurrencyError) -> AppError:
    return AppError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "unsupported_currency",
        str(exc),
        field="currency",
    )


def _unavailable(exc: VariantUnavailableError) -> AppError:
    return AppError(
        status.HTTP_409_CONFLICT,
        "currency_unavailable" if exc.reason == "currency_unavailable" else "variant_unavailable",
        str(exc),
        meta={"variant_id": str(exc.variant_id), "reason": exc.reason},
    )


def _shipping_errors(exc: Exception, field: str) -> AppError | None:
    if isinstance(exc, ShippingUnavailableError):
        return AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "shipping_unavailable",
            "We cannot price shipping right now. Please try again in a moment.",
        )
    if isinstance(exc, DestinationNotServedError):
        return AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "destination_not_served",
            "We cannot ship these items to that country.",
            field=field,
        )
    return None


def _quote_response(result: service.Quote, code: str) -> QuoteResponse:
    """The customer view of a quote: nothing internal. Also what a `price_changed` refusal
    carries, so the client can show the new total without a second request."""
    b = result.breakdown
    return QuoteResponse(
        currency=code,
        lines=[
            QuoteLineResponse(
                variant_id=vid,
                sku=sku,
                title=title,
                quantity=qty,
                unit_minor=unit,
                line_total_minor=unit * qty,
                discount_minor=result.discount_by_variant.get(str(vid), 0),
            )
            for vid, sku, title, qty, unit, _cost in result.lines
        ],
        subtotal_minor=b.subtotal_minor,
        promotion=result.applied,
        discount_minor=b.discount_minor,
        shipping_minor=b.shipping_minor,
        shipping_label=b.shipping_rule,
        tax_minor=b.tax_minor,
        total_minor=b.total_minor,
        production_days=result.production_days,
        hold_minutes=order_hold_minutes(),
        fx=({"per_usd": b.fx["per_usd"]} if b.fx else None),
        unavailable=[UnavailableLine(variant_id=v, reason=r) for v, r in result.unavailable],
    )


async def _cart_response(
    db: AsyncSession, customer_id: UUID, cart, requested_currency: str | None
) -> CartResponse:
    try:
        currency = await service.resolve_currency(db, customer_id, requested_currency)
    except UnsupportedCurrencyError as exc:
        raise _unsupported(exc) from exc
    return await service.cart_view(db, cart, currency)


@router.post("/carts", response_model=CartResponse, status_code=201)
@limit("default")
async def create_cart(
    request: Request,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    """The active cart, created when there is none (never a second one)."""
    _ = request
    customer_id = UUID(payload.sub)
    return await _cart_response(
        db, customer_id, await service.create_cart(db, customer_id), currency
    )


@router.post("/cart-preview", response_model=CartPreviewResponse)
@limit("default")
async def preview_cart(
    request: Request, body: CartPreviewRequest, db: AsyncSession = Depends(get_db)
) -> CartPreviewResponse:
    """Price and check a cart kept in the browser, no sign-in needed. The same prices and the same
    availability rule as the real cart; no shipping (that needs an address)."""
    _ = request
    try:
        return await service.preview_lines(db, body.items, body.currency)
    except UnsupportedCurrencyError as exc:
        raise _unsupported(exc) from exc


@router.post("/carts/merge", response_model=CartMergeResponse)
@limit("default")
async def merge_cart(
    request: Request,
    body: CartMergeRequest,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartMergeResponse:
    """Right after sign-in or sign-up: fold the cart the browser kept into the account's cart.
    Safe to repeat. Lines that cannot be bought come back in `skipped`, not in the cart."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        code = await service.resolve_currency(db, customer_id, currency)
    except UnsupportedCurrencyError as exc:
        raise _unsupported(exc) from exc
    cart, skipped = await service.merge_items(db, customer_id, body.items, code)
    return CartMergeResponse(
        cart=await service.cart_view(db, cart, code),
        skipped=[CartSkippedLine(variant_id=v, reason=r) for v, r in skipped],
    )


@router.get("/carts/active", response_model=CartResponse)
@limit("default")
async def get_active_cart(
    request: Request,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        cart = await service.get_active_cart(db, customer_id)
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", "No active cart") from exc
    return await _cart_response(db, customer_id, cart, currency)


@router.get("/carts/{cart_id}", response_model=CartResponse)
@limit("default")
async def get_cart(
    request: Request,
    cart_id: UUID,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        cart = await service.get_cart(db, customer_id, cart_id)
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    return await _cart_response(db, customer_id, cart, currency)


@router.post("/carts/{cart_id}/items", response_model=CartResponse)
@limit("default")
async def add_item(
    request: Request,
    cart_id: UUID,
    body: CartItemAdd,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        code = await service.resolve_currency(db, customer_id, currency)
        cart = await service.add_item(db, customer_id, cart_id, body, code)
    except UnsupportedCurrencyError as exc:
        raise _unsupported(exc) from exc
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    except CartConvertedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cart_converted", str(exc)) from exc
    except VariantUnavailableError as exc:
        raise _unavailable(exc) from exc
    return await service.cart_view(db, cart, code)


@router.patch("/carts/{cart_id}/items/{item_id}", response_model=CartResponse)
@limit("default")
async def set_item_quantity(
    request: Request,
    cart_id: UUID,
    item_id: UUID,
    body: CartItemSet,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    _ = request
    customer_id = UUID(payload.sub)
    try:
        code = await service.resolve_currency(db, customer_id, currency)
        cart = await service.set_item_quantity(
            db, customer_id, cart_id, item_id, body.quantity, code
        )
    except UnsupportedCurrencyError as exc:
        raise _unsupported(exc) from exc
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    except CartItemNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_item_not_found", str(exc)) from exc
    except CartConvertedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cart_converted", str(exc)) from exc
    except VariantUnavailableError as exc:
        raise _unavailable(exc) from exc
    return await service.cart_view(db, cart, code)


@router.delete("/carts/{cart_id}/items/{item_id}", response_model=CartResponse)
@limit("default")
async def remove_item(
    request: Request,
    cart_id: UUID,
    item_id: UUID,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    """Remove a line; returns the cart as it now stands."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        cart = await service.remove_item(db, customer_id, cart_id, item_id)
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    except CartItemNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_item_not_found", str(exc)) from exc
    except CartConvertedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cart_converted", str(exc)) from exc
    return await _cart_response(db, customer_id, cart, currency)


@router.post("/carts/{cart_id}/acknowledge", response_model=CartResponse)
@limit("default")
async def acknowledge_cart(
    request: Request,
    cart_id: UUID,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    """The customer has seen the cart as it is now (its `changes`): remember these prices and
    availability so the same change is not reported again. Checkout still charges the live
    price and still needs `expected_total_minor`."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        code = await service.resolve_currency(db, customer_id, currency)
        cart = await service.acknowledge_cart(db, customer_id, cart_id, code)
    except UnsupportedCurrencyError as exc:
        raise _unsupported(exc) from exc
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    except CartConvertedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cart_converted", str(exc)) from exc
    return await service.cart_view(db, cart, code)


@router.put("/carts/{cart_id}/promotion", response_model=CartResponse)
@limit("promo")
async def apply_promotion(
    request: Request,
    cart_id: UUID,
    body: CodeApply,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    """Apply a discount code to the cart. A code that does not work for this customer is always
    `422 code_invalid`, whatever the reason (so codes cannot be probed). A code that is theirs
    but takes nothing off this cart is `409 promotion_not_applicable`."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        code = await service.resolve_currency(db, customer_id, currency)
        cart = await service.apply_promotion(db, customer_id, cart_id, body.code, code)
    except UnsupportedCurrencyError as exc:
        raise _unsupported(exc) from exc
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    except CartConvertedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cart_converted", str(exc)) from exc
    except CodeInvalidError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "code_invalid",
            "This code is not valid.",
            field="code",
        ) from exc
    except PromotionNotApplicableError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "promotion_not_applicable",
            "This code does not apply to the items in your cart."
            if exc.reason == "no_eligible_items"
            else "Your cart does not reach the minimum for this code.",
            meta={"reason": exc.reason, "min_subtotal_minor": exc.min_subtotal_minor},
        ) from exc
    return await service.cart_view(db, cart, code)


@router.delete("/carts/{cart_id}/promotion", response_model=CartResponse)
@limit("default")
async def remove_promotion(
    request: Request,
    cart_id: UUID,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    """Take the discount code off the cart (a no-op when there is none)."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        code = await service.resolve_currency(db, customer_id, currency)
        cart = await service.remove_promotion(db, customer_id, cart_id)
    except UnsupportedCurrencyError as exc:
        raise _unsupported(exc) from exc
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    except CartConvertedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cart_converted", str(exc)) from exc
    return await service.cart_view(db, cart, code)


@router.put("/carts/{cart_id}/items/{item_id}/gift", response_model=CartResponse)
@limit("gift_write")
async def set_gift(
    request: Request,
    cart_id: UUID,
    item_id: UUID,
    body: GiftUpdate,
    currency: str | None = None,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    """Make this product a gift, or not, and say what its card should read. The whole gift of
    the line is replaced each time. It never changes the price."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        cart = await service.set_gift(db, customer_id, cart_id, item_id, body)
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    except CartItemNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_item_not_found", str(exc)) from exc
    except CartConvertedError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "cart_converted", str(exc)) from exc
    return await _cart_response(db, customer_id, cart, currency)


@router.post("/quote", response_model=QuoteResponse)
@limit("default")
async def quote(
    request: Request,
    body: QuoteRequest,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> QuoteResponse:
    """The price of this cart for this destination, before an order exists. Writes nothing."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        code = await service.resolve_currency(db, customer_id, body.currency)
        cart = await service.get_cart(db, customer_id, body.cart_id)
        result = await service.quote_for_customer(db, customer_id, cart, body, code)
    except UnsupportedCurrencyError as exc:
        raise _unsupported(exc) from exc
    except CartNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "cart_not_found", str(exc)) from exc
    except AddressNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "address_not_found", str(exc)) from exc
    except (ShippingUnavailableError, DestinationNotServedError) as exc:
        mapped = _shipping_errors(exc, "destination.country")
        assert mapped is not None
        raise mapped from exc
    return _quote_response(result, code)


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
    except EmailNotVerifiedError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT, "email_not_verified", str(exc), field="email"
        ) from exc
    except VariantUnavailableError as exc:
        raise _unavailable(exc) from exc
    except UnsupportedCurrencyError as exc:
        raise _unsupported(exc) from exc
    except PriceChangedError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "price_changed",
            "The price changed since it was shown. Review the new total.",
            meta={
                "total_minor": exc.total_minor,
                "currency": exc.currency,
                "quote": _quote_response(exc.quote, exc.currency).model_dump(mode="json")
                if exc.quote is not None
                else None,
            },
        ) from exc
    except (ShippingUnavailableError, DestinationNotServedError) as exc:
        mapped = _shipping_errors(exc, "shipping_address.country")
        assert mapped is not None
        raise mapped from exc
    return customer_view(order)


async def _summaries(db: AsyncSession, orders: list) -> dict[UUID, FulfillmentSummary]:
    found = await fulfillment_repo.list_for_orders(db, [o.id for o in orders])
    return {
        oid: FulfillmentSummary(
            status=f.status.value,
            carrier=f.carrier,
            tracking_number=f.tracking_number,
            tracking_url=f.tracking_url,
        )
        for oid, f in found.items()
    }


@router.get("", response_model=PaginatedResponse[OrderResponse])
@limit("default")
async def list_orders(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    params: PaginationParams = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[OrderResponse]:
    _ = request
    items, total = await service.list_orders(db, UUID(payload.sub), params.page, params.page_size)
    summaries = await _summaries(db, items)
    return PaginatedResponse.build(
        [customer_view(o, summaries.get(o.id)) for o in items], total, params
    )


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
        order = await service.get_order(db, UUID(payload.sub), order_id)
    except OrderNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "order_not_found", str(exc)) from exc
    return customer_view(order, (await _summaries(db, [order])).get(order.id))


@router.post("/{order_id}/cancel", response_model=OrderResponse)
@limit("default")
async def cancel_order(
    request: Request,
    order_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    """Cancel until the order goes to print. A paid order is refunded in full automatically."""
    _ = request
    customer_id = UUID(payload.sub)
    try:
        return customer_view(
            await service.cancel(db, customer_id, order_id, actor=f"customer:{customer_id}")
        )
    except OrderNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "order_not_found", str(exc)) from exc
    except OrderInProductionError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "order_in_production",
            "This order has already gone to print and can no longer be cancelled.",
            meta={"status": exc.status},
        ) from exc
    except IllegalOrderTransitionError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc
