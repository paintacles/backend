"""Payment data access. Ledger writes are append-only, always flushed."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from domains.payments.models import Payment, PaymentTransaction


async def save(db: AsyncSession, *instances: object) -> None:
    db.add_all(instances)
    await db.flush()
    for instance in instances:
        await db.refresh(instance)


async def get_payment(db: AsyncSession, payment_id: UUID) -> Payment | None:
    result = await db.execute(
        select(Payment).options(selectinload(Payment.transactions)).where(Payment.id == payment_id)
    )
    return result.scalar_one_or_none()


async def get_payment_for_order(db: AsyncSession, order_id: UUID) -> Payment | None:
    result = await db.execute(select(Payment).where(Payment.order_id == order_id))
    return result.scalar_one_or_none()


async def refunded_total(db: AsyncSession, payment_id: UUID) -> int:
    total = await db.scalar(
        select(func.coalesce(func.sum(PaymentTransaction.amount_minor), 0)).where(
            PaymentTransaction.payment_id == payment_id,
            PaymentTransaction.kind == "refund",
            PaymentTransaction.status == "succeeded",
        )
    )
    return total or 0


async def record_transaction(
    db: AsyncSession,
    payment: Payment,
    kind: str,
    amount_minor: int,
    status: str,
    reason: str | None = None,
    provider_ref: str | None = None,
    raw: dict | None = None,
) -> PaymentTransaction:
    txn = PaymentTransaction(
        payment_id=payment.id,
        kind=kind,
        amount_minor=amount_minor,
        status=status,
        reason=reason,
        provider_ref=provider_ref,
        raw=raw or {},
    )
    db.add(txn)
    await db.flush()
    return txn
