"""Shared helpers for the review tests: a delivered order with several products, a customer who
can review it, and quick reads of a product's rating."""

import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update

from domains.catalog.models import Product, Variant
from domains.customers.models import Customer
from domains.fulfillment.models import Fulfillment, FulfillmentStatus
from domains.orders.models import Order, OrderItem, OrderStatus
from domains.reviews import service as reviews_service
from domains.reviews.models import ReviewRequest
from tests.rewards_support import C
from tests.support import register
from tests.test_cart_quote_checkout import _product

R = "/api/v1/reviews"
AR = "/api/v1/admin/reviews"
GOOD = "Printed beautifully and arrived well packed. The colours match the photos."


async def shopper(client) -> tuple[dict, UUID]:
    headers = await register(client)
    me = (await client.get(f"{C}/me", headers=headers)).json()
    return headers, UUID(me["id"])


async def products(client, admin, n: int = 1) -> list[tuple[str, str]]:
    """n live products, each (product_id, variant_id)."""
    out = []
    for _ in range(n):
        pid, (vid,) = await _product(client, admin)
        out.append((pid, vid))
    return out


async def product_in_sizes(client, admin, n: int = 2) -> tuple[str, list[str]]:
    """One live product with n variants (sizes): (product_id, variant_ids)."""
    return await _product(client, admin, variants=n)


async def delivered_order(
    db,
    customer_id: UUID,
    variant_ids: list[str],
    *,
    days_ago: float = 1,
    status: OrderStatus = OrderStatus.FULFILLED,
    fulfillment: FulfillmentStatus | None = FulfillmentStatus.DELIVERED,
    open_window: bool = True,
) -> Order:
    """An order of the given variants that was delivered `days_ago` days ago, with its review
    windows opened from that day."""
    tag = uuid.uuid4().hex[:10]
    order = Order(
        order_number=f"P-{tag.upper()}",
        customer_id=customer_id,
        status=status,
        idempotency_key=tag,
        total_minor=2500,
        total_usd_minor=2500,
        currency="USD",
        provider="test",
        shipping_address={"country": "US"},
        price_breakdown={},
        items=[
            OrderItem(
                variant_id=UUID(v), sku=f"S-{i}-{tag}", title="Item", quantity=1, unit_minor=2500
            )
            for i, v in enumerate(variant_ids)
        ],
    )
    db.add(order)
    await db.flush()
    if fulfillment is not None:
        db.add(
            Fulfillment(
                order_id=order.id,
                provider="test",
                provider_order_id=f"po-{tag}",
                status=fulfillment,
            )
        )
        await db.flush()
    if open_window:
        await reviews_service.open_requests_for_order(
            db, order.id, datetime.now(UTC) - timedelta(days=days_ago)
        )
    return order


async def age_requests(db, order_id: UUID, days: float) -> None:
    """Make an order's review windows open `days` days ago (and so close that much sooner)."""
    opened = datetime.now(UTC) - timedelta(days=days)
    await db.execute(
        update(ReviewRequest)
        .where(ReviewRequest.order_id == order_id)
        .values(opens_at=opened, expires_at=opened + timedelta(days=60))
    )
    await db.flush()
    db.expire_all()


async def rating_of(db, product_id: str) -> tuple[float | None, int]:
    db.expire_all()
    row = (
        await db.execute(
            select(Product.rating_avg, Product.rating_count).where(Product.id == UUID(product_id))
        )
    ).one()
    return (None if row[0] is None else float(row[0])), row[1]


async def name_customer(db, customer_id: UUID, first: str | None, last: str | None) -> None:
    await db.execute(
        update(Customer).where(Customer.id == customer_id).values(first_name=first, last_name=last)
    )
    await db.flush()
    db.expire_all()


async def variant_ids_of(db, product_id: str) -> list[UUID]:
    return list(
        (
            await db.execute(select(Variant.id).where(Variant.product_id == UUID(product_id)))
        ).scalars()
    )


def review_body(product_id: str, rating: int = 5, **over) -> dict:
    return {"product_id": product_id, "rating": rating, "body": GOOD, **over}
