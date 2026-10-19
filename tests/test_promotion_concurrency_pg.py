"""Checkouts of one promotion race on a real row lock (SQLite ignores FOR UPDATE).

Runs only against Postgres (PAINT_TEST_DB_URL=postgresql+asyncpg://...). These tests commit
for real from separate sessions and remove their own rows.
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.catalog.models import Product
from domains.customers.models import Customer
from domains.orders.models import Order, OrderStatus
from domains.promotions import service
from domains.promotions.errors import CodeInvalidError
from domains.promotions.models import Promotion, PromotionGrant, PromotionRedemption

URL = os.environ.get("PAINT_TEST_DB_URL", "")

pytestmark = pytest.mark.skipif(
    not URL.startswith("postgresql"), reason="needs Postgres (row locks)"
)


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    made: dict[str, list] = {"promotions": [], "customers": [], "orders": [], "products": []}

    async def promotion(**over) -> uuid.UUID:
        tag = uuid.uuid4().hex[:8].upper()
        now = datetime.now(UTC)
        async with factory() as s:
            row = Promotion(
                name="race",
                title="race",
                code=f"RACE{tag}",
                audience=over.pop("audience", "public"),
                kind="percent",
                percent_bp=1000,
                starts_at=now - timedelta(hours=1),
                ends_at=now + timedelta(days=10),
                status="active",
                created_by="admin:test",
                **over,
            )
            s.add(row)
            await s.commit()
            made["promotions"].append(row.id)
            return row.id

    async def customer_with_order() -> tuple[uuid.UUID, uuid.UUID]:
        tag = uuid.uuid4().hex[:10]
        async with factory() as s:
            customer = Customer(
                email=f"race-{tag}@example.com", password_hash="x", phone="+14155550100"
            )
            s.add(customer)
            await s.flush()
            order = Order(
                order_number=f"P-{tag.upper()}",
                customer_id=customer.id,
                status=OrderStatus.PENDING_PAYMENT,
                idempotency_key=tag,
                total_minor=100,
                currency="USD",
                provider="printify",
                shipping_address={"country": "US"},
                price_breakdown={},
            )
            s.add(order)
            await s.commit()
            made["customers"].append(customer.id)
            made["orders"].append(order.id)
            return customer.id, order.id

    yield factory, promotion, customer_with_order

    async with factory() as s:
        await s.execute(delete(PromotionRedemption))
        await s.execute(delete(PromotionGrant))
        await s.execute(delete(Order).where(Order.id.in_(made["orders"])))
        await s.execute(delete(Promotion).where(Promotion.id.in_(made["promotions"])))
        await s.execute(delete(Customer).where(Customer.id.in_(made["customers"])))
        await s.execute(delete(Product).where(Product.id.in_(made["products"])))
        await s.commit()
    await engine.dispose()


async def _checkout_like(factory, promotion_id, customer_id, order_id) -> str:
    """What checkout does with a promotion: lock it, judge it, record the redemption."""
    async with factory() as s:
        await service.lock(s, promotion_id)
        promo = await service.get(s, promotion_id)
        try:
            evaluation = await service.evaluate(s, promo, customer_id, [], None)
        except CodeInvalidError:
            await s.rollback()
            return "refused"
        await service.hold(s, evaluation, customer_id, order_id, "USD")
        await s.commit()
        return "held"


async def test_twenty_checkouts_cannot_overshoot_a_total_cap_of_five(world):
    factory, promotion, customer_with_order = world
    promotion_id = await promotion(total_cap=5)
    buyers = [await customer_with_order() for _ in range(20)]
    results = await asyncio.gather(
        *(_checkout_like(factory, promotion_id, c, o) for c, o in buyers)
    )
    assert results.count("held") == 5 and results.count("refused") == 15
    async with factory() as s:
        counted = await s.scalar(
            select(func.count())
            .select_from(PromotionRedemption)
            .where(PromotionRedemption.promotion_id == promotion_id)
        )
    assert counted == 5


async def test_one_customer_cannot_use_a_per_customer_cap_of_one_twice_at_once(world):
    factory, promotion, customer_with_order = world
    promotion_id = await promotion()
    customer_id, first = await customer_with_order()
    # Two unpaid orders of the same customer racing for the one place.
    async with factory() as s:
        twin = Order(
            order_number=f"P-{uuid.uuid4().hex[:10].upper()}",
            customer_id=customer_id,
            status=OrderStatus.PENDING_PAYMENT,
            idempotency_key=uuid.uuid4().hex[:10],
            total_minor=100,
            currency="USD",
            provider="printify",
            shipping_address={"country": "US"},
            price_breakdown={},
        )
        s.add(twin)
        await s.commit()
        second = twin.id
    try:
        results = await asyncio.gather(
            _checkout_like(factory, promotion_id, customer_id, first),
            _checkout_like(factory, promotion_id, customer_id, second),
        )
        assert sorted(results) == ["held", "refused"]
    finally:
        async with factory() as s:
            await s.execute(delete(PromotionRedemption))
            await s.execute(delete(Order).where(Order.id == second))
            await s.commit()


async def test_one_coupon_cannot_pay_for_two_orders_at_once(world):
    factory, promotion, customer_with_order = world
    promotion_id = await promotion(audience="personal", per_customer_cap=5)
    customer_id, first = await customer_with_order()
    async with factory() as s:
        await service.issue_grant(
            s, promotion_id, customer_id, source="issued", reason="t", issued_by="admin:t"
        )
        await s.commit()
        twin = Order(
            order_number=f"P-{uuid.uuid4().hex[:10].upper()}",
            customer_id=customer_id,
            status=OrderStatus.PENDING_PAYMENT,
            idempotency_key=uuid.uuid4().hex[:10],
            total_minor=100,
            currency="USD",
            provider="printify",
            shipping_address={"country": "US"},
            price_breakdown={},
        )
        s.add(twin)
        await s.commit()
        second = twin.id
    try:
        results = await asyncio.gather(
            _checkout_like(factory, promotion_id, customer_id, first),
            _checkout_like(factory, promotion_id, customer_id, second),
        )
        assert sorted(results) == ["held", "refused"]
    finally:
        async with factory() as s:
            await s.execute(delete(PromotionRedemption))
            await s.execute(delete(Order).where(Order.id == second))
            await s.commit()


async def _discover(factory, promotion_id, customer_id) -> bool:
    from domains.promotions import rewards

    async with factory() as s:
        grant = await rewards.discover(s, promotion_id, customer_id)
        await s.commit()
        return grant is not None


async def test_twelve_customers_cannot_find_more_places_of_an_egg_than_it_has(world):
    factory, promotion, customer_with_order = world
    promotion_id = await promotion(audience="egg", max_discoveries=3)
    finders = [(await customer_with_order())[0] for _ in range(12)]
    results = await asyncio.gather(*(_discover(factory, promotion_id, c) for c in finders))
    assert results.count(True) == 3
    async with factory() as s:
        held = await s.scalar(
            select(func.count())
            .select_from(PromotionGrant)
            .where(PromotionGrant.promotion_id == promotion_id)
        )
    assert held == 3
