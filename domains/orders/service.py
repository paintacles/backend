"""Order logic: carts, quote, deterministic checkout, explicit status machine.

A paid order carries a production hold (`fulfillment_release_at`); cancelling inside it
refunds automatically (payments.auto_refund_for_cancellation).

Cross-domain reads flow one way (orders → catalog/customers/inventory),
never the reverse. Checkout reprices from the catalog snapshot — client
totals are not an input anywhere. Idempotency is checked before any write.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import (
    SUPPORTED_CURRENCIES,
    gift_audit_days,
    gift_email_keep_days,
    gift_reminder_hours,
    order_hold_minutes,
    require_verified_email,
    shipping_markup_percent,
)
from core.crypto import encrypt_field
from domains.catalog import repository as catalog_repo
from domains.catalog import rules
from domains.customers import repository as customers_repo
from domains.customers import service as customers_service
from domains.customers.errors import AddressNotFoundError, EmailNotVerifiedError
from domains.customers.models import Customer
from domains.fulfillment import repository as fulfillment_repo
from domains.fulfillment import shipping as shipping_service
from domains.fulfillment.adapters import registry as adapter_registry
from domains.fulfillment.errors import ShippingUnavailableError
from domains.fulfillment.shipping import ShippingCost
from domains.inventory import repository as inventory_repo
from domains.ops import service as ops_service
from domains.orders import repository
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
from domains.orders.models import (
    Cart,
    CartItem,
    CartStatus,
    GiftRecipientRecord,
    Order,
    OrderEventKind,
    OrderItem,
    OrderStatus,
)
from domains.orders.pricing import PriceBreakdown, PricedLine, choose_provider, price
from domains.orders.schemas import (
    CartChange,
    CartItemAdd,
    CartItemResponse,
    CartLine,
    CartPreviewLine,
    CartPreviewResponse,
    CartResponse,
    CheckoutRequest,
    Gift,
    GiftUpdate,
)
from domains.promotions import repository as promotions_repo
from domains.promotions import rewards
from domains.promotions import service as promotions_service
from domains.promotions.errors import CodeInvalidError
from domains.promotions.rules import LIMITED_NOTICE
from domains.promotions.schemas import AppliedPromotion
from shared.fx import FxRate, to_usd_minor
from shared.providers import FulfillmentLine, Recipient

# Internal transitions live here; routers expose only cancel. Payments and
# fulfillment call mark_* directly (same process, explicit actor strings).
_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.PENDING_PAYMENT: {OrderStatus.PAID, OrderStatus.CANCELLED},
    OrderStatus.PAID: {OrderStatus.ROUTED, OrderStatus.CANCELLED, OrderStatus.REFUNDED},
    OrderStatus.ROUTED: {OrderStatus.FULFILLED, OrderStatus.REFUNDED},
    OrderStatus.FULFILLED: {OrderStatus.REFUNDED},
    OrderStatus.CANCELLED: set(),
    OrderStatus.REFUNDED: set(),
}

_ORDER_NUMBER_ATTEMPTS = 5

# One gift message per order, so a gift cart is one gift in one parcel to one address.
GIFT_CART_NOTICE = "Everything in this cart is sent together as one gift, to one address."


async def _generate_order_number(db: AsyncSession) -> str:
    for _ in range(_ORDER_NUMBER_ATTEMPTS):
        candidate = f"P-{uuid.uuid4().hex[:8].upper()}"
        if not await repository.order_number_taken(db, candidate):
            return candidate
    raise RuntimeError("order number collision — retry checkout")


def _touch(cart: Cart) -> None:
    """Record that the customer just did something with the cart. Item rows change without the
    cart row changing, so the abandoned-cart sweep relies on this and not on `onupdate`."""
    cart.updated_at = datetime.now(UTC)


async def create_cart(db: AsyncSession, customer_id: UUID) -> Cart:
    """The customer's active cart, created if they have none. Never a second one. A cart the
    sweep marked abandoned comes back with its items rather than leaving them stranded."""
    existing = await repository.get_active_cart(db, customer_id)
    if existing is not None:
        return existing
    revived = await repository.get_latest_abandoned_cart(db, customer_id)
    try:
        async with db.begin_nested():
            if revived is not None:
                revived.status = CartStatus.ACTIVE
                _touch(revived)
                cart = revived
            else:
                cart = Cart(customer_id=customer_id)
            await repository.save(db, cart)
    except IntegrityError:
        # Lost a race with another request: the unique index guarantees the winner exists.
        if revived is not None:
            await db.refresh(revived)
        winner = await repository.get_active_cart(db, customer_id)
        if winner is None:
            raise
        return winner
    await db.refresh(cart, attribute_names=["items"])
    return cart


async def get_cart(db: AsyncSession, customer_id: UUID, cart_id: UUID) -> Cart:
    cart = await repository.get_cart(db, customer_id, cart_id)
    if cart is None:
        raise CartNotFoundError(cart_id)
    return cart


async def get_active_cart(db: AsyncSession, customer_id: UUID) -> Cart:
    cart = await repository.get_active_cart(db, customer_id)
    if cart is None:
        raise CartNotFoundError(customer_id)
    return cart


async def resolve_currency(db: AsyncSession, customer_id: UUID, requested: str | None) -> str:
    """The currency to price in: what was asked for, else the customer's preference."""
    if requested:
        code = requested.upper()
    else:
        customer = await customers_repo.get_customer(db, customer_id)
        code = customer.preferred_currency if customer is not None else "USD"
    if code not in SUPPORTED_CURRENCIES:
        raise UnsupportedCurrencyError(code)
    return code


async def _rate_for(db: AsyncSession, currency: str) -> FxRate | None:
    return None if currency == "USD" else await catalog_repo.get_rate(db, currency)


async def add_item(
    db: AsyncSession, customer_id: UUID, cart_id: UUID, data: CartItemAdd, currency: str = "USD"
) -> Cart:
    cart = await repository.get_cart(db, customer_id, cart_id)
    if cart is None:
        raise CartNotFoundError(cart_id)
    if cart.status != CartStatus.ACTIVE:
        raise CartConvertedError(cart_id)
    # Same rule checkout enforces: an unknown, unpublished, retired or unavailable
    # variant never enters a cart, so the customer hears about it up front.
    found = (await catalog_repo.get_variants_with_status(db, [data.variant_id])).get(
        data.variant_id
    )
    rate = await _rate_for(db, currency)
    reason = (
        "retired"
        if found is None
        else rules.unavailable_reason(found[0], found[1], rate, currency=currency)
    )
    if found is None or reason is not None:
        raise VariantUnavailableError(data.variant_id, reason or "retired")
    unit = rules.price_for(found[0], rate)
    existing = await repository.get_cart_item(db, cart.id, data.variant_id)
    if existing is None:
        db.add(
            CartItem(
                cart_id=cart.id,
                variant_id=data.variant_id,
                quantity=data.quantity,
                seen_unit_minor=unit,
                seen_currency=currency,
                seen_available=True,
            )
        )
    else:
        existing.quantity = min(existing.quantity + data.quantity, 99)
        if existing.seen_unit_minor is None:  # a line from before baselines: give it one
            existing.seen_unit_minor, existing.seen_currency = unit, currency
    _touch(cart)
    await repository.save(db, cart)
    await db.refresh(cart, attribute_names=["items"])
    return cart


async def _unavailable_reasons(
    db: AsyncSession, variant_ids: list[UUID], currency: str
) -> tuple[dict[UUID, tuple[object, str | None]], FxRate | None]:
    """For each variant, (variant, reason it cannot be bought or None): the one rule that cart,
    preview and checkout all apply."""
    rate = await _rate_for(db, currency)
    now = datetime.now(UTC)
    found = await catalog_repo.get_variants_with_status(db, variant_ids)
    out: dict[UUID, tuple[object, str | None]] = {}
    for vid in variant_ids:
        if vid not in found:
            out[vid] = (None, "retired")
            continue
        variant, status = found[vid]
        out[vid] = (
            variant,
            rules.unavailable_reason(variant, status, rate, currency=currency, now=now),
        )
    return out, rate


def _combine(lines: list[CartLine]) -> dict[UUID, int]:
    wanted: dict[UUID, int] = {}
    for line in lines:
        wanted[line.variant_id] = min(wanted.get(line.variant_id, 0) + line.quantity, 99)
    return wanted


async def merge_items(
    db: AsyncSession, customer_id: UUID, lines: list[CartLine], currency: str
) -> tuple[Cart, list[tuple[UUID, str]]]:
    """Fold a cart built before sign-in into the account's active cart. Safe to repeat: a
    variant already in the cart keeps the larger of the two quantities, so a retried merge
    changes nothing. Lines that cannot be bought are skipped and reported, not added."""
    cart = await create_cart(db, customer_id)
    wanted = _combine(lines)
    judged, rate = await _unavailable_reasons(db, list(wanted), currency)
    skipped: list[tuple[UUID, str]] = []
    have = {item.variant_id: item for item in cart.items}
    for vid, quantity in wanted.items():
        reason = judged[vid][1]
        if reason is not None:
            skipped.append((vid, reason))
        elif vid in have:
            have[vid].quantity = max(have[vid].quantity, quantity)
        else:
            db.add(
                CartItem(
                    cart_id=cart.id,
                    variant_id=vid,
                    quantity=quantity,
                    seen_unit_minor=rules.price_for(judged[vid][0], rate),
                    seen_currency=currency,
                    seen_available=True,
                )
            )
    _touch(cart)
    await repository.save(db, cart)
    await db.refresh(cart, attribute_names=["items"])
    return cart, skipped


async def preview_lines(
    db: AsyncSession, lines: list[CartLine], currency: str
) -> CartPreviewResponse:
    """Price and judge a cart held in the browser (no account needed). Same rule and the same
    prices as the real cart; shipping is not included (it needs an address)."""
    code = currency.upper()
    if code not in SUPPORTED_CURRENCIES:
        raise UnsupportedCurrencyError(code)
    wanted = _combine(lines)
    judged, rate = await _unavailable_reasons(db, list(wanted), code)
    items: list[CartPreviewLine] = []
    subtotal = 0
    for vid, quantity in wanted.items():
        variant, reason = judged[vid]
        unit = (
            rules.price_for(variant, rate) if variant and reason != "currency_unavailable" else None
        )
        line = unit * quantity if unit is not None else None
        if reason is None and line is not None:
            subtotal += line
        items.append(
            CartPreviewLine(
                variant_id=vid,
                quantity=quantity,
                sku=getattr(variant, "sku", None),
                title=getattr(variant, "title", None),
                unit_minor=unit,
                line_total_minor=line,
                available=reason is None,
                unavailable_reason=reason,
            )
        )
    return CartPreviewResponse(
        currency=code,
        items=items,
        has_unavailable=any(not i.available for i in items),
        subtotal_minor=subtotal,
    )


async def set_item_quantity(
    db: AsyncSession,
    customer_id: UUID,
    cart_id: UUID,
    item_id: UUID,
    quantity: int,
    currency: str = "USD",
) -> Cart:
    cart = await repository.get_cart(db, customer_id, cart_id)
    if cart is None:
        raise CartNotFoundError(cart_id)
    if cart.status != CartStatus.ACTIVE:
        raise CartConvertedError(cart_id)
    item = await repository.get_cart_item_by_id(db, cart.id, item_id)
    if item is None:
        raise CartItemNotFoundError(item_id)
    if quantity > item.quantity:  # buying more of something no longer sellable is refused
        found = (await catalog_repo.get_variants_with_status(db, [item.variant_id])).get(
            item.variant_id
        )
        reason = (
            "retired"
            if found is None
            else rules.unavailable_reason(
                found[0], found[1], await _rate_for(db, currency), currency=currency
            )
        )
        if reason is not None:
            raise VariantUnavailableError(item.variant_id, reason)
    item.quantity = quantity
    _touch(cart)
    await repository.save(db, cart)
    await db.refresh(cart, attribute_names=["items"])
    return cart


async def remove_item(db: AsyncSession, customer_id: UUID, cart_id: UUID, item_id: UUID) -> Cart:
    cart = await repository.get_cart(db, customer_id, cart_id)
    if cart is None:
        raise CartNotFoundError(cart_id)
    if cart.status != CartStatus.ACTIVE:
        raise CartConvertedError(cart_id)
    item = await repository.get_cart_item_by_id(db, cart.id, item_id)
    if item is None:
        raise CartItemNotFoundError(item_id)
    await db.delete(item)
    _touch(cart)
    await db.flush()
    await db.refresh(cart, attribute_names=["items"])
    return cart


async def _promotion_for_cart(
    db: AsyncSession,
    cart: Cart,
    inputs: list[promotions_service.LineInput],
    rate: FxRate | None,
) -> tuple[promotions_service.Evaluation | None, AppliedPromotion | None]:
    """The cart's promotion judged now: (the evaluation to price with, how to show it). A
    promotion that no longer works is not an error here, it just stops discounting and says why,
    so reading a cart never fails because an offer ended."""
    if cart.promotion_id is None or cart.status != CartStatus.ACTIVE:
        return None, None
    promotion = await promotions_repo.get(db, cart.promotion_id)
    if promotion is None:
        return None, None
    try:
        evaluation = await promotions_service.evaluate(
            db, promotion, cart.customer_id, inputs, rate
        )
    except CodeInvalidError:
        return None, AppliedPromotion(
            code=promotion.code, title=promotion.title, applied=False, issue="code_invalid"
        )
    result = evaluation.discount
    if result.reason is not None:
        return None, AppliedPromotion(
            code=promotion.code,
            title=promotion.title,
            applied=False,
            issue=result.reason,
            min_subtotal_minor=result.min_subtotal_minor,
        )
    return evaluation, AppliedPromotion(
        code=promotion.code,
        title=promotion.title,
        discount_minor=result.total_minor,
        discount_limited=result.limited,
        notice=LIMITED_NOTICE if result.limited else None,
    )


def _change_for(
    item: CartItem, *, available: bool, unit: int | None, currency: str
) -> CartChange | None:
    """What differs between what the customer last saw on this line and what is true now.
    Availability is reported first: a line that cannot be bought has no price worth comparing.
    Prices are compared only in the currency they were seen in."""
    base = {"item_id": item.id, "variant_id": item.variant_id}
    if item.seen_available and not available:
        return CartChange(kind="unavailable", was_minor=item.seen_unit_minor, **base)
    if not item.seen_available and available:
        return CartChange(kind="back_available", now_minor=unit, **base)
    if (
        available
        and unit is not None
        and item.seen_unit_minor is not None
        and item.seen_currency == currency
        and unit != item.seen_unit_minor
    ):
        kind = "price_up" if unit > item.seen_unit_minor else "price_down"
        return CartChange(kind=kind, was_minor=item.seen_unit_minor, now_minor=unit, **base)
    return None


async def cart_view(db: AsyncSession, cart: Cart, currency: str) -> CartResponse:
    """The cart as the customer should see it: each line priced and judged by the same
    rules checkout applies, in the chosen currency, so nothing surprising waits at checkout.
    `changes` lists what moved since the customer last saw it (see `acknowledge_cart`)."""
    rate = await _rate_for(db, currency)
    now = datetime.now(UTC)
    variants = await catalog_repo.get_variants_with_status(db, [i.variant_id for i in cart.items])
    items: list[CartItemResponse] = []
    changes: list[CartChange] = []
    inputs: list[promotions_service.LineInput] = []
    subtotal = 0
    for item in cart.items:
        found = variants.get(item.variant_id)
        base = CartItemResponse.model_validate(item)
        if found is None:
            items.append(
                base.model_copy(update={"available": False, "unavailable_reason": "retired"})
            )
            change = _change_for(item, available=False, unit=None, currency=currency)
            if change is not None:
                changes.append(change)
            continue
        variant, status = found
        reason = rules.unavailable_reason(variant, status, rate, currency=currency, now=now)
        unit = rules.price_for(variant, rate) if reason != "currency_unavailable" else None
        line = unit * item.quantity if unit is not None else None
        if reason is None and line is not None:
            subtotal += line
            inputs.append(
                promotions_service.LineInput(
                    key=str(item.variant_id),
                    product_id=variant.product_id,
                    quantity=item.quantity,
                    unit_minor=unit,
                    cost_usd_minor=rules.cost_minor(variant),
                )
            )
        change = _change_for(item, available=reason is None, unit=unit, currency=currency)
        if change is not None:
            changes.append(change)
        items.append(
            base.model_copy(
                update={
                    "sku": variant.sku,
                    "title": variant.title,
                    "unit_minor": unit,
                    "line_total_minor": line,
                    "available": reason is None,
                    "unavailable_reason": reason,
                }
            )
        )
    evaluation, applied = await _promotion_for_cart(db, cart, inputs, rate)
    return CartResponse(
        id=cart.id,
        customer_id=cart.customer_id,
        status=cart.status.value,
        currency=currency,
        items=items,
        has_unavailable=any(not i.available for i in items),
        subtotal_minor=subtotal,
        promotion=applied,
        discount_minor=evaluation.discount.total_minor if evaluation else 0,
        changes=changes,
        gift=Gift(**cart.gift),
        gift_notice=GIFT_CART_NOTICE if cart.is_gift else None,
        created_at=cart.created_at,
        updated_at=cart.updated_at,
    )


async def set_gift(db: AsyncSession, customer_id: UUID, cart_id: UUID, data: GiftUpdate) -> Cart:
    """Replace the cart's gift details. Turning gifting off clears all of them."""
    cart = await get_cart(db, customer_id, cart_id)
    if cart.status != CartStatus.ACTIVE:
        raise CartConvertedError(cart.id)
    cart.is_gift = data.is_gift
    cart.gift_message = data.message
    cart.gift_recipient_name = data.recipient_name
    cart.gift_recipient_email = data.recipient_email
    _touch(cart)
    await repository.save(db, cart)
    return cart


async def forget_recipient_email(db: AsyncSession, order: Order, reason: str) -> None:
    """The recipient's email is kept on the order only until it has been used. Called once the
    recipient has been written to, and when the order can no longer reach that point. The
    address moves to the order's audit record (`reason` says why it left), which the daily
    purge deletes after GIFT_AUDIT_DAYS."""
    if order.gift_recipient_email is not None:
        db.add(
            GiftRecipientRecord(
                order_id=order.id,
                recipient_email=order.gift_recipient_email,
                reason=reason,
                expires_at=datetime.now(UTC) + timedelta(days=gift_audit_days()),
            )
        )
        order.gift_recipient_email = None
        await repository.save(db, order)


async def apply_promotion(
    db: AsyncSession, customer_id: UUID, cart_id: UUID, code: str, currency: str
) -> Cart:
    """Put a code on the cart. A code this customer cannot use is `CodeInvalidError` whatever
    the reason; a code that is theirs but takes nothing off this cart is refused with why."""
    cart = await repository.get_cart(db, customer_id, cart_id)
    if cart is None:
        raise CartNotFoundError(cart_id)
    if cart.status != CartStatus.ACTIVE:
        raise CartConvertedError(cart_id)
    promotion = await promotions_service.find_by_code(db, code)
    if promotion.audience == "egg":
        # Entering an egg's code can be how it is found (if the customer may have it and a
        # place is left). Whether or not it was, the answer below is the same.
        await rewards.discover(db, promotion.id, customer_id)
    judged, rate = await _unavailable_reasons(db, [i.variant_id for i in cart.items], currency)
    inputs = [
        promotions_service.LineInput(
            key=str(item.variant_id),
            product_id=judged[item.variant_id][0].product_id,
            quantity=item.quantity,
            unit_minor=rules.price_for(judged[item.variant_id][0], rate),
            cost_usd_minor=rules.cost_minor(judged[item.variant_id][0]),
        )
        for item in cart.items
        if judged[item.variant_id][1] is None
    ]
    evaluation = await promotions_service.evaluate(db, promotion, customer_id, inputs, rate)
    promotions_service.require_applicable(evaluation)
    await promotions_service.claim(db, promotion, customer_id)
    cart.promotion_id = promotion.id
    _touch(cart)
    await repository.save(db, cart)
    await db.refresh(cart, attribute_names=["items"])
    return cart


async def remove_promotion(db: AsyncSession, customer_id: UUID, cart_id: UUID) -> Cart:
    cart = await repository.get_cart(db, customer_id, cart_id)
    if cart is None:
        raise CartNotFoundError(cart_id)
    if cart.status != CartStatus.ACTIVE:
        raise CartConvertedError(cart_id)
    cart.promotion_id = None
    _touch(cart)
    await repository.save(db, cart)
    await db.refresh(cart, attribute_names=["items"])
    return cart


async def acknowledge_cart(
    db: AsyncSession, customer_id: UUID, cart_id: UUID, currency: str
) -> Cart:
    """The customer has seen the cart as it stands: remember each line's current price and
    availability as the new baseline, which clears `changes`. This never changes what checkout
    charges (always the live price); it only stops the same change being reported again."""
    cart = await repository.get_cart(db, customer_id, cart_id)
    if cart is None:
        raise CartNotFoundError(cart_id)
    if cart.status != CartStatus.ACTIVE:
        raise CartConvertedError(cart_id)
    rate = await _rate_for(db, currency)
    now = datetime.now(UTC)
    variants = await catalog_repo.get_variants_with_status(db, [i.variant_id for i in cart.items])
    for item in cart.items:
        found = variants.get(item.variant_id)
        if found is None:
            item.seen_available = False
            continue
        variant, status = found
        reason = rules.unavailable_reason(variant, status, rate, currency=currency, now=now)
        item.seen_available = reason is None
        if reason != "currency_unavailable":
            item.seen_unit_minor = rules.price_for(variant, rate)
            item.seen_currency = currency
    _touch(cart)
    await repository.save(db, cart)
    await db.refresh(cart, attribute_names=["items"])
    return cart


# -- destination, quote, checkout -----------------------------------------------------------


@dataclass(frozen=True)
class Destination:
    """Where an order ships. A quote may know only the country; names and street are then
    neutral placeholders (they never reach an order)."""

    country: str
    postal_code: str = ""
    province: str | None = None
    first_name: str = "Customer"
    last_name: str = "-"
    line1: str = "Address"
    line2: str | None = None
    city: str = "City"
    phone: str | None = None

    def recipient(self) -> Recipient:
        return Recipient(
            name=f"{self.first_name} {self.last_name}".strip(),
            address1=self.line1,
            address2=self.line2,
            city=self.city,
            province=self.province,
            postal_code=self.postal_code,
            country=self.country,
            phone=self.phone,
        )

    def snapshot(self) -> dict:
        """The order's frozen address. The phone is stored encrypted."""
        return {
            "first_name": self.first_name,
            "last_name": self.last_name,
            "line1": self.line1,
            "line2": self.line2,
            "city": self.city,
            "province": self.province,
            "postal_code": self.postal_code,
            "country": self.country,
            "phone_enc": encrypt_field(self.phone, "order.shipping_phone") if self.phone else None,
        }


@dataclass
class Quote:
    currency: str
    rate: FxRate | None
    breakdown: PriceBreakdown
    shipping: ShippingCost | None
    # (variant_id, sku, title, quantity, unit_minor in the order currency, USD provider cost)
    lines: list[tuple[UUID, str, str, int, int, int | None]] = field(default_factory=list)
    unavailable: list[tuple[UUID, str]] = field(default_factory=list)
    production_days: int | None = None
    # The promotion that priced this quote (None when there is none or it no longer works),
    # how to show it, and what it took off each line (by variant id).
    evaluation: promotions_service.Evaluation | None = None
    applied: AppliedPromotion | None = None
    discount_by_variant: dict[str, int] = field(default_factory=dict)


def customer_shipping_usd(provider_usd_minor: int) -> int:
    """The provider's shipping price plus the configured percentage, rounded up."""
    percent = shipping_markup_percent()
    marked = Decimal(provider_usd_minor) * (Decimal(100) + percent) / Decimal(100)
    return int(marked.to_integral_value(rounding=ROUND_CEILING))


async def build_quote(
    db: AsyncSession,
    cart: Cart,
    dest: Destination,
    currency: str,
    *,
    strict: bool,
) -> Quote:
    """Price a cart for a destination: the single function behind both the preview and the
    order, so they cannot disagree. `strict` (checkout) refuses on the first unavailable
    line; otherwise unavailable lines are reported and left out of the totals."""
    now = datetime.now(UTC)
    rate = await _rate_for(db, currency)
    variants = await catalog_repo.get_variants_with_status(db, [i.variant_id for i in cart.items])
    quote_lines: list[tuple[UUID, str, str, int, int, int | None]] = []
    priced: list[PricedLine] = []
    inputs: list[promotions_service.LineInput] = []
    unavailable: list[tuple[UUID, str]] = []
    for item in cart.items:
        found = variants.get(item.variant_id)
        # The cart may predate a retirement or an availability flip: re-judge now.
        reason = (
            "retired"
            if found is None
            else rules.unavailable_reason(found[0], found[1], rate, currency=currency, now=now)
        )
        if reason is not None or found is None:
            if strict:
                raise VariantUnavailableError(item.variant_id, reason or "retired")
            unavailable.append((item.variant_id, reason or "retired"))
            continue
        variant = found[0]
        priced.append(
            PricedLine(sku=variant.sku, quantity=item.quantity, unit_minor=variant.price_minor)
        )
        quote_lines.append(
            (
                variant.id,
                variant.sku,
                variant.title,
                item.quantity,
                rules.price_for(variant, rate),
                rules.cost_minor(variant),
            )
        )
        inputs.append(
            promotions_service.LineInput(
                key=str(variant.id),
                product_id=variant.product_id,
                quantity=item.quantity,
                unit_minor=rules.price_for(variant, rate),
                cost_usd_minor=rules.cost_minor(variant),
            )
        )

    availability: dict[str, dict[str, int]] = {}
    for _, sku, _, _, _, _ in quote_lines:
        for provider, qty, _ in await inventory_repo.levels_for_sku(db, sku):
            availability.setdefault(provider.value, {})[sku] = qty

    shipping: ShippingCost | None = None
    shipping_usd = 0
    provider, _ = choose_provider([line.sku for line in priced], availability)
    if priced:
        shipping = await _shipping_for(db, provider, quote_lines, dest, now)
        shipping_usd = customer_shipping_usd(shipping.usd_minor)

    evaluation, applied = await _promotion_for_cart(db, cart, inputs, rate)
    discount_by_variant = dict(evaluation.discount.by_key) if evaluation else {}
    breakdown = price(
        priced,
        dest.country,
        availability,
        shipping_usd,
        rate,
        discount_minor=evaluation.discount.total_minor if evaluation else 0,
        discount_reason=f"promotion {evaluation.promotion.code}" if evaluation else None,
        shipping_rule=f"Standard shipping to {dest.country}",
    )
    if evaluation is not None:
        sku_of = {str(vid): sku for vid, sku, *_ in quote_lines}
        breakdown = breakdown.model_copy(
            update={
                "discount_limited": evaluation.discount.limited,
                "promotion": {
                    "id": str(evaluation.promotion.id),
                    "code": evaluation.promotion.code,
                    "title": evaluation.promotion.title,
                    "discount_by_sku": {
                        sku_of[key]: amount for key, amount in discount_by_variant.items()
                    },
                },
            }
        )
    if shipping is not None:
        breakdown = breakdown.model_copy(
            update={
                "shipping_quote": {
                    "source": shipping.source,
                    "rule": shipping.rule,
                    "provider_usd_minor": shipping.usd_minor,
                    "markup_percent": str(shipping_markup_percent()),
                    "charged_usd_minor": shipping_usd,
                    "quoted_at": shipping.quoted_at.isoformat(),
                }
            }
        )
    return Quote(
        currency=currency,
        rate=rate,
        breakdown=breakdown,
        shipping=shipping,
        lines=quote_lines,
        unavailable=unavailable,
        production_days=shipping.production_days if shipping else None,
        evaluation=evaluation,
        applied=applied,
        discount_by_variant=discount_by_variant,
    )


async def _shipping_for(
    db: AsyncSession,
    provider: str,
    lines: list[tuple[UUID, str, str, int, int, int | None]],
    dest: Destination,
    now: datetime,
) -> ShippingCost:
    maps = {
        m.variant_id: m
        for m in await fulfillment_repo.list_maps(db, [line[0] for line in lines])
        if m.provider == provider
    }
    provider_lines = [
        FulfillmentLine(
            sku=sku,
            quantity=quantity,
            provider_variant_id=maps[vid].provider_variant_id if vid in maps else "",
            provider_refs=dict(maps[vid].provider_refs or {}) if vid in maps else {},
        )
        for vid, sku, _title, quantity, _unit, _cost in lines
    ]
    try:
        adapter = adapter_registry.get(provider)
    except (RuntimeError, ValueError) as exc:
        raise ShippingUnavailableError(f"{provider} is not configured") from exc
    return await shipping_service.resolve_shipping_usd(
        db, adapter, provider_lines, dest.recipient(), now
    )


async def _destination(db: AsyncSession, customer: Customer, data: CheckoutRequest) -> Destination:
    """The saved address, or the inline one (saved too when asked). The phone is the
    address's own, else the account's."""
    if data.address_id is not None:
        address = await customers_repo.get_address(db, customer.id, data.address_id)
        if address is None:
            raise AddressNotFoundError(data.address_id)
        phone = address.phone or customer.phone
        values = {
            k: getattr(address, k)
            for k in (
                "first_name",
                "last_name",
                "line1",
                "line2",
                "city",
                "province",
                "postal_code",
                "country",
            )
        }
    else:
        inline = data.shipping_address
        assert inline is not None
        phone = inline.phone or customer.phone
        values = inline.model_dump(
            include={
                "first_name",
                "last_name",
                "line1",
                "line2",
                "city",
                "province",
                "postal_code",
                "country",
            }
        )
        if data.save_address:
            await customers_service.create_address(db, customer.id, inline)
    return Destination(phone=phone, **values)


async def checkout(
    db: AsyncSession,
    customer_id: UUID,
    data: CheckoutRequest,
    idempotency_key: str,
    actor: str,
) -> tuple[Order, bool]:
    """Returns (order, created). Idempotent: same key returns the same order."""
    customer = await customers_repo.get_customer(db, customer_id)
    if customer is None:
        raise CartNotFoundError(data.cart_id)
    currency = (data.currency or customer.preferred_currency).upper()
    if currency not in SUPPORTED_CURRENCIES:
        raise UnsupportedCurrencyError(currency)  # before any write
    existing = await repository.get_order_by_key(db, customer_id, idempotency_key)
    if existing is not None:
        return existing, False
    if require_verified_email() and customer.email_verified_at is None:
        raise EmailNotVerifiedError()

    cart = await repository.get_cart(db, customer_id, data.cart_id)
    if cart is None:
        raise CartNotFoundError(data.cart_id)
    if cart.status != CartStatus.ACTIVE:
        raise CartConvertedError(cart.id)
    if not cart.items:
        raise CartEmptyError(cart.id)

    dest = await _destination(db, customer, data)
    if cart.promotion_id is not None:
        # One checkout of this promotion at a time: its caps are judged and the redemption
        # recorded under the same lock, so concurrent checkouts cannot overshoot them.
        await promotions_service.lock(db, cart.promotion_id)
    quote = await build_quote(db, cart, dest, currency, strict=True)
    breakdown = quote.breakdown
    if data.expected_total_minor != breakdown.total_minor:
        raise PriceChangedError(breakdown.total_minor, currency, quote)

    order = Order(
        order_number=await _generate_order_number(db),
        customer_id=customer_id,
        status=OrderStatus.PENDING_PAYMENT,
        idempotency_key=idempotency_key,
        total_minor=breakdown.total_minor,
        total_usd_minor=to_usd_minor(breakdown.total_minor, quote.rate),
        currency=currency,
        provider=breakdown.provider,
        shipping_address=dest.snapshot(),
        price_breakdown=breakdown.model_dump(),
        is_gift=cart.is_gift,
        gift_message=cart.gift_message,
        gift_recipient_name=cart.gift_recipient_name,
        gift_recipient_email=cart.gift_recipient_email,
        items=[
            OrderItem(
                variant_id=vid,
                sku=sku,
                title=title,
                quantity=qty,
                unit_minor=unit,
                cost_minor=cost,
                cost_currency="USD" if cost is not None else None,
                discount_minor=quote.discount_by_variant.get(str(vid), 0),
            )
            for vid, sku, title, qty, unit, cost in quote.lines
        ],
    )
    cart.status = CartStatus.CONVERTED
    cart.gift_recipient_email = None  # the order holds the only copy now
    await repository.save(db, order, cart)
    await repository.record_event(db, order, OrderEventKind.CREATED, actor)
    if order.gift_recipient_email:
        # Started here, not at payment: an order that is never paid is never cancelled by a
        # sweep, and would otherwise keep a stranger's address for good.
        await ops_service.enqueue_once(
            db,
            "gift.forget_recipient_email",
            {"order_id": str(order.id)},
            dedupe_key=f"order:{order.id}:gift-email-expiry",
            run_at=datetime.now(UTC) + timedelta(days=gift_email_keep_days()),
        )
    if quote.evaluation is not None:
        await promotions_service.hold(db, quote.evaluation, customer_id, order.id, currency)
        await repository.record_event(
            db,
            order,
            OrderEventKind.ADJUSTMENT,
            actor,
            meta={
                "promotion_applied": {
                    "code": quote.evaluation.promotion.code,
                    "discount_minor": quote.evaluation.discount.total_minor,
                }
            },
        )
    from domains.fulfillment import repository as fulfillment_repo

    await db.refresh(order, attribute_names=["items"])
    await fulfillment_repo.freeze_print_files(
        db,
        [(item.id, item.variant_id) for item in order.items if item.variant_id is not None],
        order.provider,
    )
    await db.refresh(order, attribute_names=["items", "events"])
    return order, True


async def quote_for_customer(
    db: AsyncSession, customer_id: UUID, cart: Cart, body, currency: str
) -> Quote:
    """The preview: same pricing path as checkout, but unavailable lines are reported
    instead of refused, and nothing is written."""
    if body.address_id is not None:
        address = await customers_repo.get_address(db, customer_id, body.address_id)
        if address is None:
            raise AddressNotFoundError(body.address_id)
        dest = Destination(
            country=address.country,
            postal_code=address.postal_code,
            province=address.province,
            first_name=address.first_name,
            last_name=address.last_name,
            line1=address.line1,
            line2=address.line2,
            city=address.city,
        )
    else:
        d = body.destination
        dest = Destination(country=d.country, postal_code=d.postal_code, province=d.province)
    return await build_quote(db, cart, dest, currency, strict=False)


async def _transition(
    db: AsyncSession, order_id: UUID, to: OrderStatus, actor: str, amount: int | None = None
) -> Order:
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError(order_id)
    if to not in _TRANSITIONS[order.status]:
        raise IllegalOrderTransitionError(order.status.value, to.value)
    order.status = to
    if to in (OrderStatus.CANCELLED, OrderStatus.REFUNDED):
        await forget_recipient_email(db, order, to.value)  # nothing will be sent to them now
    await repository.save(db, order)
    await repository.record_event(db, order, OrderEventKind[to.name], actor, amount_minor=amount)
    # Explicit, not identity-map luck: response serialization needs these loaded.
    await db.refresh(order, attribute_names=["items", "events"])
    return order


async def customer_contact(db: AsyncSession, customer_id: UUID) -> tuple[str, str] | None:
    """(email, display name) to write to, or None for an account that no longer exists."""
    customer = await customers_repo.get_customer(db, customer_id)
    if customer is None:
        return None
    return customer.email, customer.first_name or "there"


async def mark_paid(db: AsyncSession, order_id: UUID, actor: str, amount: int) -> Order:
    """Paid: the order now waits out the production hold before it may go to print.

    The release time is set here, once (a replayed confirmation cannot reach this: the
    transition from PAID is illegal), and the release is scheduled in the same transaction
    so a rolled-back payment schedules nothing.
    """
    order = await _transition(db, order_id, OrderStatus.PAID, actor, amount)
    await promotions_service.consume_for_order(db, order.id)
    release_at = datetime.now(UTC) + timedelta(minutes=order_hold_minutes())
    order.fulfillment_release_at = release_at
    await repository.save(db, order)
    await repository.record_event(
        db,
        order,
        OrderEventKind.ADJUSTMENT,
        actor,
        meta={"production_hold_until": release_at.isoformat()},
    )
    if order.is_gift:
        from workers import dispatch

        # The owner hears at once; the message itself stays in the admin console.
        await dispatch.enqueue_staff_alert(
            db,
            kind="gift_paid",
            dedupe=f"gift:{order.id}:paid",
            order_number=order.order_number,
            release_at=release_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        )
        # No automatic release: the owner sends a gift order by hand after typing its message.
        # If it is still waiting a few hours after the refund hold, the owner is reminded.
        await ops_service.enqueue_once(
            db,
            "gift.remind_owner",
            {"order_id": str(order.id)},
            dedupe_key=f"order:{order.id}:gift-reminder",
            run_at=release_at + timedelta(hours=gift_reminder_hours()),
        )
    else:
        await ops_service.enqueue_once(
            db,
            "fulfillment.release_order",
            {"order_id": str(order.id)},
            dedupe_key=f"order:{order.id}:release",
        )
    contact = await customer_contact(db, order.customer_id)
    if contact is not None:
        from workers import dispatch

        await dispatch.enqueue_order_confirmation(
            db,
            order_id=order.id,
            order_number=order.order_number,
            total_minor=order.total_minor,
            currency=order.currency,
            release_at=release_at,
            hold_minutes=order_hold_minutes(),
            is_gift=order.is_gift,
            to_email=contact[0],
            to_name=contact[1],
        )
    await db.refresh(order, attribute_names=["items", "events"])
    return order


async def record_failure(db: AsyncSession, order_id: UUID, actor: str) -> Order:
    """Failed charge: order stays payable; the attempt is ledgered as an event."""
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError(order_id)
    await repository.record_event(db, order, OrderEventKind.PAYMENT_FAILED, actor)
    return order


async def mark_routed(db: AsyncSession, order_id: UUID, actor: str) -> Order:
    return await _transition(db, order_id, OrderStatus.ROUTED, actor)


async def mark_fulfilled(db: AsyncSession, order_id: UUID, actor: str) -> Order:
    return await _transition(db, order_id, OrderStatus.FULFILLED, actor)


async def cancel(db: AsyncSession, customer_id: UUID, order_id: UUID, actor: str) -> Order:
    """Cancel until the order goes to print. A paid order is refunded in full automatically.

    The order row is locked and its status re-read, so a cancel and the release to print
    cannot both win: whichever takes the lock first decides, and the other sees the result.
    """
    order = await repository.lock_order(db, customer_id, order_id)
    if order is None:
        raise OrderNotFoundError(order_id)
    if order.status in (OrderStatus.ROUTED, OrderStatus.FULFILLED):
        raise OrderInProductionError(order.id, order.status.value)
    was_paid = order.status == OrderStatus.PAID
    cancelled = await _transition(db, order.id, OrderStatus.CANCELLED, actor)
    if not was_paid:
        # Never paid, so the offer it held goes back (a paid order's offer stays used, even
        # when the payment is refunded: that is what stops buy, refund, reuse).
        await promotions_service.release_for_order(db, cancelled.id)
    if was_paid:
        # Nothing was produced (status was PAID under the lock): refund automatically.
        # Lazy import keeps the orders -> payments edge out of module load.
        from domains.payments import service as payments_service
        from domains.payments.errors import PaymentProviderUnavailableError

        try:
            await payments_service.auto_refund_for_cancellation(db, cancelled.id)
        except PaymentProviderUnavailableError:
            # The cancel and the refund intent are committed; the sweep finishes the refund.
            await record_adjustment(
                db, cancelled.id, "system:hold-cancel", {"refund_pending_provider": True}
            )
        # The payment locks re-read the order row, which unloads its collections; the
        # response serializes them, so load them again (new events included).
        await db.refresh(cancelled, attribute_names=["items", "events"])
    contact = await customer_contact(db, cancelled.customer_id)
    if contact is not None:
        from workers import dispatch

        await dispatch.enqueue_order_cancelled(
            db,
            order_id=cancelled.id,
            order_number=cancelled.order_number,
            to_email=contact[0],
            to_name=contact[1],
            refunded=was_paid,
        )
    return cancelled


async def mark_refunded(
    db: AsyncSession, order_id: UUID, actor: str, amount: int, reason: str
) -> Order:
    order = await _transition(db, order_id, OrderStatus.REFUNDED, actor, amount)
    await repository.record_event(
        db, order, OrderEventKind.ADJUSTMENT, actor, amount_minor=amount, meta={"reason": reason}
    )
    return order


async def record_adjustment(db: AsyncSession, order_id: UUID, actor: str, meta: dict) -> Order:
    """Ledger-only note: no status change, always allowed, never silent."""
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError(order_id)
    await repository.record_event(db, order, OrderEventKind.ADJUSTMENT, actor, meta=meta)
    return order


async def open_provider_claim(
    db: AsyncSession, order_id: UUID, kind_raw: str, actor: str, evidence: dict | None = None
):
    """Open a provider cost-recovery claim. Lives here (not webhooks) so the
    payments → orders edge stays acyclic: orders imports webhooks.models only.
    """
    from domains.webhooks.models import ClaimKind, ProviderClaim

    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError(order_id)
    try:
        kind = ClaimKind(kind_raw)
    except ValueError as exc:
        raise ValueError(f"unknown claim kind: {kind_raw}") from exc
    from domains.fulfillment import repository as fulfillment_repo

    fulfillment = await fulfillment_repo.get_for_order(db, order.id)
    claim = ProviderClaim(
        provider=order.provider,
        provider_order_id=fulfillment.provider_order_id if fulfillment else None,
        order_id=order.id,
        kind=kind,
        evidence=evidence or {},
    )
    db.add(claim)
    await db.flush()
    await db.refresh(claim)
    await repository.record_event(
        db, order, OrderEventKind.ADJUSTMENT, actor, meta={"claim_opened": str(claim.id)}
    )
    return claim


async def get_order(db: AsyncSession, customer_id: UUID, order_id: UUID) -> Order:
    order = await repository.get_order(db, customer_id, order_id)
    if order is None:
        raise OrderNotFoundError(order_id)
    return order


async def list_orders(
    db: AsyncSession, customer_id: UUID, page: int, page_size: int
) -> tuple[list[Order], int]:
    return await repository.list_orders(db, customer_id, page_size, (page - 1) * page_size)
