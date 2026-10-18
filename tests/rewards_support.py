"""Shared helpers for the rewards tests: customers, settled orders, promotions, mail."""

import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select

from domains.ops.models import TaskOutbox
from domains.orders.models import Order, OrderEvent, OrderEventKind, OrderItem, OrderStatus
from domains.payments.models import Payment, PaymentStatus, PaymentTransaction
from tests.support import register

A = "/api/v1/admin/promotions"
C = "/api/v1/customers"


def iso(days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def body(**over) -> dict:
    return {
        "name": "Reward",
        "title": "Thank you",
        "description": "A little something",
        "code": f"RW{uuid.uuid4().hex[:7]}".upper(),
        "audience": "loyalty",
        "kind": "percent",
        "percent_bp": 1500,
        "ends_at": iso(30),
        "qualification": {"match": "all", "rules": [{"type": "orders_count", "min": 2}]},
        **over,
    }


async def create(client, admin, **over):
    return await client.post(A, json=body(**over), headers=admin)


async def live(client, admin, **over) -> dict:
    made = await create(client, admin, **over)
    assert made.status_code == 201, made.text[:400]
    done = await client.post(f"{A}/{made.json()['id']}/activate", headers=admin)
    assert done.status_code == 200, done.text[:300]
    return done.json()


async def customer(client, *, marketing: bool = True) -> tuple[dict, UUID, str]:
    """(headers, id, email) of a new customer who may or may not accept promotional mail."""
    headers = await register(client)
    me = (await client.get(f"{C}/me", headers=headers)).json()
    if marketing:
        r = await client.patch(
            f"{C}/me/preferences", json={"marketing_emails": True}, headers=headers
        )
        assert r.status_code == 200, r.text[:300]
    return headers, UUID(me["id"]), me["email"]


async def settled_order(
    db,
    customer_id: UUID,
    *,
    usd: int = 5000,
    days_ago: float = 40,
    variant_id: UUID | None = None,
    sku: str = "S-1",
    status: OrderStatus = OrderStatus.FULFILLED,
    refunded: bool = False,
    currency: str = "USD",
) -> Order:
    """An order as the books leave it once it has been delivered `days_ago` days ago."""
    tag = uuid.uuid4().hex[:10]
    order = Order(
        order_number=f"P-{tag.upper()}",
        customer_id=customer_id,
        status=status,
        idempotency_key=tag,
        total_minor=usd,
        total_usd_minor=usd,
        currency=currency,
        provider="test",
        shipping_address={"country": "US"},
        price_breakdown={},
        items=[OrderItem(variant_id=variant_id, sku=sku, title="Item", quantity=1, unit_minor=usd)]
        if variant_id
        else [],
    )
    db.add(order)
    await db.flush()
    db.add(
        OrderEvent(
            order_id=order.id,
            kind=OrderEventKind.FULFILLED,
            actor="system:test",
            created_at=datetime.now(UTC) - timedelta(days=days_ago),
        )
    )
    if refunded:
        payment = Payment(
            order_id=order.id, amount_minor=usd, currency=currency, status=PaymentStatus.REFUNDED
        )
        db.add(payment)
        await db.flush()
        db.add(
            PaymentTransaction(
                payment_id=payment.id, kind="refund", amount_minor=usd, status="succeeded"
            )
        )
    await db.flush()
    return order


PROMOTIONAL = ("promotion_", "reward_", "egg_")


async def mails(db, to_email: str | None = None) -> list[dict]:
    """The promotional emails queued (not the sign-up mail every customer also gets)."""
    rows = (
        await db.execute(select(TaskOutbox).where(TaskOutbox.task_name == "notify.send_email"))
    ).scalars()
    found = [r.payload for r in rows if r.payload["template"].startswith(PROMOTIONAL)]
    return found if to_email is None else [m for m in found if m["to_email"] == to_email]
