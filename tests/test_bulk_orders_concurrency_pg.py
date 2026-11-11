"""Two owners recording an offline payment for one order at the same moment, on a real row lock
(SQLite ignores FOR UPDATE).

Runs only against Postgres (PAINT_TEST_DB_URL=postgresql+asyncpg://...). These tests commit for
real from separate sessions and remove their own rows.
"""

import asyncio
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.totp import new_secret
from domains.admin.models import ACTIVE, Admin, AdminAuditLog
from domains.billing.models import Invoice
from domains.customers.models import Customer
from domains.ops.models import DeadLetter, TaskOutbox
from domains.orders.models import Order, OrderStatus
from domains.payments import service as payments_service
from domains.payments.errors import OfflinePaymentNotAllowedError
from domains.payments.models import Payment, PaymentTransaction

URL = os.environ.get("PAINT_TEST_DB_URL", "")

pytestmark = pytest.mark.skipif(
    not URL.startswith("postgresql"), reason="needs Postgres (row locks)"
)


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    made: dict[str, list] = {"orders": [], "customers": [], "admins": []}

    async def seed() -> tuple[uuid.UUID, list[uuid.UUID]]:
        tag = uuid.uuid4().hex[:10]
        async with factory() as s:
            customer = Customer(
                email=f"offline-{tag}@example.com", password_hash="x", phone="+14155550100"
            )
            owners = [
                Admin(
                    email=f"owner-{tag}-{i}@example.com",
                    name="Owner",
                    password_hash="unused",
                    role="owner",
                    status=ACTIVE,
                    totp_secret=new_secret(),
                )
                for i in range(2)
            ]
            s.add(customer)
            s.add_all(owners)
            await s.flush()
            order = Order(
                order_number=f"P-{tag.upper()}",
                customer_id=customer.id,
                status=OrderStatus.PENDING_PAYMENT,
                idempotency_key=tag,
                total_minor=52424,
                currency="USD",
                provider="printify",
                shipping_address={"first_name": "A", "last_name": "B", "country": "US"},
                price_breakdown={},
                kind="bulk",
                bulk_meta={"created_by": "admin:test"},
            )
            s.add(order)
            await s.commit()
            made["orders"].append(order.id)
            made["customers"].append(customer.id)
            made["admins"] += [o.id for o in owners]
            return order.id, [o.id for o in owners]

    yield factory, seed

    async with factory() as s:
        orders = made["orders"]
        await s.execute(delete(Invoice).where(Invoice.order_id.in_(orders)))
        await s.execute(delete(Payment).where(Payment.order_id.in_(orders)))
        await s.execute(delete(Order).where(Order.id.in_(orders)))
        await s.execute(delete(AdminAuditLog).where(AdminAuditLog.admin_id.in_(made["admins"])))
        await s.execute(delete(Admin).where(Admin.id.in_(made["admins"])))
        await s.execute(delete(Customer).where(Customer.id.in_(made["customers"])))
        await s.execute(delete(TaskOutbox))
        await s.execute(delete(DeadLetter))
        await s.commit()
    await engine.dispose()


async def _record(factory, order_id, admin_id, reference):
    async with factory() as s:
        admin = await s.get(Admin, admin_id)
        try:
            await payments_service.record_offline_payment(
                s,
                admin,
                order_id,
                "bank_transfer",
                reference,
                "Transfer arrived in the account",
                True,
            )
        except OfflinePaymentNotAllowedError:
            await s.rollback()
            return "refused"
        await s.commit()
        return "recorded"


async def test_two_simultaneous_offline_payments_make_one_payment_and_one_paid_transition(world):
    factory, seed = world
    order_id, (first, second) = await seed()
    outcomes = await asyncio.gather(
        _record(factory, order_id, first, "TRF-AAA"), _record(factory, order_id, second, "TRF-BBB")
    )
    assert sorted(outcomes) == ["recorded", "refused"]
    async with factory() as s:
        payments = (
            (await s.execute(select(Payment).where(Payment.order_id == order_id))).scalars().all()
        )
        assert len(payments) == 1 and payments[0].provider == "offline"
        assert (
            await s.scalar(
                select(func.count())
                .select_from(PaymentTransaction)
                .where(PaymentTransaction.payment_id == payments[0].id)
            )
            == 1
        )
        order = (await s.execute(select(Order).where(Order.id == order_id))).scalar_one()
        assert order.status == OrderStatus.PAID
        rows = (
            (
                await s.execute(
                    select(TaskOutbox).where(TaskOutbox.task_name == "fulfillment.release_order")
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 1
