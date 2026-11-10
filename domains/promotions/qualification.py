"""Who qualifies for a reward. Admin-only: nothing in this module is ever sent to a customer.

A qualification is a short list of named rules, combined with `all` or `any`. There is no
free-form expression: the rules are a closed set so an admin cannot write one that is slow or
wrong, and so anyone reading a promotion can tell what it means.

Spend and order counts only include **settled** orders: delivered, delivered long enough ago to
be past the defect window (`REWARD_SETTLE_DAYS`), and never refunded (not even partly). A
customer who buys, gets a refund and buys again does not climb toward a milestone.

Admin-created bulk orders (an organizer buying for a gathering) do not count toward the retail
rules (`orders_count`, `orders_in_window`, `lifetime_spend`): one 100 unit order would otherwise
read as a single order and its whole value. They have a rule of their own, `bulk_orders_count`.

Birthday: the profile stores only a month. The `birthday_month` rule is true during that month
and is used for nothing else.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ColumnElement, and_, exists, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import reward_settle_days
from domains.catalog import repository as catalog_repo
from domains.catalog import service as catalog_service
from domains.catalog.models import Collection, Product, Variant
from domains.customers.models import Customer
from domains.orders.models import (
    ORDER_KIND_BULK,
    Order,
    OrderEvent,
    OrderEventKind,
    OrderItem,
    OrderStatus,
)
from domains.payments.models import Payment, PaymentTransaction


class _Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OrdersCount(_Rule):
    """At least `min` settled orders: a milestone."""

    type: Literal["orders_count"]
    min: int = Field(..., ge=1, le=1000)


class OrdersInWindow(_Rule):
    """At least `min` settled orders in the last `days` days: frequency."""

    type: Literal["orders_in_window"]
    min: int = Field(..., ge=2, le=100)
    days: int = Field(..., ge=1, le=365)


class LifetimeSpend(_Rule):
    """At least this much spent in total on settled orders (USD minor units)."""

    type: Literal["lifetime_spend"]
    min_usd_minor: int = Field(..., ge=100, le=1_000_000_000)


class BulkOrdersCount(_Rule):
    """At least `min` settled admin-created bulk orders: the organizer who comes back."""

    type: Literal["bulk_orders_count"]
    min: int = Field(..., ge=1, le=100)


class BirthdayMonth(_Rule):
    """It is the customer's birthday month."""

    type: Literal["birthday_month"]


class PurchasedProduct(_Rule):
    """Has a settled order containing this product."""

    type: Literal["purchased_product"]
    product_id: UUID


class PurchasedCollection(_Rule):
    """Has a settled order containing a product shown in this collection."""

    type: Literal["purchased_collection"]
    collection_id: UUID


AnyRule = Annotated[
    OrdersCount
    | OrdersInWindow
    | LifetimeSpend
    | BulkOrdersCount
    | BirthdayMonth
    | PurchasedProduct
    | PurchasedCollection,
    Field(discriminator="type"),
]
# Loyalty rewards are for milestones and frequency (and birthdays), not for one purchase.
LOYALTY_TYPES = frozenset(
    {"orders_count", "orders_in_window", "lifetime_spend", "bulk_orders_count", "birthday_month"}
)


class Qualification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match: Literal["all", "any"] = "all"
    rules: list[AnyRule] = Field(..., min_length=1, max_length=5)


def parse(raw: dict | None) -> Qualification | None:
    return None if raw is None else Qualification.model_validate(raw)


def _settled(now: datetime, settle_days: int):
    """Orders that count: delivered at least `settle_days` ago, and never refunded."""
    delivered = (
        select(OrderEvent.order_id, func.min(OrderEvent.created_at).label("at"))
        .where(OrderEvent.kind == OrderEventKind.FULFILLED)
        .group_by(OrderEvent.order_id)
        .subquery()
    )
    refunded = (
        select(PaymentTransaction.id)
        .join(Payment, Payment.id == PaymentTransaction.payment_id)
        .where(Payment.order_id == Order.id, PaymentTransaction.kind == "refund")
        .exists()
    )
    return (
        select(
            Order.id.label("order_id"),
            Order.customer_id.label("customer_id"),
            Order.kind.label("kind"),
            Order.total_usd_minor.label("usd"),
            delivered.c.at.label("settled_at"),
        )
        .join(delivered, delivered.c.order_id == Order.id)
        .where(
            Order.status == OrderStatus.FULFILLED,
            delivered.c.at <= now - timedelta(days=settle_days),
            ~refunded,
        )
        .subquery()
    )


def _bought(settled, *extra: ColumnElement[bool]) -> ColumnElement[bool]:
    return exists(
        select(1)
        .select_from(settled)
        .join(OrderItem, OrderItem.order_id == settled.c.order_id)
        .join(Variant, Variant.id == OrderItem.variant_id)
        .join(Product, Product.id == Variant.product_id)
        .where(settled.c.customer_id == Customer.id, *extra)
    )


async def build(
    db: AsyncSession, qualification: Qualification | None, now: datetime | None = None
) -> ColumnElement[bool]:
    """The qualification as a condition over `Customer` (an account that is not deleted)."""
    now = now or datetime.now(UTC)
    base = Customer.deleted_at.is_(None)
    if qualification is None:
        return base
    settled = _settled(now, reward_settle_days())
    dialect = db.get_bind().dialect.name
    parts: list[ColumnElement[bool]] = []
    for rule in qualification.rules:
        if isinstance(rule, OrdersCount):
            count = (
                select(func.count())
                .select_from(settled)
                .where(settled.c.customer_id == Customer.id, settled.c.kind != ORDER_KIND_BULK)
                .scalar_subquery()
            )
            parts.append(count >= rule.min)
        elif isinstance(rule, BulkOrdersCount):
            count = (
                select(func.count())
                .select_from(settled)
                .where(settled.c.customer_id == Customer.id, settled.c.kind == ORDER_KIND_BULK)
                .scalar_subquery()
            )
            parts.append(count >= rule.min)
        elif isinstance(rule, OrdersInWindow):
            count = (
                select(func.count())
                .select_from(settled)
                .where(
                    settled.c.customer_id == Customer.id,
                    settled.c.kind != ORDER_KIND_BULK,
                    settled.c.settled_at >= now - timedelta(days=rule.days),
                )
                .scalar_subquery()
            )
            parts.append(count >= rule.min)
        elif isinstance(rule, LifetimeSpend):
            spent = (
                select(func.coalesce(func.sum(settled.c.usd), 0))
                .where(settled.c.customer_id == Customer.id, settled.c.kind != ORDER_KIND_BULK)
                .scalar_subquery()
            )
            parts.append(spent >= rule.min_usd_minor)
        elif isinstance(rule, BirthdayMonth):
            parts.append(Customer.birthday_month == now.month)
        elif isinstance(rule, PurchasedProduct):
            parts.append(_bought(settled, Product.id == rule.product_id))
        else:
            collection: Collection | None = await catalog_repo.get_collection(
                db, rule.collection_id
            )
            parts.append(
                false()
                if collection is None
                else _bought(settled, catalog_service.membership_clause(collection, dialect))
            )
    joined = and_(*parts) if qualification.match == "all" else or_(*parts)
    return and_(base, joined)


async def count(
    db: AsyncSession, qualification: Qualification | None, *, marketing_only: bool = False
) -> int:
    condition = await build(db, qualification)
    query = select(func.count()).select_from(Customer).where(condition)
    if marketing_only:
        query = query.where(Customer.marketing_emails.is_(True))
    return int(await db.scalar(query) or 0)


async def qualifies(
    db: AsyncSession, qualification: Qualification | None, customer_id: UUID
) -> bool:
    condition = await build(db, qualification)
    found = await db.scalar(select(Customer.id).where(Customer.id == customer_id, condition))
    return found is not None


async def customers_after(
    db: AsyncSession,
    qualification: Qualification | None,
    *,
    after: UUID | None,
    limit: int,
    marketing_only: bool,
    without_grant_for: UUID | None = None,
    without_notice: tuple[UUID, str] | None = None,
    without_redemption_for: UUID | None = None,
) -> list[UUID]:
    """Customers who qualify, in id order after `after`. `without_grant_for` leaves out those who
    already hold a coupon from that promotion (for issuing); `marketing_only` those who have
    not agreed to promotional mail (for announcing); `without_notice` those already told at
    that stage; `without_redemption_for` those with an order that carries the promotion."""
    from domains.promotions.models import (
        PromotionGrant,
        PromotionNotice,
        PromotionRedemption,
        RedemptionStatus,
    )

    condition = await build(db, qualification)
    query = select(Customer.id).where(condition)
    if after is not None:
        query = query.where(Customer.id > after)
    if marketing_only:
        query = query.where(Customer.marketing_emails.is_(True))
    if without_grant_for is not None:
        query = query.where(
            ~exists().where(
                PromotionGrant.promotion_id == without_grant_for,
                PromotionGrant.customer_id == Customer.id,
            )
        )
    if without_notice is not None:
        promotion_id, stage = without_notice
        query = query.where(
            ~exists().where(
                PromotionNotice.promotion_id == promotion_id,
                PromotionNotice.customer_id == Customer.id,
                PromotionNotice.stage == stage,
            )
        )
    if without_redemption_for is not None:
        query = query.where(
            ~exists().where(
                PromotionRedemption.promotion_id == without_redemption_for,
                PromotionRedemption.customer_id == Customer.id,
                PromotionRedemption.status.in_(
                    (RedemptionStatus.HELD.value, RedemptionStatus.CONSUMED.value)
                ),
            )
        )
    rows = await db.execute(query.order_by(Customer.id).limit(limit))
    return list(rows.scalars())
