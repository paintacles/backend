"""Order data access. Owner scoping on every read; idempotency lookup first."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from domains.customers.models import Customer
from domains.orders.models import (
    Cart,
    CartItem,
    CartStatus,
    GiftRecipientRecord,
    Order,
    OrderEvent,
)
from shared.audit import check_actor

_ORDER_DETAIL = (
    selectinload(Order.items),
    selectinload(Order.events),
)


async def save(db: AsyncSession, *instances: object) -> None:
    db.add_all(instances)
    await db.flush()
    for instance in instances:
        await db.refresh(instance)


async def get_cart(db: AsyncSession, customer_id: UUID, cart_id: UUID) -> Cart | None:
    result = await db.execute(
        select(Cart)
        .options(selectinload(Cart.items))
        .where(Cart.id == cart_id, Cart.customer_id == customer_id)
    )
    return result.scalar_one_or_none()


async def get_active_cart(db: AsyncSession, customer_id: UUID) -> Cart | None:
    result = await db.execute(
        select(Cart)
        .options(selectinload(Cart.items))
        .where(Cart.customer_id == customer_id, Cart.status == CartStatus.ACTIVE)
        .order_by(Cart.created_at.desc(), Cart.id)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_latest_abandoned_cart(db: AsyncSession, customer_id: UUID) -> Cart | None:
    """The customer's most recently touched abandoned cart that still has items."""
    result = await db.execute(
        select(Cart)
        .options(selectinload(Cart.items))
        .where(
            Cart.customer_id == customer_id,
            Cart.status == CartStatus.ABANDONED,
            select(CartItem.id).where(CartItem.cart_id == Cart.id).exists(),
        )
        .order_by(Cart.updated_at.desc(), Cart.id)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def mark_carts_abandoned(db: AsyncSession, idle_before: datetime) -> int:
    """Active carts with items, untouched since `idle_before`, become abandoned. `updated_at`
    is held as it was: it says when the customer last touched the cart, not when we swept.

    The gift is dropped as a whole. The recipient's email is not kept for a cart nobody is
    coming back to, and a gift without it would check out with no check-in email and nothing
    telling the customer why; a cart that comes back is plainly not a gift, to set up again.
    Returns how many carts were abandoned."""
    result = await db.execute(
        update(Cart)
        .where(
            Cart.status == CartStatus.ACTIVE,
            Cart.updated_at < idle_before,
            select(CartItem.id).where(CartItem.cart_id == Cart.id).exists(),
        )
        .values(
            status=CartStatus.ABANDONED,
            updated_at=Cart.updated_at,
            is_gift=False,
            gift_message=None,
            gift_recipient_name=None,
            gift_recipient_email=None,
        )
        .execution_options(synchronize_session=False)
    )
    abandoned = result.rowcount or 0
    # A cart emptied after its gift was set is never abandoned (there is nothing in it to come
    # back to), yet it would keep the recipient's email for good. It stays as it is, without
    # the gift.
    await db.execute(
        update(Cart)
        .where(
            Cart.status == CartStatus.ACTIVE,
            Cart.updated_at < idle_before,
            ~select(CartItem.id).where(CartItem.cart_id == Cart.id).exists(),
            or_(
                Cart.is_gift.is_(True),
                Cart.gift_message.is_not(None),
                Cart.gift_recipient_name.is_not(None),
                Cart.gift_recipient_email.is_not(None),
            ),
        )
        .values(
            updated_at=Cart.updated_at,
            is_gift=False,
            gift_message=None,
            gift_recipient_name=None,
            gift_recipient_email=None,
        )
        .execution_options(synchronize_session=False)
    )
    return abandoned


async def carts_due_reminder(
    db: AsyncSession, idle_before: datetime, not_before: datetime, limit: int
) -> list[tuple[Cart, Customer]]:
    """Active carts with items that went idle between `not_before` and `idle_before`, whose
    owner agreed to promotional email, has not been reminded for this idle period and has not
    ordered since. Oldest first. Not locked: `claim_cart_reminder` decides who sends."""
    ordered_since = (
        select(Order.id)
        .where(Order.customer_id == Cart.customer_id, Order.created_at >= Cart.updated_at)
        .exists()
    )
    rows = await db.execute(
        select(Cart, Customer)
        .join(Customer, Customer.id == Cart.customer_id)
        .where(
            Cart.status == CartStatus.ACTIVE,
            Cart.updated_at <= idle_before,
            Cart.updated_at > not_before,
            or_(Cart.reminded_at.is_(None), Cart.reminded_at < Cart.updated_at),
            select(CartItem.id).where(CartItem.cart_id == Cart.id).exists(),
            Customer.marketing_emails.is_(True),
            Customer.deleted_at.is_(None),
            ~ordered_since,
        )
        .options(selectinload(Cart.items))
        .order_by(Cart.updated_at, Cart.id)
        .limit(limit)
    )
    return [(cart, customer) for cart, customer in rows.all()]


async def claim_cart_reminder(
    db: AsyncSession, cart_id: UUID, seen_updated_at: datetime, at: datetime
) -> bool:
    """Take the reminder for a cart as it was when it was read. False when the customer touched
    the cart since, or another sweep took it first: then there is nothing to send. Nothing is
    locked while the cart is priced; this one statement is what decides who sends. It leaves
    `updated_at` alone (it says when the customer last touched the cart)."""
    result = await db.execute(
        update(Cart)
        .where(
            Cart.id == cart_id,
            Cart.status == CartStatus.ACTIVE,
            Cart.updated_at == seen_updated_at,
            or_(Cart.reminded_at.is_(None), Cart.reminded_at < Cart.updated_at),
        )
        .values(reminded_at=at, updated_at=Cart.updated_at)
        .execution_options(synchronize_session=False)
    )
    return bool(result.rowcount)


async def get_cart_item_by_id(db: AsyncSession, cart_id: UUID, item_id: UUID) -> CartItem | None:
    result = await db.execute(
        select(CartItem).where(CartItem.cart_id == cart_id, CartItem.id == item_id)
    )
    return result.scalar_one_or_none()


async def lock_order(db: AsyncSession, customer_id: UUID, order_id: UUID) -> Order | None:
    """The customer's order with its row locked (and freshly read) until the transaction
    ends: cancel and the release to print must not interleave."""
    result = await db.execute(
        select(Order)
        .where(Order.id == order_id, Order.customer_id == customer_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def get_cart_item(db: AsyncSession, cart_id: UUID, variant_id: UUID) -> CartItem | None:
    result = await db.execute(
        select(CartItem).where(CartItem.cart_id == cart_id, CartItem.variant_id == variant_id)
    )
    return result.scalar_one_or_none()


async def get_order(db: AsyncSession, customer_id: UUID, order_id: UUID) -> Order | None:
    result = await db.execute(
        select(Order)
        .options(*_ORDER_DETAIL)
        .where(Order.id == order_id, Order.customer_id == customer_id)
    )
    return result.scalar_one_or_none()


async def get_order_by_key(
    db: AsyncSession, customer_id: UUID, idempotency_key: str
) -> Order | None:
    result = await db.execute(
        select(Order)
        .options(*_ORDER_DETAIL)
        .where(Order.customer_id == customer_id, Order.idempotency_key == idempotency_key)
    )
    return result.scalar_one_or_none()


async def list_orders(
    db: AsyncSession, customer_id: UUID, limit: int, offset: int
) -> tuple[list[Order], int]:
    items = (
        await db.execute(
            select(Order)
            .options(*_ORDER_DETAIL)
            .where(Order.customer_id == customer_id)
            .order_by(Order.created_at.desc(), Order.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars()
    total = await db.scalar(
        select(func.count()).select_from(Order).where(Order.customer_id == customer_id)
    )
    return list(items), total or 0


async def order_number_taken(db: AsyncSession, order_number: str) -> bool:
    return (
        await db.execute(select(Order.id).where(Order.order_number == order_number).limit(1))
    ).scalar_one_or_none() is not None


async def record_event(
    db: AsyncSession,
    order: Order,
    kind: object,
    actor: str,
    amount_minor: int | None = None,
    meta: dict | None = None,
) -> OrderEvent:
    check_actor(actor)  # unattributed mutations are defects, not edge cases
    event = OrderEvent(
        order_id=order.id, kind=kind, actor=actor, amount_minor=amount_minor, meta=meta or {}
    )
    db.add(event)
    await db.flush()
    return event


async def purge_gift_records(db: AsyncSession, now: datetime) -> int:
    """Delete gift recipient audit records past their `expires_at`."""
    result = await db.execute(
        delete(GiftRecipientRecord).where(GiftRecipientRecord.expires_at < now)
    )
    return result.rowcount or 0
