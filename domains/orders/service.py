"""Order logic: carts, deterministic checkout, explicit status machine.

Cross-domain reads flow one way (orders → catalog/customers/inventory),
never the reverse. Checkout reprices from the catalog snapshot — client
totals are not an input anywhere. Idempotency is checked before any write.
"""

import uuid
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import SUPPORTED_CURRENCIES
from domains.catalog import repository as catalog_repo
from domains.catalog import rules
from domains.catalog.models import ProductStatus
from domains.customers import repository as customers_repo
from domains.customers.errors import AddressNotFoundError
from domains.inventory import repository as inventory_repo
from domains.orders import repository
from domains.orders.errors import (
    CartConvertedError,
    CartEmptyError,
    CartNotFoundError,
    IllegalOrderTransitionError,
    OrderNotFoundError,
    UnsupportedCurrencyError,
    VariantUnavailableError,
)
from domains.orders.models import (
    Cart,
    CartItem,
    CartStatus,
    Order,
    OrderEventKind,
    OrderItem,
    OrderStatus,
)
from domains.orders.pricing import PricedLine, price
from domains.orders.schemas import CartItemAdd, CheckoutRequest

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


async def _generate_order_number(db: AsyncSession) -> str:
    for _ in range(_ORDER_NUMBER_ATTEMPTS):
        candidate = f"P-{uuid.uuid4().hex[:8].upper()}"
        if not await repository.order_number_taken(db, candidate):
            return candidate
    raise RuntimeError("order number collision — retry checkout")


async def create_cart(db: AsyncSession, customer_id: UUID) -> Cart:
    cart = Cart(customer_id=customer_id)
    await repository.save(db, cart)
    await db.refresh(cart, attribute_names=["items"])
    return cart


async def add_item(db: AsyncSession, customer_id: UUID, cart_id: UUID, data: CartItemAdd) -> Cart:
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
    if found is None or found[1] != ProductStatus.ACTIVE or not rules.is_sellable(found[0]):
        raise VariantUnavailableError(data.variant_id)
    existing = await repository.get_cart_item(db, cart.id, data.variant_id)
    if existing is None:
        db.add(CartItem(cart_id=cart.id, variant_id=data.variant_id, quantity=data.quantity))
    else:
        existing.quantity = min(existing.quantity + data.quantity, 99)
    await repository.save(db, cart)
    await db.refresh(cart, attribute_names=["items"])
    return cart


async def checkout(
    db: AsyncSession,
    customer_id: UUID,
    data: CheckoutRequest,
    idempotency_key: str,
    actor: str,
) -> tuple[Order, bool]:
    """Returns (order, created). Idempotent: same key returns the same order."""
    if data.currency not in SUPPORTED_CURRENCIES:
        raise UnsupportedCurrencyError(data.currency)  # before any write
    existing = await repository.get_order_by_key(db, customer_id, idempotency_key)
    if existing is not None:
        return existing, False

    cart = await repository.get_cart(db, customer_id, data.cart_id)
    if cart is None:
        raise CartNotFoundError(data.cart_id)
    if cart.status != CartStatus.ACTIVE:
        raise CartConvertedError(cart.id)
    if not cart.items:
        raise CartEmptyError(cart.id)

    address = await customers_repo.get_address(db, customer_id, data.address_id)
    if address is None:
        raise AddressNotFoundError(data.address_id)

    variants = await catalog_repo.get_variants_with_status(
        db, [item.variant_id for item in cart.items]
    )
    lines: list[PricedLine] = []
    frozen: list[tuple[UUID | None, str, str, int, int]] = []
    for item in cart.items:
        found = variants.get(item.variant_id)
        if found is None:
            raise VariantUnavailableError(item.variant_id)
        variant, status = found
        # The cart may predate a retirement or an availability flip: re-judge now.
        if status != ProductStatus.ACTIVE or not rules.is_sellable(variant):
            raise VariantUnavailableError(item.variant_id)
        lines.append(
            PricedLine(sku=variant.sku, quantity=item.quantity, unit_minor=variant.price_minor)
        )
        frozen.append((variant.id, variant.sku, variant.title, item.quantity, variant.price_minor))

    availability: dict[str, dict[str, int]] = {}
    for _, sku, _, _, _ in frozen:
        for provider, qty, _ in await inventory_repo.levels_for_sku(db, sku):
            availability.setdefault(provider.value, {})[sku] = qty

    breakdown = price(lines, address.country, availability)

    order = Order(
        order_number=await _generate_order_number(db),
        customer_id=customer_id,
        status=OrderStatus.PENDING_PAYMENT,
        idempotency_key=idempotency_key,
        total_minor=breakdown.total_minor,
        currency=data.currency,
        provider=breakdown.provider,
        shipping_address={
            "first_name": address.first_name,
            "last_name": address.last_name,
            "line1": address.line1,
            "line2": address.line2,
            "city": address.city,
            "province": address.province,
            "postal_code": address.postal_code,
            "country": address.country,
            "phone": address.phone,
        },
        price_breakdown=breakdown.model_dump(),
        items=[
            OrderItem(variant_id=vid, sku=sku, title=title, quantity=qty, unit_minor=unit)
            for vid, sku, title, qty, unit in frozen
        ],
    )
    cart.status = CartStatus.CONVERTED
    await repository.save(db, order, cart)
    await repository.record_event(db, order, OrderEventKind.CREATED, actor)
    from domains.catalog import artwork_service

    await db.refresh(order, attribute_names=["items"])
    await artwork_service.freeze_for_order(
        db,
        order.id,
        [(item.id, item.variant_id) for item in order.items if item.variant_id is not None],
        order.provider,
    )
    # Outbox (atomic with the order): worker mode relays to Redis, route
    # mode executes on pull. Never kiq() pre-commit — a rolled-back order
    # must not notify.
    customer = await customers_repo.get_customer(db, customer_id)
    if customer is not None:
        from workers import dispatch as _dispatch

        await _dispatch.enqueue_order_confirmation(
            db,
            order_id=order.id,
            order_number=order.order_number,
            total_minor=order.total_minor,
            to_email=customer.email,
            to_name=customer.first_name or "there",
        )
    await db.refresh(order, attribute_names=["items", "events"])
    return order, True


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
    await repository.save(db, order)
    await repository.record_event(db, order, OrderEventKind[to.name], actor, amount_minor=amount)
    # Explicit, not identity-map luck: response serialization needs these loaded.
    await db.refresh(order, attribute_names=["items", "events"])
    return order


async def mark_paid(db: AsyncSession, order_id: UUID, actor: str, amount: int) -> Order:
    return await _transition(db, order_id, OrderStatus.PAID, actor, amount)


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
    order = await repository.get_order(db, customer_id, order_id)
    if order is None:
        raise OrderNotFoundError(order_id)
    was_paid = order.status == OrderStatus.PAID
    cancelled = await _transition(db, order.id, OrderStatus.CANCELLED, actor)
    if was_paid:
        # Money was captured for an order that will not ship: open a refund REQUEST (an
        # admin still approves; nothing is refunded automatically). Lazy import keeps the
        # orders -> payments edge out of module load (payments imports orders).
        from domains.payments import service as payments_service

        await payments_service.request_refund_for_cancellation(
            db, cancelled.id, actor, "Order cancelled by the customer"
        )
        # The payment locks re-read the order row, which unloads its collections; the
        # response serializes them, so load them again (new events included).
        await db.refresh(cancelled, attribute_names=["items", "events"])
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
