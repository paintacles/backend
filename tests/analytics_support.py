"""Seeding for the analytics tests: orders, collections, shipped and delivered notes written
straight to the database so a test controls exactly which days separate each event."""

import uuid
from datetime import UTC, datetime, timedelta

from domains.catalog.models import Collection, CollectionMember
from domains.orders.models import Order, OrderEvent, OrderEventKind, OrderStatus
from tests.recommendation_support import make_customer, make_product, paid_order

URL = "/api/v1/admin/analytics/insights"
JUNE = datetime(2026, 6, 10, 12, 0, tzinfo=UTC)
JUNE_RANGE = {"start": "2026-06-01", "end": "2026-06-30"}


async def collection(db, title="Summer", products=(), rule=None) -> Collection:
    made = Collection(slug=title.lower().replace(" ", "-"), title=title, rule=rule)
    db.add(made)
    await db.flush()
    for position, each in enumerate(products):
        db.add(CollectionMember(collection_id=made.id, product_id=each.id, position=position))
    await db.flush()
    return made


async def add_event(db, order, kind: OrderEventKind, at: datetime, meta=None) -> None:
    db.add(OrderEvent(order_id=order.id, kind=kind, actor="test", created_at=at, meta=meta or {}))
    await db.flush()


async def order(
    db,
    *,
    country="US",
    paid_at=JUNE,
    status=OrderStatus.PAID,
    products=None,
    shipped_after: float | None = None,
    delivered_after: float | None = None,
    **kwargs,
) -> Order:
    """A paid order shipping to `country`. `shipped_after` / `delivered_after` are days after
    the paid moment at which a FULFILLED event / delivered note is written."""
    customer = await make_customer(db)
    products = products if products is not None else [await make_product(db)]
    made = await paid_order(db, customer, products, paid_at=paid_at, status=status, **kwargs)
    made.shipping_address = {"country": country, "name": "Pat Example", "line1": "1 Main St"}
    await db.flush()
    if shipped_after is not None:
        await add_event(db, made, OrderEventKind.FULFILLED, paid_at + timedelta(days=shipped_after))
    if delivered_after is not None:
        await add_event(
            db,
            made,
            OrderEventKind.ADJUSTMENT,
            paid_at + timedelta(days=delivered_after),
            {"delivered": True},
        )
    return made


async def read(client, headers, name, **params):
    return await client.get(f"{URL}/{name}", headers=headers, params=params)


def new_id() -> str:
    return uuid.uuid4().hex
