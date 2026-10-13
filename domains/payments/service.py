"""Payment logic: charge once per order, refund with reason codes.

Money rules: the amount always comes from the order total (never the
client); one successful charge per order; refunds ledger every attempt and
cap at the captured total. defect/lost refunds expect a provider claim
(webhooks task); preference refunds settle as store cost.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.orders import service as orders_service
from domains.orders.models import Order, OrderStatus
from domains.payments import repository
from domains.payments.errors import (
    OrderNotPayableError,
    OverRefundError,
    PaymentNotFoundError,
    RefundNotAllowedError,
)
from domains.payments.models import Payment, PaymentStatus, RefundReason
from domains.payments.providers import PaymentProvider, TestProvider

_provider: PaymentProvider = TestProvider()


def set_provider(provider: PaymentProvider) -> None:
    """Swap the PSP (tests, future Flutterwave). Process-global by design."""
    global _provider
    _provider = provider


async def initiate(db: AsyncSession, customer_id: UUID, order_id: UUID, actor: str) -> Payment:
    result = await db.execute(
        select(Order).where(Order.id == order_id, Order.customer_id == customer_id)
    )
    order = result.scalar_one_or_none()
    if order is None:
        raise OrderNotPayableError(order_id, "missing")

    # Idempotent replay: an already-confirmed payment returns as-is, so
    # retries never double-charge.
    existing = await repository.get_payment_for_order(db, order_id)
    if existing is not None and existing.status == PaymentStatus.CONFIRMED:
        return existing
    if order.status != OrderStatus.PENDING_PAYMENT:
        raise OrderNotPayableError(order_id, order.status.value)

    payment = existing or Payment(
        order_id=order.id, amount_minor=order.total_minor, currency=order.currency
    )
    if existing is None:
        await repository.save(db, payment)

    charge = await _provider.charge(
        amount_minor=order.total_minor, currency=order.currency, reference=str(order.id)
    )
    if not charge.ok:
        await repository.record_transaction(
            db, payment, "charge", order.total_minor, "failed", raw=charge.raw
        )
        payment.status = PaymentStatus.FAILED
        await repository.save(db, payment)
        await orders_service.record_failure(db, order.id, actor)  # stays pending; explicit event
        return payment

    payment.status = PaymentStatus.CONFIRMED
    payment.provider = _provider.name
    payment.provider_ref = charge.provider_ref
    await repository.save(db, payment)
    await repository.record_transaction(
        db,
        payment,
        "charge",
        order.total_minor,
        "succeeded",
        provider_ref=charge.provider_ref,
        raw=charge.raw,
    )
    await orders_service.mark_paid(db, order.id, actor, order.total_minor)
    return payment


async def refund(
    db: AsyncSession,
    customer_id: UUID,
    payment_id: UUID,
    amount_minor: int,
    reason_raw: str,
    actor: str,
) -> Payment:
    payment = await repository.get_payment(db, payment_id)
    if payment is None:
        raise PaymentNotFoundError(payment_id)
    result = await db.execute(select(Order).where(Order.id == payment.order_id))
    order = result.scalar_one()
    if order.customer_id != customer_id:
        raise PaymentNotFoundError(payment_id)  # cross-owner: 404, no oracle
    if payment.status not in (PaymentStatus.CONFIRMED, PaymentStatus.PARTIALLY_REFUNDED):
        raise RefundNotAllowedError(payment_id, payment.status.value)

    reason = RefundReason(reason_raw)
    refunded = await repository.refunded_total(db, payment.id)
    if amount_minor > payment.amount_minor - refunded:
        raise OverRefundError(payment_id, amount_minor, refunded, payment.amount_minor)

    result = await _provider.refund(
        provider_ref=payment.provider_ref or "", amount_minor=amount_minor, reason=reason.value
    )
    if not result.ok:
        await repository.record_transaction(
            db, payment, "refund", amount_minor, "failed", reason=reason.value, raw=result.raw
        )
        return payment

    await repository.record_transaction(
        db,
        payment,
        "refund",
        amount_minor,
        "succeeded",
        reason=reason.value,
        provider_ref=result.provider_ref,
        raw=result.raw,
    )
    new_refunded = refunded + amount_minor
    payment.status = (
        PaymentStatus.REFUNDED
        if new_refunded >= payment.amount_minor
        else PaymentStatus.PARTIALLY_REFUNDED
    )
    await repository.save(db, payment)
    if payment.status == PaymentStatus.REFUNDED:
        await orders_service.mark_refunded(db, order.id, actor, amount_minor, reason.value)
    if reason in (RefundReason.DEFECT, RefundReason.LOST):
        # Recoverable cost: open the provider claim alongside the refund.
        await orders_service.open_provider_claim(
            db,
            order.id,
            reason.value,
            actor,
            evidence={"payment": str(payment.id), "amount_minor": amount_minor},
        )
    return payment


async def get_for_order(db: AsyncSession, customer_id: UUID, order_id: UUID) -> Payment:
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if order is None or order.customer_id != customer_id:
        raise PaymentNotFoundError(order_id)  # cross-owner: 404, no oracle
    payment = await repository.get_payment_for_order(db, order_id)
    if payment is None:
        raise PaymentNotFoundError(order_id)
    return payment


async def transactions(
    db: AsyncSession, customer_id: UUID, payment_id: UUID, page: int, page_size: int
):
    payment = await repository.get_payment(db, payment_id)
    if payment is None:
        raise PaymentNotFoundError(payment_id)
    result = await db.execute(select(Order).where(Order.id == payment.order_id))
    order = result.scalar_one()
    if order.customer_id != customer_id:
        raise PaymentNotFoundError(payment_id)
    txns = list(payment.transactions)
    total = len(txns)
    start = (page - 1) * page_size
    return txns[start : start + page_size], total


async def assert_paid(db: AsyncSession, order_id: UUID) -> Payment:
    """Fulfillment gate: raises unless a confirmed payment covers the order."""
    payment = await repository.get_payment_for_order(db, order_id)
    if payment is None or payment.status != PaymentStatus.CONFIRMED:
        raise OrderNotPayableError(order_id, payment.status.value if payment else "unpaid")
    return payment
