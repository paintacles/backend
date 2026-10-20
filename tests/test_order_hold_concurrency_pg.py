"""Cancel and the release to print race on a real row lock (SQLite ignores FOR UPDATE).

Runs only against Postgres (PAINT_TEST_DB_URL=postgresql+asyncpg://...). These tests commit
for real from separate sessions and remove their own rows.
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.catalog.models import Product, ProductStatus, Variant
from domains.customers.models import Customer
from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.adapters import registry
from domains.fulfillment.adapters.test_adapter import TestAdapter
from domains.fulfillment.models import Fulfillment, ProviderVariantMap
from domains.ops.models import DeadLetter, TaskOutbox
from domains.orders import service as orders_service
from domains.orders.errors import OrderInProductionError
from domains.orders.models import Order, OrderItem, OrderStatus
from domains.payments.models import Payment, PaymentStatus, PaymentTransaction, RefundRequest

URL = os.environ.get("PAINT_TEST_DB_URL", "")

pytestmark = pytest.mark.skipif(
    not URL.startswith("postgresql"), reason="needs Postgres (row locks)"
)


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    made: dict[str, list] = {"orders": [], "customers": [], "products": []}

    async def seed() -> tuple[uuid.UUID, uuid.UUID]:
        tag = uuid.uuid4().hex[:10]
        async with factory() as s:
            customer = Customer(
                email=f"race-{tag}@example.com", password_hash="x", phone="+14155550100"
            )
            product = Product(slug=f"race-{tag}", title="T", status=ProductStatus.ACTIVE)
            s.add_all([customer, product])
            await s.flush()
            variant = Variant(product_id=product.id, sku=f"R-{tag}", title="M", price_minor=100)
            s.add(variant)
            await s.flush()
            s.add(
                ProviderVariantMap(
                    variant_id=variant.id, provider="printify", provider_variant_id="1"
                )
            )
            order = Order(
                order_number=f"P-{tag.upper()}",
                customer_id=customer.id,
                status=OrderStatus.PAID,
                idempotency_key=tag,
                total_minor=100,
                currency="USD",
                provider="printify",
                shipping_address={"first_name": "A", "last_name": "B", "country": "US"},
                price_breakdown={"provider_rationale": "only printify holds every line"},
                fulfillment_release_at=datetime.now(UTC) - timedelta(minutes=1),
                items=[
                    OrderItem(
                        variant_id=variant.id, sku=f"R-{tag}", title="M", quantity=1, unit_minor=100
                    )
                ],
            )
            s.add(order)
            await s.flush()
            payment = Payment(
                order_id=order.id,
                amount_minor=100,
                status=PaymentStatus.CONFIRMED,
                provider="test",
                provider_ref="chg_race",
            )
            s.add(payment)
            await s.flush()
            s.add(
                PaymentTransaction(
                    payment_id=payment.id,
                    kind="charge",
                    amount_minor=100,
                    status="succeeded",
                    reference=f"{payment.id}-1",
                    provider_ref="chg_race",
                )
            )
            await s.commit()
            made["orders"].append(order.id)
            made["customers"].append(customer.id)
            made["products"].append(product.id)
            return order.id, customer.id

    yield factory, seed

    async with factory() as s:
        orders = made["orders"]
        pay_ids = (
            (await s.execute(select(Payment.id).where(Payment.order_id.in_(orders))))
            .scalars()
            .all()
        )
        await s.execute(delete(RefundRequest).where(RefundRequest.payment_id.in_(pay_ids)))
        await s.execute(delete(Payment).where(Payment.id.in_(pay_ids)))
        await s.execute(delete(Fulfillment).where(Fulfillment.order_id.in_(orders)))
        await s.execute(delete(Order).where(Order.id.in_(orders)))
        await s.execute(delete(Customer).where(Customer.id.in_(made["customers"])))
        await s.execute(delete(Product).where(Product.id.in_(made["products"])))
        await s.execute(delete(TaskOutbox))
        await s.execute(delete(DeadLetter))
        await s.commit()
    await engine.dispose()


class _SlowAdapter(TestAdapter):
    """create_order waits until released, so the order lock is held across the 'provider call'."""

    started: asyncio.Event
    release: asyncio.Event

    async def create_order(self, payload):
        _SlowAdapter.started.set()
        await _SlowAdapter.release.wait()
        return await super().create_order(payload)


async def _release(factory, order_id):
    async with factory() as s:
        outcome = await fulfillment_service.release_order(s, order_id)
        await s.commit()
        return outcome


async def _cancel(factory, order_id, customer_id):
    async with factory() as s:
        try:
            await orders_service.cancel(s, customer_id, order_id, actor=f"customer:{customer_id}")
        except OrderInProductionError:
            await s.rollback()
            return "in_production"
        await s.commit()
        return "cancelled"


async def test_cancel_waits_for_a_release_in_flight_and_then_is_refused(world, monkeypatch):
    factory, seed = world
    order_id, customer_id = await seed()
    _SlowAdapter.started, _SlowAdapter.release = asyncio.Event(), asyncio.Event()
    monkeypatch.setattr(registry, "get", lambda name: _SlowAdapter())

    releasing = asyncio.create_task(_release(factory, order_id))
    await asyncio.wait_for(_SlowAdapter.started.wait(), 10)
    cancelling = asyncio.create_task(_cancel(factory, order_id, customer_id))
    done, _ = await asyncio.wait({cancelling}, timeout=0.8)
    assert not done, "cancel must wait on the order lock while the order is being sent to print"

    _SlowAdapter.release.set()
    assert await releasing == "routed"
    assert await cancelling == "in_production"
    async with factory() as s:
        order = (await s.execute(select(Order).where(Order.id == order_id))).scalar_one()
        assert order.status in (OrderStatus.ROUTED, OrderStatus.FULFILLED)
        assert (await s.execute(select(Fulfillment))).scalars().all()
        assert (await s.execute(select(RefundRequest))).scalars().all() == []


async def test_cancel_and_release_never_both_win(world, monkeypatch):
    factory, seed = world
    monkeypatch.setattr(registry, "get", lambda name: TestAdapter())
    outcomes = set()
    for _ in range(8):
        order_id, customer_id = await seed()
        released, cancelled = await asyncio.gather(
            _release(factory, order_id), _cancel(factory, order_id, customer_id)
        )
        async with factory() as s:
            order = (await s.execute(select(Order).where(Order.id == order_id))).scalar_one()
            printed = (
                await s.execute(select(Fulfillment).where(Fulfillment.order_id == order_id))
            ).scalar_one_or_none()
        if printed is not None:
            assert (released, cancelled) == ("routed", "in_production")
            assert order.status in (OrderStatus.ROUTED, OrderStatus.FULFILLED)
        else:
            assert (released, cancelled) == ("noop", "cancelled")
            assert order.status == OrderStatus.CANCELLED
        outcomes.add(cancelled)
    assert outcomes <= {"cancelled", "in_production"}


async def test_concurrent_cart_creation_yields_one_active_cart(world):
    factory, seed = world
    _, customer_id = await seed()

    async def make():
        async with factory() as s:
            cart = await orders_service.create_cart(s, customer_id)
            await s.commit()
            return cart.id

    ids = await asyncio.gather(*[make() for _ in range(10)])
    assert len(set(ids)) == 1
