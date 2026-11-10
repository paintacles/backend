"""One reminder for an admin-created order its buyer has not paid.

The owner makes the order and the buyer pays it from their own account, so an order can sit
unpaid. After BULK_PAYMENT_REMINDER_DAYS the buyer gets one email with the same pay link. It is the
money trail for an order we made for them, not marketing, so it does not depend on their email
choices. There is only ever one: `bulk_meta["payment_reminded_at"]` is set when it is queued, and an
order whose buyer cannot be mailed is still marked, so it does not use up the batch again.

An order with a payment in progress is left alone (the buyer is already paying), and so is one
that was paid or cancelled in the meantime.
"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import bulk_payment_reminder_days
from domains.orders import bulk, service
from domains.orders import repository as orders_repo
from domains.orders.models import Order, OrderStatus
from domains.payments.models import Payment, PaymentStatus

BATCH = 100


async def run(db: AsyncSession, now: datetime, limit: int = BATCH) -> dict:
    """Queue the reminder for each unpaid admin-created order that is due. Safe to run twice."""
    from workers import dispatch

    waiting_since = now - timedelta(days=bulk_payment_reminder_days())
    in_the_way = (
        select(Payment.id)
        .where(Payment.order_id == Order.id, Payment.status != PaymentStatus.FAILED)
        .exists()
    )
    due = (
        (
            await db.execute(
                select(Order.id)
                .where(
                    Order.bulk_meta.is_not(None),
                    Order.bulk_meta["payment_reminded_at"].as_string().is_(None),
                    Order.status == OrderStatus.PENDING_PAYMENT,
                    Order.created_at <= waiting_since,
                    ~in_the_way,
                )
                .order_by(Order.created_at, Order.id)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    sent = skipped = 0
    for order_id in due:
        # Claimed under the row lock and re-checked, so a payment or a second sweep that got
        # there first wins and nobody is reminded about an order that was just paid.
        order = (
            await db.execute(
                select(Order).where(Order.id == order_id).with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if (
            order is None
            or order.status != OrderStatus.PENDING_PAYMENT
            or (order.bulk_meta or {}).get("payment_reminded_at")
        ):
            skipped += 1
            continue
        order.bulk_meta = {**(order.bulk_meta or {}), "payment_reminded_at": now.isoformat()}
        await orders_repo.save(db, order)
        contact = await service.customer_contact(db, order.customer_id)
        if contact is None:
            skipped += 1
            continue
        queued = await dispatch.enqueue_bulk_payment_reminder(
            db,
            order_id=order.id,
            order_number=order.order_number,
            total_minor=order.total_minor,
            currency=order.currency,
            to_email=contact[0],
            to_name=contact[1],
            link=bulk.order_pay_url(order.id),
        )
        sent += 1 if queued else 0
        skipped += 0 if queued else 1
    return {"reminders": sent, "skipped": skipped}
