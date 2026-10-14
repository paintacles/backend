"""Payment data access. Ledger writes are append-only, always flushed."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from domains.payments.models import (
    Payment,
    PaymentTransaction,
    RefundRequest,
    RefundRequestStatus,
)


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


async def get_payment_for_order(
    db: AsyncSession, order_id: UUID, lock: bool = False
) -> Payment | None:
    stmt = (
        select(Payment)
        .options(selectinload(Payment.transactions))
        .where(Payment.order_id == order_id)
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(stmt)).scalar_one_or_none()


async def lock_payment(db: AsyncSession, payment_id: UUID) -> Payment | None:
    """Row-lock the payment and re-read it (and its ledger) from the database.

    Every state-changing path (initiate, authorize, webhook, sweep, refund)
    funnels through this lock, so a webhook and a sweep racing on one payment
    serialize and the second sees the first's result.
    """
    stmt = (
        select(Payment)
        .options(selectinload(Payment.transactions))
        .where(Payment.id == payment_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def get_txn_by_reference(db: AsyncSession, reference: str) -> PaymentTransaction | None:
    result = await db.execute(
        select(PaymentTransaction).where(PaymentTransaction.reference == reference)
    )
    return result.scalar_one_or_none()


async def get_txn_by_provider_ref(
    db: AsyncSession, kind: str, provider_ref: str
) -> PaymentTransaction | None:
    result = await db.execute(
        select(PaymentTransaction)
        .where(PaymentTransaction.kind == kind, PaymentTransaction.provider_ref == provider_ref)
        .order_by(PaymentTransaction.created_at, PaymentTransaction.id)
        .limit(1)
    )
    return result.scalar_one_or_none()


REFUND_COMMITTED = ("initiated", "pending", "succeeded")


async def refunded_total(
    db: AsyncSession, payment_id: UUID, statuses: Sequence[str] = ("succeeded",)
) -> int:
    """Sum of refund amounts in the given statuses. The over-refund cap uses
    REFUND_COMMITTED so an in-flight refund already reserves its amount."""
    total = await db.scalar(
        select(func.coalesce(func.sum(PaymentTransaction.amount_minor), 0)).where(
            PaymentTransaction.payment_id == payment_id,
            PaymentTransaction.kind == "refund",
            PaymentTransaction.status.in_(tuple(statuses)),
        )
    )
    return total or 0


async def stale_charge_ids(
    db: AsyncSession, statuses: Sequence[str], older_than: datetime, limit: int
) -> list[UUID]:
    """Ids of unsettled charge attempts older than the cutoff, oldest first.

    Deliberately UNLOCKED and primitive: the sweep locks per item, order row first
    (SKIP LOCKED), so it can never hold a ledger-row lock while waiting on an order
    or payment lock held by a webhook (that inversion deadlocked in testing).
    """
    result = await db.execute(
        select(PaymentTransaction.id)
        .where(
            PaymentTransaction.kind == "charge",
            PaymentTransaction.status.in_(tuple(statuses)),
            PaymentTransaction.created_at < older_than,
        )
        .order_by(PaymentTransaction.created_at, PaymentTransaction.id)
        .limit(limit)
    )
    return list(result.scalars())


async def open_refund_ids(db: AsyncSession, older_than: datetime, limit: int) -> list[UUID]:
    result = await db.execute(
        select(PaymentTransaction.id)
        .where(
            PaymentTransaction.kind == "refund",
            PaymentTransaction.status.in_(("initiated", "pending")),
            PaymentTransaction.created_at < older_than,
        )
        .order_by(PaymentTransaction.created_at, PaymentTransaction.id)
        .limit(limit)
    )
    return list(result.scalars())


async def payment_id_for_txn(db: AsyncSession, txn_id: UUID) -> UUID | None:
    return await db.scalar(
        select(PaymentTransaction.payment_id).where(PaymentTransaction.id == txn_id)
    )


async def confirmed_order_ids_without_invoice(
    db: AsyncSession, limit: int, since: datetime
) -> list[UUID]:
    """Confirmed payments missing an invoice, recent only: old pre-billing orders are
    deliberately excluded so the backfill never emails stale receipts."""
    from domains.billing.models import Invoice
    from domains.payments.models import PaymentStatus

    result = await db.execute(
        select(Payment.order_id)
        .outerjoin(Invoice, Invoice.order_id == Payment.order_id)
        .where(
            Invoice.id.is_(None),
            Payment.status == PaymentStatus.CONFIRMED,
            Payment.updated_at >= since,
        )
        .order_by(Payment.updated_at, Payment.id)
        .limit(limit)
    )
    return list(result.scalars())


async def record_transaction(
    db: AsyncSession,
    payment: Payment,
    kind: str,
    amount_minor: int,
    status: str,
    reason: str | None = None,
    provider_ref: str | None = None,
    raw: dict | None = None,
    reference: str | None = None,
) -> PaymentTransaction:
    txn = PaymentTransaction(
        payment_id=payment.id,
        kind=kind,
        amount_minor=amount_minor,
        status=status,
        reason=reason,
        provider_ref=provider_ref,
        reference=reference,
        raw=raw or {},
    )
    db.add(txn)
    await db.flush()
    return txn


# -- refund requests ---------------------------------------------------------------


async def get_refund_request(
    db: AsyncSession, request_id: UUID, lock: bool = False
) -> RefundRequest | None:
    stmt = select(RefundRequest).where(RefundRequest.id == request_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(stmt)).scalar_one_or_none()


async def open_request_totals(db: AsyncSession, payment_id: UUID) -> tuple[int, int]:
    """(sum of amounts, count) of requests still awaiting a decision."""
    row = (
        await db.execute(
            select(func.coalesce(func.sum(RefundRequest.amount_minor), 0), func.count()).where(
                RefundRequest.payment_id == payment_id,
                RefundRequest.status == RefundRequestStatus.REQUESTED,
            )
        )
    ).one()
    return int(row[0]), int(row[1])


async def list_refund_requests(
    db: AsyncSession, payment_id: UUID, limit: int, offset: int
) -> tuple[list[RefundRequest], int]:
    where = (RefundRequest.payment_id == payment_id,)
    total = await db.scalar(select(func.count()).select_from(RefundRequest).where(*where)) or 0
    rows = await db.execute(
        select(RefundRequest)
        .where(*where)
        .order_by(RefundRequest.created_at.desc(), RefundRequest.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows.scalars()), total


async def list_refund_requests_admin(
    db: AsyncSession, status: RefundRequestStatus | None, limit: int, offset: int
) -> tuple[list[tuple[RefundRequest, UUID, str]], int]:
    """(request, order_id, payment status) rows, oldest first so the queue is worked in order."""
    where = (RefundRequest.status == status,) if status is not None else ()
    total = await db.scalar(select(func.count()).select_from(RefundRequest).where(*where)) or 0
    rows = await db.execute(
        select(RefundRequest, Payment.order_id, Payment.status)
        .join(Payment, Payment.id == RefundRequest.payment_id)
        .where(*where)
        .order_by(RefundRequest.created_at, RefundRequest.id)
        .limit(limit)
        .offset(offset)
    )
    return [(r, oid, st.value) for r, oid, st in rows.all()], total
