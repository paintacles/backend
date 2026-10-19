"""Insight reads. Every function only selects from tables other domains own and returns one
`Sample` per underlying record, carrying a group label, a moment and (for the day insights) a
whole-day count. No id, address or amount leaves this module, and nothing is written."""

from collections.abc import Iterator
from datetime import datetime
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import service as catalog_service
from domains.catalog.models import Collection, Product, Variant
from domains.orders.models import Order, OrderEvent, OrderEventKind, OrderItem, OrderStatus
from domains.payments.models import RefundReason, RefundRequest, RefundRequestStatus

# A paid order counts while it is still a sale: not cancelled, not refunded in full.
PAID_STATES = (OrderStatus.PAID, OrderStatus.ROUTED, OrderStatus.FULFILLED)
UNKNOWN_COUNTRY = "unknown"
CHUNK = 400
SECONDS_PER_DAY = 86_400


class Sample(NamedTuple):
    group: str
    at: datetime  # its UTC month is the month the record is counted under
    days: int | None = None  # whole days, for the two day insights only


def _chunks(ids: list[UUID]) -> Iterator[list[UUID]]:
    for i in range(0, len(ids), CHUNK):
        yield ids[i : i + CHUNK]


def _country_column():
    # Only the country key is read from the address JSON, never the address itself.
    return Order.shipping_address["country"].as_string()


def _first_event_at(kind: OrderEventKind):
    """Each order's earliest event of this kind, over the whole ledger and not only a range."""
    return (
        select(OrderEvent.order_id, func.min(OrderEvent.created_at).label("at"))
        .where(OrderEvent.kind == kind)
        .group_by(OrderEvent.order_id)
    )


def _whole_days(later: datetime, earlier: datetime) -> int:
    # Complete 24-hour blocks, never negative: a clock-skewed pair counts as zero days.
    return max(int((later - earlier).total_seconds() // SECONDS_PER_DAY), 0)


def _delivered(meta: object) -> bool:
    return isinstance(meta, dict) and meta.get("delivered") is True


async def sales_by_collection(db: AsyncSession, start: datetime, end: datetime) -> list[Sample]:
    """One sample per (paid order, collection holding one of its items). Membership is the
    catalog's own definition (pinned, or matched by the rule and not excluded), so a smart
    collection counts what a shopper sees in it. Items whose variant was deleted cannot be
    traced to a product and are skipped."""
    dialect = db.get_bind().dialect.name
    paid = _first_event_at(OrderEventKind.PAID).subquery()
    collections = (await db.execute(select(Collection))).scalars().all()
    samples: list[Sample] = []
    for collection in collections:
        membership = catalog_service.membership_clause(collection, dialect)
        rows = await db.execute(
            select(Order.id, paid.c.at)
            .join(paid, paid.c.order_id == Order.id)
            .join(OrderItem, OrderItem.order_id == Order.id)
            .join(Variant, Variant.id == OrderItem.variant_id)
            .join(Product, Product.id == Variant.product_id)
            .where(Order.status.in_(PAID_STATES), paid.c.at >= start, paid.c.at < end, membership)
            .distinct()
        )
        samples.extend(Sample(collection.handle, at) for _, at in rows)
    return samples


async def orders_by_country(db: AsyncSession, start: datetime, end: datetime) -> list[Sample]:
    paid = _first_event_at(OrderEventKind.PAID).subquery()
    rows = await db.execute(
        select(_country_column(), paid.c.at)
        .select_from(Order)
        .join(paid, paid.c.order_id == Order.id)
        .where(Order.status.in_(PAID_STATES), paid.c.at >= start, paid.c.at < end)
    )
    return [Sample(country or UNKNOWN_COUNTRY, at) for country, at in rows]


async def refunds_by_reason(db: AsyncSession, start: datetime, end: datetime) -> list[Sample]:
    # `reason` is a plain string column; a value outside the four known reasons is left out.
    rows = await db.execute(
        select(RefundRequest.reason, RefundRequest.decided_at).where(
            RefundRequest.status == RefundRequestStatus.APPROVED,
            RefundRequest.decided_at >= start,
            RefundRequest.decided_at < end,
            RefundRequest.reason.in_([r.value for r in RefundReason]),
        )
    )
    return [Sample(reason, at) for reason, at in rows]


async def ship_days_by_country(db: AsyncSession, start: datetime, end: datetime) -> list[Sample]:
    """Days from paid until the order's first FULFILLED event, for orders whose first such
    event falls in the range. The paid moment may be before the range."""
    paid = _first_event_at(OrderEventKind.PAID).subquery()
    fulfilled = (
        _first_event_at(OrderEventKind.FULFILLED)
        .having(func.min(OrderEvent.created_at) >= start, func.min(OrderEvent.created_at) < end)
        .subquery()
    )
    rows = await db.execute(
        select(_country_column(), paid.c.at, fulfilled.c.at)
        .select_from(Order)
        .join(paid, paid.c.order_id == Order.id)
        .join(fulfilled, fulfilled.c.order_id == Order.id)
        .where(Order.status.in_(PAID_STATES))
    )
    return [
        Sample(country or UNKNOWN_COUNTRY, shipped_at, _whole_days(shipped_at, paid_at))
        for country, paid_at, shipped_at in rows
    ]


async def delivery_days_by_country(
    db: AsyncSession, start: datetime, end: datetime
) -> list[Sample]:
    """Days from paid until the order's first delivered note, for orders whose first note falls
    in the range. The note is an ADJUSTMENT event whose meta says delivered, filtered here
    rather than in SQL so SQLite and PostgreSQL agree."""
    first_in_range: dict[UUID, datetime] = {}
    in_range = await db.execute(
        select(OrderEvent.order_id, OrderEvent.created_at, OrderEvent.meta).where(
            OrderEvent.kind == OrderEventKind.ADJUSTMENT,
            OrderEvent.created_at >= start,
            OrderEvent.created_at < end,
        )
    )
    for order_id, at, meta in in_range:
        if _delivered(meta) and (order_id not in first_in_range or at < first_in_range[order_id]):
            first_in_range[order_id] = at
    if not first_in_range:
        return []

    # A note from before the range means the first delivery was earlier: not this range's.
    delivered_earlier: set[UUID] = set()
    for chunk in _chunks(list(first_in_range)):
        earlier = await db.execute(
            select(OrderEvent.order_id, OrderEvent.meta).where(
                OrderEvent.kind == OrderEventKind.ADJUSTMENT,
                OrderEvent.order_id.in_(chunk),
                OrderEvent.created_at < start,
            )
        )
        delivered_earlier.update(order_id for order_id, meta in earlier if _delivered(meta))
    candidates = [i for i in first_in_range if i not in delivered_earlier]

    paid = _first_event_at(OrderEventKind.PAID).subquery()
    samples: list[Sample] = []
    for chunk in _chunks(candidates):
        rows = await db.execute(
            select(Order.id, _country_column(), paid.c.at)
            .join(paid, paid.c.order_id == Order.id)
            .where(Order.id.in_(chunk), Order.status.in_(PAID_STATES))
        )
        for order_id, country, paid_at in rows:
            delivered_at = first_in_range[order_id]
            samples.append(
                Sample(country or UNKNOWN_COUNTRY, delivered_at, _whole_days(delivered_at, paid_at))
            )
    return samples
