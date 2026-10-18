"""Seeding for the recommendation tests: customers and paid orders written straight to the
database, so a test controls exactly which products were bought together and when."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from domains.catalog.models import Product, ProductStatus
from domains.customers.models import Customer
from domains.orders.models import (
    Order,
    OrderEvent,
    OrderEventKind,
    OrderItem,
    OrderStatus,
)
from domains.payments.models import Payment, PaymentStatus, RefundRequest, RefundRequestStatus
from tests.search_support import product, variant

P = "/api/v1/catalog"
NOW = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)


async def make_customer(db) -> Customer:
    made = Customer(
        email=f"c-{uuid.uuid4().hex[:8]}@example.com", password_hash="x", phone="+14155550100"
    )
    db.add(made)
    await db.flush()
    return made


async def make_product(db, title=None, **kwargs) -> Product:
    return await product(db, title or f"zq{uuid.uuid4().hex[:10]}", **kwargs)


async def make_products(db, count: int) -> list[Product]:
    return [await make_product(db) for _ in range(count)]


async def paid_order(
    db,
    customer,
    products,
    *,
    paid_at: datetime,
    status=OrderStatus.PAID,
    quantity=1,
    paid_events=1,
) -> Order:
    order = Order(
        order_number=f"P-{uuid.uuid4().hex[:8].upper()}",
        customer_id=customer.id,
        status=status,
        idempotency_key=uuid.uuid4().hex,
        total_minor=1000,
        currency="USD",
        provider="test",
        shipping_address={},
        price_breakdown={},
        created_at=paid_at - timedelta(minutes=5),
    )
    db.add(order)
    await db.flush()
    for each in products:
        first = each.variants[0]
        db.add(
            OrderItem(
                order_id=order.id,
                variant_id=first.id,
                sku=first.sku,
                title=each.title,
                quantity=quantity,
                unit_minor=first.price_minor,
            )
        )
    for _ in range(paid_events):
        db.add(
            OrderEvent(
                order_id=order.id, kind=OrderEventKind.PAID, actor="test", created_at=paid_at
            )
        )
    await db.flush()
    return order


async def refund(
    db,
    order,
    amount: int,
    reason: str = "defect",
    *,
    decided_at: datetime,
    status: RefundRequestStatus = RefundRequestStatus.APPROVED,
) -> RefundRequest:
    """A refund request on this order, decided at `decided_at` (open requests have no
    decision time). Written straight to the database."""
    payment = (
        await db.execute(select(Payment).where(Payment.order_id == order.id))
    ).scalar_one_or_none()
    if payment is None:
        payment = Payment(
            order_id=order.id, amount_minor=order.total_minor, status=PaymentStatus.CONFIRMED
        )
        db.add(payment)
        await db.flush()
    made = RefundRequest(
        payment_id=payment.id,
        amount_minor=amount,
        reason=reason,
        status=status,
        requested_by="test",
        decided_by="test" if status != RefundRequestStatus.REQUESTED else None,
        decided_at=decided_at if status != RefundRequestStatus.REQUESTED else None,
    )
    db.add(made)
    await db.flush()
    return made


async def together(db, customer, first, second, times, *, paid_at: datetime, third=None):
    """`times` separate paid orders each holding these products."""
    group = [first, second] + ([third] if third else [])
    return [await paid_order(db, customer, group, paid_at=paid_at) for _ in range(times)]


__all__ = [
    "NOW",
    "P",
    "ProductStatus",
    "make_customer",
    "make_product",
    "paid_order",
    "refund",
    "together",
    "variant",
]
