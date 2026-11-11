"""Payment logic: durable intent, one confirm path, asynchronous refunds.

Money rules (principles 4, 9, 24):
- The amount always comes from the order total, never the client.
- Every charge attempt is written as an `initiated` ledger row and COMMITTED
  before the provider is called, so a crash or timeout leaves a reconcilable
  record. The reference is "{payment.id}-{attempt}" and is the idempotency anchor.
- `mark_paid` is reachable from exactly two places. `_confirm` runs only after an
  authoritative provider read (`fetch_charge`) agrees on status, amount, currency and
  reference. The webhook, the 3DS return and the reconcile sweep all funnel into
  `apply_charge_event`, under one row lock, so they cannot diverge or double-confirm.
  `record_offline_payment` is the deliberate second path: an owner attests that money
  arrived outside the card processor (a bank transfer, cash). It needs a reason and explicit
  confirmation, writes a CONFIRMED payment with provider `offline`, and leaves an audit row.
- Refunds are asynchronous: they reserve their amount (cap counts initiated,
  pending and succeeded), and the payment/order/credit note only change when
  the provider reports success.
- A provider failure with an unknown outcome never marks a payment failed; it
  surfaces as 503 and the sweep resolves it by reference lookup.
- A refund on an offline payment calls no provider: approving it leaves the refund
  transaction `pending` with `raw.manual`, and tells the owner to send the money. Only
  `confirm_manual_refund` settles it.
- One deliberate exception to "only an admin approves a refund": cancelling a paid order
  before it goes to print refunds it in full automatically (auto_refund_for_cancellation).
  The customer's cancel is the intent; it runs on the same durable-intent path as an admin
  refund and is reachable only from orders.cancel, under the order row lock.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import SUPPORTED_CURRENCIES
from core.logging import get_logger
from domains.admin import audit
from domains.admin.errors import UnconfirmedError
from domains.admin.models import Admin
from domains.billing import service as billing_service
from domains.billing.errors import InvoiceMismatchError
from domains.customers import repository as customers_repo
from domains.ops import service as ops_service
from domains.orders import service as orders_service
from domains.orders.errors import IllegalOrderTransitionError, UnsupportedCurrencyError
from domains.orders.models import Order, OrderStatus
from domains.payments import registry, repository
from domains.payments.errors import (
    AuthorizationMismatchError,
    AuthorizationRejectedError,
    ChargeCheckUnavailableError,
    ChargeNotRefundableError,
    ManualRefundNotPendingError,
    OfflinePaymentNotAllowedError,
    OfflineReferenceReusedError,
    OrderNotPayableError,
    OverRefundError,
    PaymentInProgressError,
    PaymentNotAwaitingActionError,
    PaymentNotFoundError,
    PaymentProviderUnavailableError,
    PaymentReviewNotFoundError,
    PaymentReviewNotOpenError,
    PaymentUnderReviewError,
    RefundNotAllowedError,
    RefundNotConfirmedError,
    RefundNotFoundError,
    RefundRequestNotFoundError,
    RefundRequestNotOpenError,
    ReviewRefundUnsupportedError,
    TooManyAttemptsError,
    TooManyRefundRequestsError,
)
from domains.payments.models import (
    OFFLINE_REF_PREFIX,
    Payment,
    PaymentReview,
    PaymentReviewKind,
    PaymentReviewStatus,
    PaymentStatus,
    PaymentTransaction,
    RefundReason,
    RefundRequest,
    RefundRequestStatus,
)
from domains.payments.providers import (
    Authorization,
    CardDetails,
    ChargeCustomer,
    ChargeRequest,
    ChargeResult,
    ChargeSnapshot,
    PaymentProvider,
    RefundResult,
    RefundSnapshot,
)
from domains.promotions import service as promotions_service
from shared.money import format_money
from shared.providers import ProviderError, ProviderNotFound, ProviderRequestRejected

log = get_logger("paintacles.payments")

MAX_ATTEMPTS = 5  # charge attempts per order
MAX_AUTH_STEPS = 6  # PIN/OTP/AVS submissions per attempt

# Reconcile thresholds (see reconcile()).
STALE_INITIATED = timedelta(minutes=2)  # the originating request is certainly dead
ABANDON_INITIATED = timedelta(minutes=10)  # provider has no record: the attempt never happened
STALE_OPEN = timedelta(minutes=15)  # pending / requires_action: ask the provider
EXPIRE_ACTION = timedelta(hours=24)  # customer never completed 3DS/PIN/OTP
STALE_REFUND = timedelta(minutes=2)
INVOICE_BACKFILL_WINDOW = timedelta(days=7)  # never email receipts for old orders
RECONCILE_BATCH = 50

# next_action.type -> authorization type the customer must submit
_ACTION_TO_AUTH = {
    "requires_pin": "pin",
    "requires_otp": "otp",
    "requires_additional_fields": "avs",
}
_PAID_STATES = (
    PaymentStatus.CONFIRMED,
    PaymentStatus.PARTIALLY_REFUNDED,
    PaymentStatus.REFUNDED,
)
_SETTLED = ("succeeded", "failed", "mismatch", "duplicate")

# Money received outside the card processor, recorded by an owner. A payment with this provider
# never reaches the card provider: not to charge, not to look up, not to refund.
OFFLINE_PROVIDER = "offline"


# -- plumbing -----------------------------------------------------------------------


def _provider() -> PaymentProvider:
    return registry.get_provider()


def set_provider(provider: PaymentProvider | None) -> None:
    """Swap the PSP process-wide (tests, ops tooling)."""
    registry.set_provider(provider)


def _reference(payment: Payment) -> str:
    return f"{payment.id}-{payment.attempt}"


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def _alert(db: AsyncSession, kind: str, key: str, detail: str, payload: dict) -> None:
    """Operator-visible record (dead letter, upserted by kind+key). Never silent."""
    log.error("payments alert kind=%s key=%s: %s", kind, key, detail)
    await ops_service.record_failure(db, f"payments.{kind}", key, detail, payload)


async def _lock_order(db: AsyncSession, order_id: UUID, skip_locked: bool = False) -> Order | None:
    stmt = (
        select(Order)
        .where(Order.id == order_id)
        .with_for_update(skip_locked=skip_locked)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def _lock_payment(
    db: AsyncSession, payment_id: UUID, skip_locked: bool = False
) -> Payment | None:
    """Lock the payment's ORDER row, then the payment (and re-read its ledger).

    One global lock order everywhere (order, payment, ledger rows) is what keeps
    initiate, authorize, webhooks, refunds and the sweep from deadlocking: the sweep
    deadlocked against a webhook until every path took the order row first.
    skip_locked=True returns None instead of waiting (the sweep skips busy orders).
    """
    order_id = await db.scalar(select(Payment.order_id).where(Payment.id == payment_id))
    if order_id is None:
        return None
    if await _lock_order(db, order_id, skip_locked) is None:
        return None
    return await repository.lock_payment(db, payment_id)


def _txn_by_id(payment: Payment, txn_id: UUID) -> PaymentTransaction:
    return next(t for t in payment.transactions if t.id == txn_id)


def _with_raw(txn: PaymentTransaction, **extra: object) -> None:
    txn.raw = {**(txn.raw or {}), **extra}  # reassign so the JSONB change is tracked


async def _owned_payment(db: AsyncSession, customer_id: UUID, payment_id: UUID) -> Payment:
    """Lock + ownership check. Cross-owner reads as not-found (no oracle)."""
    payment = await _lock_payment(db, payment_id)
    if payment is None:
        raise PaymentNotFoundError(payment_id)
    order = (await db.execute(select(Order).where(Order.id == payment.order_id))).scalar_one()
    if order.customer_id != customer_id:
        raise PaymentNotFoundError(payment_id)
    return payment


# -- charging ---------------------------------------------------------------------------


async def initiate(
    db: AsyncSession,
    customer_id: UUID,
    order_id: UUID,
    actor: str,
    *,
    card: CardDetails | None = None,
    saved_card_id: UUID | None = None,
    save_card: bool = False,
) -> Payment:
    """Start (or replay) a charge attempt for an order the caller owns."""
    order = await _lock_order(db, order_id)
    if order is None or order.customer_id != customer_id:
        raise OrderNotPayableError(order_id, "missing")  # cross-owner: same as missing
    if order.currency not in SUPPORTED_CURRENCIES:
        raise UnsupportedCurrencyError(order.currency)
    provider = _provider()

    payment = await repository.get_payment_for_order(db, order.id, lock=True)
    if payment is not None:
        # Idempotent replays return the payment as is: no second charge, ever.
        if payment.status == PaymentStatus.CONFIRMED:
            return payment
        if payment.status in (PaymentStatus.PENDING, PaymentStatus.REQUIRES_ACTION):
            current = await repository.get_txn_by_reference(db, _reference(payment))
            if current is not None and current.status == "mismatch":
                raise PaymentUnderReviewError(payment.id)
        if payment.status == PaymentStatus.REQUIRES_ACTION:
            return payment
        if payment.status == PaymentStatus.PENDING:
            current = await repository.get_txn_by_reference(db, _reference(payment))
            if current is not None and current.status == "mismatch":
                raise PaymentUnderReviewError(payment.id)
            if current is not None and current.status == "initiated":
                raise PaymentInProgressError(payment.id)
            if current is not None and current.status == "pending":
                return payment
    if order.status != OrderStatus.PENDING_PAYMENT:
        raise OrderNotPayableError(order.id, order.status.value)
    # An order that sat unpaid gave its promotion place back: take it again before charging the
    # discounted price, or refuse (PromotionHoldLapsedError) so no one is charged a price we
    # cannot honour.
    await promotions_service.reclaim_for_order(db, order.id, customer_id)

    # Resolve the instrument before mutating anything (a bad card id changes nothing).
    payment_method_id: str | None = None
    if saved_card_id is not None:
        saved = await billing_service.get_usable_card(db, customer_id, saved_card_id, provider.name)
        payment_method_id = saved.provider_payment_method_id
    customer = await customers_repo.get_customer(db, customer_id)
    if customer is None:  # unreachable (FK), but fail closed
        raise OrderNotPayableError(order.id, "missing")
    # Read now: after the intent commit no DB connection is held across the provider call.
    provider_customer_id = await billing_service.get_provider_customer_id(
        db, customer_id, provider.name
    )

    if payment is None:
        payment = Payment(
            order_id=order.id,
            amount_minor=order.total_minor,
            currency=order.currency,
            provider=provider.name,
        )
    elif payment.status == PaymentStatus.FAILED:
        if payment.attempt >= MAX_ATTEMPTS:
            raise TooManyAttemptsError(payment.id, MAX_ATTEMPTS)
        payment.attempt += 1
    payment.status = PaymentStatus.PENDING
    payment.provider = provider.name
    payment.failure_code = None
    payment.next_action = None
    await repository.save(db, payment)

    reference = _reference(payment)
    txn = PaymentTransaction(
        payment_id=payment.id,
        kind="charge",
        amount_minor=payment.amount_minor,
        status="initiated",
        reference=reference,
        raw={"intent": {"save_card": bool(save_card and card is not None)}},
    )
    db.add(txn)
    await db.flush()
    await db.commit()  # durable intent BEFORE the provider is called

    request = ChargeRequest(
        amount_minor=payment.amount_minor,
        currency=payment.currency,
        reference=reference,
        customer=ChargeCustomer(
            ref=str(customer_id),
            email=customer.email,
            first_name=customer.first_name,
            last_name=customer.last_name,
            provider_customer_id=provider_customer_id,
        ),
        card=card,
        payment_method_id=payment_method_id,
    )
    try:
        result = await provider.charge(request=request)
    except ProviderRequestRejected as exc:
        if exc.status_code == 409:  # idempotency conflict: a charge may exist. Unknown outcome.
            raise PaymentProviderUnavailableError(payment.id) from None
        log.warning("charge rejected payment=%s code=%s", payment.id, exc.code or exc.status_code)
        result = ChargeResult(status="failed", failure="rejected")
    except ProviderError as exc:
        log.warning("charge outcome unknown payment=%s: %s", payment.id, type(exc).__name__)
        raise PaymentProviderUnavailableError(payment.id) from None
    return await _record_charge_result(db, payment.id, txn.id, result, provider, customer_id, actor)


async def _record_charge_result(
    db: AsyncSession,
    payment_id: UUID,
    txn_id: UUID,
    result: ChargeResult,
    provider: PaymentProvider,
    customer_id: UUID,
    actor: str,
) -> Payment:
    payment = await _lock_payment(db, payment_id)
    assert payment is not None  # we created it
    txn = _txn_by_id(payment, txn_id)

    if result.provider_customer_id:
        try:
            await billing_service.ensure_provider_customer(
                db, customer_id, provider.name, result.provider_customer_id
            )
        except ValueError:
            await _alert(
                db,
                "customer_mapping_conflict",
                str(customer_id),
                "provider returned a different customer id than the stored mapping",
                {"payment_id": str(payment.id)},
            )
    if txn.status in _SETTLED:  # a webhook or the sweep already settled this attempt
        if txn.status == "succeeded" and result.payment_method is not None:
            # The webhook confirmed before this response was recorded, so the card token
            # was not in the ledger at confirm time: honour the opt-in now.
            await _save_card_if_requested(
                db,
                customer_id,
                payment.provider,
                (txn.raw or {}).get("intent") or {},
                result.payment_method.model_dump(),
            )
        return payment

    extra: dict = {"provider": result.raw}
    if result.payment_method is not None:
        extra["payment_method"] = result.payment_method.model_dump()
    _with_raw(txn, **extra)
    if result.provider_ref:
        txn.provider_ref = result.provider_ref

    if result.status == "succeeded":
        try:
            snapshot = await provider.fetch_charge(charge_id=result.provider_ref or "")
        except ProviderError:
            # Charged but unconfirmed: keep it open; the sweep confirms (never lose a paid order).
            txn.status = "pending"
            await db.flush()
            log.warning("charge succeeded but confirm read failed payment=%s", payment.id)
            return payment
        return await _settle_from_snapshot(db, payment, snapshot, actor)
    if result.status == "requires_action":
        txn.status = "requires_action"
        payment.status = PaymentStatus.REQUIRES_ACTION
        payment.next_action = result.next_action
    elif result.status == "pending":
        txn.status = "pending"
    else:
        await _fail_attempt(db, payment, txn, result.failure or "declined", actor)
    await repository.save(db, payment, txn)
    return payment


async def continue_authorization(
    db: AsyncSession,
    customer_id: UUID,
    payment_id: UUID,
    authorization: Authorization,
    actor: str,
) -> Payment:
    """Submit PIN / OTP / AVS for a payment in requires_action.

    The payment row lock is held across the provider call: a double submit
    (or the webhook) waits instead of racing."""
    payment = await _owned_payment(db, customer_id, payment_id)
    if payment.status != PaymentStatus.REQUIRES_ACTION:
        raise PaymentNotAwaitingActionError(payment.id, payment.status.value)
    expected = _ACTION_TO_AUTH.get((payment.next_action or {}).get("type", ""))
    if expected != authorization.type:
        raise AuthorizationMismatchError(payment.id, expected)
    txn = await repository.get_txn_by_reference(db, _reference(payment))
    if txn is None or txn.status != "requires_action" or not txn.provider_ref:
        raise PaymentNotAwaitingActionError(payment.id, payment.status.value)
    steps = int((txn.raw or {}).get("auth_steps", 0))
    if steps >= MAX_AUTH_STEPS:
        raise TooManyAttemptsError(payment.id, MAX_AUTH_STEPS)
    _with_raw(txn, auth_steps=steps + 1)
    await db.flush()

    provider = _provider()
    try:
        result = await provider.continue_charge(
            charge_id=txn.provider_ref,
            reference=txn.reference or "",
            step=authorization.type,
            currency=payment.currency,
            authorization=authorization,
        )
    except ProviderRequestRejected as exc:
        raise AuthorizationRejectedError(payment.id, exc.code) from None
    except ProviderError as exc:
        log.warning("authorize outcome unknown payment=%s: %s", payment.id, type(exc).__name__)
        raise PaymentProviderUnavailableError(payment.id) from None
    return await _record_charge_result(db, payment.id, txn.id, result, provider, customer_id, actor)


# -- the single confirm path -------------------------------------------------------------


async def apply_charge_event(
    db: AsyncSession,
    *,
    provider_ref: str | None = None,
    reference: str | None = None,
    actor: str,
    single_attempt: bool = False,
) -> Payment | None:
    """Resolve a charge from the PSP's authoritative state.

    Called by the webhook, the reconcile sweep, and (indirectly) the checkout
    path. Idempotent: an already-confirmed payment is a no-op. Provider errors
    propagate so the caller can decide (webhook: 500 so the PSP retries;
    sweep: dead letter). Returns None for events we have no record of.
    """
    txn = None
    if reference:
        txn = await repository.get_txn_by_reference(db, reference)
    if txn is None and provider_ref:
        txn = await repository.get_txn_by_provider_ref(db, "charge", provider_ref)
    if txn is None:
        return None
    payment = await _lock_payment(db, txn.payment_id)
    assert payment is not None
    provider = _provider()
    charge_id = provider_ref or txn.provider_ref
    if payment.status in _PAID_STATES:
        await _check_duplicate(
            db, payment, _txn_by_id(payment, txn.id), charge_id, actor, single_attempt
        )
        return payment
    if charge_id:
        snapshot = await provider.fetch_charge(charge_id=charge_id, single_attempt=single_attempt)
    else:
        found = await provider.find_charge_by_reference(
            reference=txn.reference or "", single_attempt=single_attempt
        )
        if found is None:
            return payment  # the provider has no charge (yet): sweep ages it out
        snapshot = found
    return await _settle_from_snapshot(db, payment, snapshot, actor)


async def _settle_from_snapshot(
    db: AsyncSession, payment: Payment, snapshot: ChargeSnapshot, actor: str
) -> Payment:
    matching = [
        t for t in payment.transactions if t.kind == "charge" and t.reference == snapshot.reference
    ]
    if not matching:
        known = next(
            (
                t
                for t in payment.transactions
                if t.kind == "charge" and t.provider_ref == snapshot.provider_ref
            ),
            None,
        )
        await _flag_mismatch(
            db, payment, snapshot, "reference does not belong to this payment", actor, known
        )
        return payment
    txn = matching[0]
    if txn.provider_ref is None:
        txn.provider_ref = snapshot.provider_ref
    if snapshot.status == "succeeded":
        return await _confirm(db, payment, txn, snapshot, actor)
    if snapshot.status in ("failed", "voided"):
        if txn.status not in _SETTLED:
            await _fail_attempt(db, payment, txn, "declined", actor)
        return payment
    if txn.status == "initiated":
        txn.status = "pending"  # the provider knows it; still processing
    await db.flush()
    return payment


async def _confirm(
    db: AsyncSession,
    payment: Payment,
    txn: PaymentTransaction,
    snapshot: ChargeSnapshot,
    actor: str,
) -> Payment:
    """The ONLY place a card payment becomes paid. Preconditions are all re-checked
    against the provider's own record, not against anything a webhook claimed."""
    if payment.status in _PAID_STATES:
        await _check_duplicate(db, payment, txn, snapshot.provider_ref, actor)
        return payment
    if txn.status == "succeeded":
        return payment
    if txn.status == "mismatch":
        # Frozen evidence: a later read that happens to agree (webhook redelivery) must not
        # release it. Only an operator decision does (payment reviews).
        return payment
    if snapshot.amount_minor != payment.amount_minor:
        await _flag_mismatch(
            db, payment, snapshot, "amount differs from the order total", actor, txn
        )
        return payment
    if snapshot.currency != payment.currency:
        await _flag_mismatch(db, payment, snapshot, "currency differs from the order", actor, txn)
        return payment

    order = await _lock_order(db, payment.order_id)
    assert order is not None
    txn.status = "succeeded"
    txn.fee_minor = snapshot.fee_minor
    txn.provider_ref = snapshot.provider_ref
    payment.status = PaymentStatus.CONFIRMED
    payment.provider = _provider().name
    payment.provider_ref = snapshot.provider_ref
    payment.next_action = None
    payment.failure_code = None
    await repository.save(db, payment, txn)

    try:
        await orders_service.mark_paid(db, order.id, actor, payment.amount_minor)
    except IllegalOrderTransitionError:
        # Paid for an order that is no longer payable (e.g. cancelled mid-checkout).
        # The money is real: keep the payment CONFIRMED so a refund is possible, and
        # make the operator aware. No invoice for an order that will not ship.
        await _alert(
            db,
            "paid_order_not_payable",
            str(payment.id),
            f"charge succeeded but order is {order.status.value}; refund required",
            {"order_id": str(order.id), "charge": snapshot.provider_ref},
        )
        await request_refund_for_cancellation(
            db, order.id, actor, "Charge captured after the order was cancelled"
        )
        return payment

    await _post_confirm(db, payment, txn, order, actor)
    return payment


async def _post_confirm(
    db: AsyncSession, payment: Payment, txn: PaymentTransaction, order: Order, actor: str
) -> None:
    """Documents and saved card. Failures here never undo a captured payment: they
    raise an operator alert and the sweep backfills the invoice."""
    try:
        async with db.begin_nested():
            await billing_service.issue_invoice(db, order.id, actor)
    except (InvoiceMismatchError, ValueError) as exc:
        await _alert(db, "invoice_failed", str(order.id), str(exc), {"payment_id": str(payment.id)})
    await _save_card_if_requested(
        db,
        order.customer_id,
        payment.provider,
        (txn.raw or {}).get("intent") or {},
        (txn.raw or {}).get("payment_method") or {},
    )
    if order.bulk_meta is not None and payment.provider != OFFLINE_PROVIDER:
        await _notify_bulk_paid(db, order)


async def _notify_bulk_paid(
    db: AsyncSession,
    order: Order,
    *,
    offline: dict | None = None,
    recorded_by: str = "",
) -> None:
    """Tell the owners an admin-created order was paid. Never undoes the payment: a failure to
    queue the alert is logged, and the order stays paid."""
    from core.config import admin_base_url
    from workers import dispatch

    try:
        async with db.begin_nested():
            await dispatch.enqueue_admin_bulk_order_paid(
                db,
                order_id=order.id,
                order_number=order.order_number,
                total_minor=order.total_minor,
                currency=order.currency,
                link=f"{admin_base_url()}/orders/{order.id}",
                offline=offline is not None,
                method=str((offline or {}).get("method", "")),
                reference=str((offline or {}).get("reference", "")),
                recorded_by=recorded_by,
            )
    except SQLAlchemyError as exc:
        log.warning("bulk paid alert not queued order=%s: %s", order.id, type(exc).__name__)


async def _save_card_if_requested(
    db: AsyncSession, customer_id: UUID, provider_name: str, intent: dict, method: dict
) -> None:
    """Opt-in card saving. Token and display fields only; never blocks a payment."""
    if not (intent.get("save_card") and method.get("id") and method.get("last4")):
        return
    try:
        async with db.begin_nested():
            await billing_service.save_card(
                db,
                customer_id,
                provider_name,
                str(method["id"]),
                str(method["last4"]),
                int(method["expiry_month"]),
                int(method["expiry_year"]),
            )
    except (ValueError, KeyError, TypeError) as exc:
        log.warning("saved card skipped: %s", type(exc).__name__)


async def _fail_attempt(
    db: AsyncSession, payment: Payment, txn: PaymentTransaction, code: str, actor: str
) -> None:
    """Terminal failure of one attempt. Only the current attempt moves the payment;
    an older attempt failing late must not disturb a newer one in flight."""
    txn.status = "failed"
    _with_raw(txn, failure=code)
    if txn.reference == _reference(payment) and payment.status in (
        PaymentStatus.PENDING,
        PaymentStatus.REQUIRES_ACTION,
    ):
        payment.status = PaymentStatus.FAILED
        payment.failure_code = code[:40]
        payment.next_action = None
        await repository.save(db, payment, txn)
        await orders_service.record_failure(db, payment.order_id, actor)
    else:
        await repository.save(db, txn)


async def _check_duplicate(
    db: AsyncSession,
    payment: Payment,
    txn: PaymentTransaction,
    charge_id: str | None,
    actor: str,
    single_attempt: bool = False,
) -> None:
    """A different charge than the one that paid this order. If the provider says it
    succeeded the customer was charged twice: record it and alert; never ignore it.
    An attempt that did not succeed is simply closed as superseded."""
    # `failed` is NOT skipped: an attempt we closed (declined, abandoned, expired) may
    # still turn out to have captured money.
    if txn.status in ("succeeded", "duplicate", "mismatch") or not charge_id:
        return
    if charge_id == payment.provider_ref:
        return
    snapshot = await _provider().fetch_charge(charge_id=charge_id, single_attempt=single_attempt)
    if snapshot.status == "succeeded":
        txn.status = "duplicate"
        txn.provider_ref = snapshot.provider_ref
        _with_raw(txn, duplicate_of=payment.provider_ref, snapshot=snapshot.raw)
        await repository.save(db, txn)
        await _alert(
            db,
            "duplicate_charge",
            f"{payment.id}:{snapshot.provider_ref}",
            "customer charged twice for one order; refund the duplicate at the provider",
            {
                "payment_id": str(payment.id),
                "paid_charge": payment.provider_ref,
                "duplicate_charge": snapshot.provider_ref,
                "amount_minor": snapshot.amount_minor,
            },
        )
        await _open_review(
            db,
            payment,
            txn,
            PaymentReviewKind.DUPLICATE,
            "second successful charge for an order that is already paid",
            snapshot,
            actor,
        )
    elif snapshot.status in ("failed", "voided"):
        txn.status = "failed"
        _with_raw(txn, failure="superseded")
        await repository.save(db, txn)


async def _flag_mismatch(
    db: AsyncSession,
    payment: Payment,
    snapshot: ChargeSnapshot,
    why: str,
    actor: str,
    txn: PaymentTransaction | None = None,
) -> None:
    """Provider says succeeded but the facts disagree with our order. Never confirm.

    The matched attempt is frozen as `mismatch` (evidence on the row) so the sweep stops
    re-reading it and `initiate` refuses retries while money may have moved. With no
    matching attempt, one evidence row per provider charge is recorded. Either way one
    payment review is opened for a person to decide, and flagging is idempotent: a charge
    already under review is not re-alerted."""
    target = txn or await repository.get_txn_by_provider_ref(db, "charge", snapshot.provider_ref)
    if target is not None and await repository.get_review_for_charge_txn(db, target.id):
        return
    evidence = {"reason": why, "snapshot": snapshot.raw}
    if txn is not None:
        txn.status = "mismatch"
        txn.provider_ref = txn.provider_ref or snapshot.provider_ref
        _with_raw(txn, mismatch=evidence)
        await repository.save(db, txn)
    elif target is None:
        target = await repository.record_transaction(
            db,
            payment,
            "charge",
            snapshot.amount_minor,
            "mismatch",
            provider_ref=snapshot.provider_ref,
            raw=evidence,
        )
    await _alert(
        db,
        "charge_mismatch",
        f"{payment.id}:{snapshot.provider_ref}",
        why,
        {
            "payment_id": str(payment.id),
            "expected_minor": payment.amount_minor,
            "provider_minor": snapshot.amount_minor,
            "expected_currency": payment.currency,
            "provider_currency": snapshot.currency,
            "charge": snapshot.provider_ref,
        },
    )
    assert target is not None
    await _open_review(db, payment, target, PaymentReviewKind.MISMATCH, why, snapshot, actor)


# -- refunds -------------------------------------------------------------------------------


MAX_OPEN_REFUND_REQUESTS = 5
MAX_REFUND_REQUESTS_PER_DAY = 10  # asking and withdrawing in a loop writes an order event each time


def _need_confirmation(confirmed: bool) -> None:
    if confirmed is not True:
        raise RefundNotConfirmedError()


async def request_refund(
    db: AsyncSession,
    customer_id: UUID,
    payment_id: UUID,
    amount_minor: int,
    reason_raw: str,
    note: str | None,
    actor: str,
) -> RefundRequest:
    """A customer ASKS for a refund. No money moves and the provider is not called;
    an admin decision (approve_refund_request) is the only thing that does."""
    payment = await _owned_payment(db, customer_id, payment_id)
    return await _create_refund_request(db, payment, amount_minor, reason_raw, note, actor)


async def _create_refund_request(
    db: AsyncSession,
    payment: Payment,
    amount_minor: int,
    reason_raw: str,
    note: str | None,
    actor: str,
    customer_ask: bool = True,
) -> RefundRequest:
    """customer_ask=False is the admin's direct refund: undecided customer requests do not
    reserve money (only approvals do), so they neither limit nor block an admin."""
    if payment.status not in (PaymentStatus.CONFIRMED, PaymentStatus.PARTIALLY_REFUNDED):
        raise RefundNotAllowedError(payment.id, payment.status.value)
    reason = RefundReason(reason_raw)
    reserved = await repository.refunded_total(db, payment.id, repository.REFUND_COMMITTED)
    open_amount, open_count = (
        await repository.open_request_totals(db, payment.id) if customer_ask else (0, 0)
    )
    if open_count >= MAX_OPEN_REFUND_REQUESTS:
        raise TooManyRefundRequestsError(payment.id, MAX_OPEN_REFUND_REQUESTS)
    # Only a customer's own asks are counted: a system request for a paid order that cannot
    # ship must always go through.
    if actor.startswith("customer:") and (
        await repository.requests_created_since(
            db, payment.id, datetime.now(UTC) - timedelta(hours=24)
        )
        >= MAX_REFUND_REQUESTS_PER_DAY
    ):
        raise TooManyRefundRequestsError(payment.id, MAX_REFUND_REQUESTS_PER_DAY, per_day=True)
    # Pending requests count against the ask so duplicates and overlaps are refused
    # up front; the authoritative cap is re-checked at approval.
    if amount_minor > payment.amount_minor - reserved - open_amount:
        raise OverRefundError(
            payment.id, amount_minor, reserved + open_amount, payment.amount_minor
        )
    request = RefundRequest(
        payment_id=payment.id,
        amount_minor=amount_minor,
        reason=reason.value,
        note=(note or None),
        requested_by=actor,
    )
    await repository.save(db, request)
    await orders_service.record_adjustment(
        db,
        payment.order_id,
        actor,
        {
            "refund_requested": str(request.id),
            "amount_minor": amount_minor,
            "reason": reason.value,
        },
    )
    return request


async def list_my_refund_requests(
    db: AsyncSession, customer_id: UUID, payment_id: UUID, page: int, page_size: int
) -> tuple[list[RefundRequest], int]:
    payment = await repository.get_payment(db, payment_id)
    if payment is None:
        raise PaymentNotFoundError(payment_id)
    order = (await db.execute(select(Order).where(Order.id == payment.order_id))).scalar_one()
    if order.customer_id != customer_id:
        raise PaymentNotFoundError(payment_id)
    return await repository.list_refund_requests(db, payment_id, page_size, (page - 1) * page_size)


async def list_refund_requests_admin(
    db: AsyncSession, status: RefundRequestStatus | None, page: int, page_size: int
) -> tuple[list[tuple[RefundRequest, UUID, str]], int]:
    return await repository.list_refund_requests_admin(
        db, status, page_size, (page - 1) * page_size
    )


async def _open_request_locked(
    db: AsyncSession, request_id: UUID, customer_id: UUID | None = None
) -> tuple[Payment, RefundRequest]:
    """Lock order -> payment -> request and require the request to still be open."""
    found = await repository.get_refund_request(db, request_id)
    if found is None:
        raise RefundRequestNotFoundError(request_id)
    if customer_id is not None:
        payment = await _owned_payment(db, customer_id, found.payment_id)
    else:
        locked = await _lock_payment(db, found.payment_id)
        assert locked is not None
        payment = locked
    request = await repository.get_refund_request(db, request_id, lock=True)
    assert request is not None
    if request.status != RefundRequestStatus.REQUESTED:
        raise RefundRequestNotOpenError(request.id, request.status.value)
    return payment, request


async def _notify_refund_decision(
    db: AsyncSession,
    payment: Payment,
    request: RefundRequest,
    approved: bool,
    manual: bool = False,
) -> None:
    """Queue the customer email in the decision's own transaction (outbox: both runner modes)."""
    order = (await db.execute(select(Order).where(Order.id == payment.order_id))).scalar_one()
    customer = await customers_repo.get_customer(db, order.customer_id)
    if customer is None:
        return
    from workers import dispatch

    await dispatch.enqueue_refund_decision(
        db,
        request_id=request.id,
        approved=approved,
        to_email=customer.email,
        to_name=customer.first_name or "there",
        context={
            "order_number": order.order_number,
            "amount": format_money(request.amount_minor, payment.currency),
            "requested_on": request.created_at.strftime("%Y-%m-%d"),
            # An offline payment is refunded by hand, not back to a card.
            "manual": manual,
        },
    )


async def _notify_manual_refund_due(
    db: AsyncSession, payment: Payment, txn: PaymentTransaction, order: Order
) -> None:
    """Tell the owners a refund on an offline payment is waiting for them to send."""
    from core.config import admin_base_url
    from workers import dispatch

    original = next(
        (t for t in payment.transactions if t.kind == "charge" and t.status == "succeeded"), None
    )
    recorded = (original.raw or {}).get("offline") if original else None
    recorded = recorded or {}
    await dispatch.enqueue_admin_manual_refund_due(
        db,
        transaction_id=txn.id,
        order_number=order.order_number,
        amount_minor=txn.amount_minor,
        currency=payment.currency,
        original_method=str(recorded.get("method", "offline")).replace("_", " "),
        original_reference=str(recorded.get("reference", "")),
        link=f"{admin_base_url()}/orders/{order.id}",
    )


async def cancel_refund_request(
    db: AsyncSession, customer_id: UUID, payment_id: UUID, request_id: UUID, actor: str
) -> RefundRequest:
    """The requester withdraws an undecided request."""
    try:
        payment, request = await _open_request_locked(db, request_id, customer_id)
    except PaymentNotFoundError:
        raise RefundRequestNotFoundError(request_id) from None
    if request.payment_id != payment_id:
        raise RefundRequestNotFoundError(request_id)  # wrong path: same as missing
    request.status = RefundRequestStatus.CANCELLED
    request.decided_by = actor
    request.decided_at = datetime.now(UTC)
    await repository.save(db, request)
    await orders_service.record_adjustment(
        db, payment.order_id, actor, {"refund_request_cancelled": str(request.id)}
    )
    return request


async def reject_refund_request(
    db: AsyncSession, request_id: UUID, reason: str, confirmed: bool, actor: str
) -> tuple[RefundRequest, Payment]:
    _need_confirmation(confirmed)
    payment, request = await _open_request_locked(db, request_id)
    request.status = RefundRequestStatus.REJECTED
    request.decided_by = actor
    request.decision_reason = reason
    request.decided_at = datetime.now(UTC)
    await repository.save(db, request)
    await orders_service.record_adjustment(
        db,
        payment.order_id,
        actor,
        {"refund_rejected": str(request.id), "decision_reason": reason},
    )
    await _notify_refund_decision(db, payment, request, approved=False)
    return request, payment


async def approve_refund_request(
    db: AsyncSession, request_id: UUID, reason: str, confirmed: bool, actor: str
) -> tuple[RefundRequest, Payment]:
    """The ONLY way a customer-initiated refund reaches the provider."""
    _need_confirmation(confirmed)
    payment, request = await _open_request_locked(db, request_id)
    return await _execute_approved(db, payment, request, reason, actor)


async def admin_refund(
    db: AsyncSession,
    payment_id: UUID,
    amount_minor: int,
    refund_reason: str,
    note: str | None,
    reason: str,
    confirmed: bool,
    actor: str,
) -> tuple[RefundRequest, Payment]:
    """An admin refunds directly: same cap, reason, confirmation and audit as an
    approved request, recorded as a request approved by its own author."""
    _need_confirmation(confirmed)
    payment = await _lock_payment(db, payment_id)
    if payment is None:
        raise PaymentNotFoundError(payment_id)
    request = await _create_refund_request(
        db, payment, amount_minor, refund_reason, note, actor, customer_ask=False
    )
    return await _execute_approved(db, payment, request, reason, actor)


async def _execute_approved(
    db: AsyncSession,
    payment: Payment,
    request: RefundRequest,
    reason: str,
    actor: str,
) -> tuple[RefundRequest, Payment]:
    if payment.status not in (PaymentStatus.CONFIRMED, PaymentStatus.PARTIALLY_REFUNDED):
        raise RefundNotAllowedError(payment.id, payment.status.value)
    # Authoritative cap: only refunds already in flight or done count (other open
    # requests do not reserve money until they are approved).
    reserved = await repository.refunded_total(db, payment.id, repository.REFUND_COMMITTED)
    if request.amount_minor > payment.amount_minor - reserved:
        raise OverRefundError(payment.id, request.amount_minor, reserved, payment.amount_minor)

    txn = PaymentTransaction(
        payment_id=payment.id,
        kind="refund",
        amount_minor=request.amount_minor,
        status="initiated",
        reason=request.reason,
        raw={"refund_request": str(request.id)},
    )
    db.add(txn)
    await db.flush()
    request.status = RefundRequestStatus.APPROVED
    request.decided_by = actor
    request.decision_reason = reason
    request.decided_at = datetime.now(UTC)
    request.payment_transaction_id = txn.id
    await repository.save(db, request)
    await orders_service.record_adjustment(
        db,
        payment.order_id,
        actor,
        {
            "refund_approved": str(request.id),
            "amount_minor": request.amount_minor,
            "decision_reason": reason,
        },
    )
    manual = payment.provider == OFFLINE_PROVIDER
    await _notify_refund_decision(db, payment, request, approved=True, manual=manual)
    if manual:
        # The card provider has no record of this money: asking it to return it would fail. The
        # transaction stays `pending` (so its amount stays reserved against the cap) until the
        # owner sends the money and confirms it. Status values are reused, not added:
        # RefundRequestStatus is a Postgres enum.
        txn.status = "pending"
        _with_raw(txn, manual=True)
        await repository.save(db, txn)
        order = (await db.execute(select(Order).where(Order.id == payment.order_id))).scalar_one()
        await _notify_manual_refund_due(db, payment, txn, order)
        await db.commit()
        return request, payment
    await db.commit()  # the approval and the durable refund intent, before the provider call
    refreshed = await _send_refund(db, payment.id, txn.id, actor)
    return request, refreshed


def _refunded_charge_id(payment: Payment, txn: PaymentTransaction) -> str:
    """The provider charge a refund returns: the order's paid charge, or (for a refund
    decided in a payment review) the duplicate or mismatched charge it points at."""
    if txn.refund_of_id is not None:
        return _txn_by_id(payment, txn.refund_of_id).provider_ref or ""
    return payment.provider_ref or ""


async def _send_refund(db: AsyncSession, payment_id: UUID, txn_id: UUID, actor: str) -> Payment:
    """POST the refund (idempotency key = txn id, so a replay returns the original)."""
    payment = await _lock_payment(db, payment_id)
    assert payment is not None
    txn = _txn_by_id(payment, txn_id)
    provider = _provider()
    try:
        result = await provider.refund(
            charge_id=_refunded_charge_id(payment, txn),
            amount_minor=txn.amount_minor,
            currency=payment.currency,
            reason=txn.reason or "",
            idempotency_ref=str(txn.id),
        )
    except ProviderRequestRejected as exc:
        if exc.status_code == 409:  # idempotency conflict: a refund may exist. Unknown outcome.
            raise PaymentProviderUnavailableError(payment.id) from None
        # The provider understood and refused it for good: a failed refund, not a retry loop.
        log.warning("refund rejected payment=%s txn=%s code=%s", payment.id, txn.id, exc.code)
        result = RefundResult(status="failed", failure="rejected")
    except ProviderNotFound:
        log.warning("refund target unknown to provider payment=%s txn=%s", payment.id, txn.id)
        result = RefundResult(status="failed", failure="charge_not_found")
    except ProviderError as exc:
        log.warning(
            "refund outcome unknown payment=%s txn=%s: %s", payment.id, txn.id, type(exc).__name__
        )
        raise PaymentProviderUnavailableError(payment.id) from None
    payment = await _lock_payment(db, payment_id)
    assert payment is not None
    txn = _txn_by_id(payment, txn_id)
    if txn.status in ("succeeded", "failed"):
        return payment  # settled by a webhook while we were calling
    _with_raw(txn, provider=result.raw)
    if result.provider_ref:
        txn.provider_ref = result.provider_ref
    if result.status == "succeeded":
        return await _settle_refund(db, payment, txn, actor)
    if result.status == "failed":
        await _fail_refund(db, payment, txn, result.failure or "rejected", actor)
        return payment
    txn.status = "pending"
    await repository.save(db, txn)
    return payment


async def apply_refund_event(
    db: AsyncSession, *, provider_ref: str, actor: str, single_attempt: bool = False
) -> Payment | None:
    txn = await repository.get_txn_by_provider_ref(db, "refund", provider_ref)
    if txn is None:
        return None  # not ours yet (initiated, response not stored): the sweep replays it
    payment = await _lock_payment(db, txn.payment_id)
    assert payment is not None
    txn = _txn_by_id(payment, txn.id)
    if txn.status in ("succeeded", "failed"):
        return payment
    snapshot = await _provider().fetch_refund(
        refund_id=provider_ref, currency=payment.currency, single_attempt=single_attempt
    )
    return await _apply_refund_snapshot(db, payment, txn, snapshot, actor)


async def _apply_refund_snapshot(
    db: AsyncSession,
    payment: Payment,
    txn: PaymentTransaction,
    snapshot: RefundSnapshot,
    actor: str,
) -> Payment:
    expected_charge = _refunded_charge_id(payment, txn)
    if snapshot.amount_minor != txn.amount_minor or (
        expected_charge and snapshot.charge_id != expected_charge
    ):
        await _alert(
            db,
            "refund_mismatch",
            f"{payment.id}:{snapshot.provider_ref}",
            "provider refund disagrees with our record",
            {
                "payment_id": str(payment.id),
                "expected_minor": txn.amount_minor,
                "provider_minor": snapshot.amount_minor,
            },
        )
        return payment
    if snapshot.status == "succeeded":
        return await _settle_refund(db, payment, txn, actor)
    if snapshot.status == "failed":
        await _fail_refund(db, payment, txn, "provider_failed", actor)
    return payment


async def _fail_refund(
    db: AsyncSession, payment: Payment, txn: PaymentTransaction, code: str, actor: str
) -> None:
    txn.status = "failed"  # frees its share of the cap
    _with_raw(txn, failure=code)
    await repository.save(db, txn)
    if txn.refund_of_id is not None:
        await _reopen_review(db, payment, txn, code, actor)
    await _alert(
        db,
        "refund_failed",
        str(txn.id),
        f"refund of {txn.amount_minor} failed ({code}); customer not refunded",
        {"payment_id": str(payment.id), "reason": txn.reason},
    )


async def _settle_refund(
    db: AsyncSession, payment: Payment, txn: PaymentTransaction, actor: str
) -> Payment:
    if txn.status == "succeeded":
        return payment
    if txn.refund_of_id is not None:
        return await _settle_review_refund(db, payment, txn, actor)
    txn.status = "succeeded"
    await repository.save(db, txn)
    refunded = await repository.refunded_total(db, payment.id, ("succeeded",))
    payment.status = (
        PaymentStatus.REFUNDED
        if refunded >= payment.amount_minor
        else PaymentStatus.PARTIALLY_REFUNDED
    )
    await repository.save(db, payment)
    reason = RefundReason(txn.reason) if txn.reason else None

    if payment.status == PaymentStatus.REFUNDED:
        try:
            await orders_service.mark_refunded(
                db, payment.order_id, actor, refunded, reason.value if reason else "refund"
            )
        except IllegalOrderTransitionError as exc:
            await orders_service.record_adjustment(
                db, payment.order_id, actor, {"refund_settled_without_status_change": str(exc)}
            )
    if reason in (RefundReason.DEFECT, RefundReason.LOST):
        # Recoverable cost: open the provider claim alongside the refund.
        await orders_service.open_provider_claim(
            db,
            payment.order_id,
            reason.value,
            actor,
            evidence={"payment": str(payment.id), "amount_minor": txn.amount_minor},
        )
    try:
        async with db.begin_nested():
            await billing_service.issue_credit_note(db, payment, txn, actor)
    except Exception as exc:  # noqa: BLE001 - the refund is settled; alert, never undo it
        await _alert(
            db,
            "credit_note_failed",
            str(txn.id),
            f"{type(exc).__name__}: {exc}",
            {"payment_id": str(payment.id)},
        )
    return payment


# -- offline payments ----------------------------------------------------------------------


async def record_offline_payment(
    db: AsyncSession,
    admin: Admin,
    order_id: UUID,
    method: str,
    reference: str,
    reason: str,
    confirmed: bool,
) -> Payment:
    """An owner records money received outside the card processor for an admin-created order.

    The amount is the order total, never an input. The order row is locked first, so two
    simultaneous recordings (or a recording racing the buyer's card payment) serialize: the
    loser sees an order that is no longer waiting for payment. An order that has a card
    attempt in flight, or any payment that is not a failed one, is refused: replaying a
    recording never makes a second payment."""
    if confirmed is not True:
        raise UnconfirmedError()
    order = await _lock_order(db, order_id)
    if order is None:
        raise OrderNotPayableError(order_id, "missing")
    if order.status != OrderStatus.PENDING_PAYMENT or order.bulk_meta is None:
        raise OfflinePaymentNotAllowedError(order.id, order.status.value)
    payment = await repository.get_payment_for_order(db, order.id, lock=True)
    if payment is not None and payment.status != PaymentStatus.FAILED:
        raise OfflinePaymentNotAllowedError(order.id, f"payment_{payment.status.value}")
    reference = reference.strip()
    # One transfer pays one order: the same reference on a second order is almost always a
    # slip, and is how one real payment would be counted twice.
    if await repository.offline_reference_used_elsewhere(
        db, f"{OFFLINE_REF_PREFIX}{reference}", order.id
    ):
        raise OfflineReferenceReusedError(order.id)
    if payment is None:
        payment = Payment(
            order_id=order.id, amount_minor=order.total_minor, currency=order.currency
        )
    payment.amount_minor = order.total_minor
    payment.currency = order.currency
    payment.provider = OFFLINE_PROVIDER
    payment.status = PaymentStatus.CONFIRMED
    payment.provider_ref = f"{OFFLINE_REF_PREFIX}{reference}"
    payment.failure_code = None
    payment.next_action = None
    await repository.save(db, payment)
    actor = f"admin:{admin.id}"
    recorded = {"method": method, "reference": reference, "recorded_by": actor}
    txn = PaymentTransaction(
        payment_id=payment.id,
        kind="charge",
        amount_minor=payment.amount_minor,
        status="succeeded",
        reference=f"offline-{payment.id}",
        provider_ref=f"{OFFLINE_REF_PREFIX}{reference}",
        fee_minor=0,
        raw={"offline": recorded},
    )
    db.add(txn)
    await db.flush()
    await db.refresh(payment, attribute_names=["transactions"])
    # Assigned as a new dict so the JSONB change is tracked.
    order.bulk_meta = {**(order.bulk_meta or {}), "offline_payment": recorded}
    await repository.save(db, order)
    await orders_service.mark_paid(db, order.id, actor, payment.amount_minor)
    await _post_confirm(db, payment, txn, order, actor)
    await _notify_bulk_paid(db, order, offline=recorded, recorded_by=admin.name or admin.email)
    await audit.record(
        db,
        admin,
        "order_paid_offline",
        "order",
        order.id,
        method=method,
        reference=reference,
        amount_minor=payment.amount_minor,
        reason=reason,
    )
    return payment


async def confirm_manual_refund(
    db: AsyncSession,
    admin: Admin,
    transaction_id: UUID,
    method: str,
    reference: str,
    reason: str,
    confirmed: bool,
) -> Payment:
    """The owner has sent the money for a refund on an offline payment. Only now does the
    payment read as refunded: the same settlement a card refund gets (payment status, order
    status, credit note), after the owner's word instead of the provider's."""
    if confirmed is not True:
        raise UnconfirmedError()
    payment_id = await repository.payment_id_for_txn(db, transaction_id)
    payment = await _lock_payment(db, payment_id) if payment_id else None
    if payment is None:
        raise RefundNotFoundError(transaction_id)
    txn = _txn_by_id(payment, transaction_id)
    if (
        txn.kind != "refund"
        or txn.status != "pending"
        or not (txn.raw or {}).get("manual")
        or payment.provider != OFFLINE_PROVIDER
    ):
        raise ManualRefundNotPendingError(transaction_id, txn.status)
    actor = f"admin:{admin.id}"
    txn.provider_ref = f"{OFFLINE_REF_PREFIX}{reference}"
    _with_raw(txn, sent={"method": method, "reference": reference, "recorded_by": actor})
    await repository.save(db, txn)
    settled = await _settle_refund(db, payment, txn, actor)
    await audit.record(
        db,
        admin,
        "refund_sent_offline",
        "payment_transaction",
        txn.id,
        method=method,
        reference=reference,
        amount_minor=txn.amount_minor,
        reason=reason,
    )
    return settled


AUTO_REFUND_ACTOR = "system:hold-cancel"


async def auto_refund_for_cancellation(
    db: AsyncSession, order_id: UUID, actor: str = AUTO_REFUND_ACTOR
) -> RefundRequest | None:
    """Refund in full, now, a paid order the customer cancelled before it went to print.

    The one deliberate exception to "only an admin approves a refund": the cancel click is
    the explicit intent, and the caller (orders.cancel) has already established, under the
    order row lock, that nothing was produced. Everything else is the admin refund path:
    the cap, a durable intent committed before the provider is called, the refund
    transaction id as idempotency key, the ledger event, the credit note and the customer
    email. Returns None when there is nothing left to refund. Raises
    PaymentProviderUnavailableError when the outcome is unknown; the intent is already
    committed and the reconcile sweep finishes it.
    """
    payment = await repository.get_payment_for_order(db, order_id)
    if payment is None:
        return None
    locked = await _lock_payment(db, payment.id)
    if locked is None or locked.status not in (
        PaymentStatus.CONFIRMED,
        PaymentStatus.PARTIALLY_REFUNDED,
    ):
        return None
    await repository.cancel_open_requests(db, locked.id, actor)
    reserved = await repository.refunded_total(db, locked.id, repository.REFUND_COMMITTED)
    remaining = locked.amount_minor - reserved
    if remaining <= 0:
        return None
    request = await _create_refund_request(
        db,
        locked,
        remaining,
        RefundReason.CANCEL_PRE_PRODUCTION.value,
        "Cancelled before production",
        actor,
        customer_ask=False,
    )
    request, _ = await _execute_approved(db, locked, request, "Cancelled before production", actor)
    return request


async def request_refund_for_cancellation(
    db: AsyncSession, order_id: UUID, actor: str, note: str
) -> RefundRequest | None:
    """A paid order that will not ship: open a refund REQUEST for what is still
    refundable. It moves no money; an admin approves it like any other request.
    Returns None when there is nothing to refund (unpaid, or already refunded)."""
    payment = await repository.get_payment_for_order(db, order_id)
    if payment is None:
        return None
    locked = await _lock_payment(db, payment.id)
    if locked is None or locked.status not in (
        PaymentStatus.CONFIRMED,
        PaymentStatus.PARTIALLY_REFUNDED,
    ):
        return None
    reserved = await repository.refunded_total(db, locked.id, repository.REFUND_COMMITTED)
    open_amount, _ = await repository.open_request_totals(db, locked.id)
    remaining = locked.amount_minor - reserved - open_amount
    if remaining <= 0:
        return None
    return await _create_refund_request(
        db, locked, remaining, RefundReason.CANCEL_PRE_PRODUCTION.value, note, actor
    )


# -- payment reviews -----------------------------------------------------------------------
#
# A charge the provider captured that must NOT count as the order's payment (a mismatch, or a
# second charge on a paid order) is evidence, never a payment. A person decides what becomes
# of it: refund it through the provider, or attest it was handled outside. There is
# deliberately no "accept it as the payment" decision: that would mark an order paid for money
# that does not match it (principle 1). Every decision needs a reason AND explicit
# confirmation, locks order -> payment -> review, and leaves an audit event naming the admin.

_REVIEW_REFUND_REASON = {
    PaymentReviewKind.MISMATCH: "charge_mismatch",
    PaymentReviewKind.DUPLICATE: "duplicate_charge",
}


async def _open_review(
    db: AsyncSession,
    payment: Payment,
    txn: PaymentTransaction,
    kind: PaymentReviewKind,
    why: str,
    snapshot: ChargeSnapshot,
    actor: str,
) -> None:
    """One review per evidence ledger row; opening is idempotent. The operator alert is the
    caller's, so each flagged charge alerts exactly once."""
    if await repository.get_review_for_charge_txn(db, txn.id) is not None:
        return
    review = PaymentReview(
        payment_id=payment.id,
        charge_txn_id=txn.id,
        kind=kind,
        why=why[:255],
        charged_minor=snapshot.amount_minor,
        charged_currency=snapshot.currency[:8],
    )
    await repository.save(db, review)
    await orders_service.record_adjustment(
        db,
        payment.order_id,
        actor,
        {
            "payment_review_opened": str(review.id),
            "kind": kind.value,
            "charged_minor": snapshot.amount_minor,
        },
    )


async def _open_review_locked(db: AsyncSession, review_id: UUID) -> tuple[Payment, PaymentReview]:
    """Lock order -> payment -> review and require the review to be undecided."""
    found = await repository.get_review(db, review_id)
    if found is None:
        raise PaymentReviewNotFoundError(review_id)
    payment = await _lock_payment(db, found.payment_id)
    assert payment is not None
    review = await repository.get_review(db, review_id, lock=True)
    assert review is not None
    if review.status != PaymentReviewStatus.OPEN:
        raise PaymentReviewNotOpenError(review.id, review.status.value)
    return payment, review


def _record_decision(
    review: PaymentReview, status: PaymentReviewStatus, reason: str, actor: str
) -> None:
    review.status = status
    review.decided_by = actor
    review.decision_reason = reason
    review.decided_at = datetime.now(UTC)


async def _release_payment(
    db: AsyncSession, payment: Payment, review: PaymentReview, actor: str
) -> None:
    """A mismatch froze the attempt the customer was on. Once the money is dealt with the
    attempt counts as failed (it did not pay the order) and they may pay again. Reviews of
    older attempts or of duplicates never touched the payment, so they change nothing."""
    if review.kind != PaymentReviewKind.MISMATCH:
        return
    charge = _txn_by_id(payment, review.charge_txn_id)
    if charge.reference != _reference(payment) or payment.status not in (
        PaymentStatus.PENDING,
        PaymentStatus.REQUIRES_ACTION,
    ):
        return
    payment.status = PaymentStatus.FAILED
    payment.failure_code = "review_resolved"
    payment.next_action = None
    await repository.save(db, payment)
    await orders_service.record_failure(db, payment.order_id, actor)


async def refund_review(
    db: AsyncSession, review_id: UUID, reason: str, confirmed: bool, actor: str
) -> tuple[PaymentReview, Payment]:
    """Return the captured charge through the provider. The refund settles later (days for
    cards); the order's own payment, cap and credit notes are never touched."""
    _need_confirmation(confirmed)
    payment, review = await _open_review_locked(db, review_id)
    charge = _txn_by_id(payment, review.charge_txn_id)
    if review.charged_minor <= 0:
        raise ReviewRefundUnsupportedError(review.id, "zero amount")
    if review.charged_currency != payment.currency:
        raise ReviewRefundUnsupportedError(review.id, "currency differs from the order")
    if not charge.provider_ref:
        raise ReviewRefundUnsupportedError(review.id, "no provider charge id")

    # Look before refunding: the provider must still show exactly what we flagged. Nothing is
    # recorded until it does, so an outage here is a clean retry.
    try:
        snapshot = await _provider().fetch_charge(charge_id=charge.provider_ref)
    except ProviderNotFound:
        raise ChargeNotRefundableError(review.id, "not_found") from None
    except ProviderError as exc:
        log.warning("review refund pre-read failed review=%s: %s", review.id, type(exc).__name__)
        raise ChargeCheckUnavailableError(payment.id) from None
    if (
        snapshot.status != "succeeded"
        or snapshot.amount_minor != review.charged_minor
        or snapshot.currency != review.charged_currency
    ):
        raise ChargeNotRefundableError(review.id, snapshot.status)

    txn = PaymentTransaction(
        payment_id=payment.id,
        kind="refund",
        amount_minor=review.charged_minor,
        status="initiated",
        reason=_REVIEW_REFUND_REASON[review.kind],
        refund_of_id=charge.id,
        raw={"payment_review": str(review.id)},
    )
    db.add(txn)
    await db.flush()
    _record_decision(review, PaymentReviewStatus.REFUNDING, reason, actor)
    review.refund_txn_id = txn.id
    await repository.save(db, review)
    await orders_service.record_adjustment(
        db,
        payment.order_id,
        actor,
        {
            "payment_review_refund": str(review.id),
            "kind": review.kind.value,
            "amount_minor": review.charged_minor,
            "decision_reason": reason,
        },
    )
    await _notify_charge_returned(db, payment, review, txn.id)
    await db.commit()  # the decision and the durable refund intent, before the provider call
    refreshed = await _send_refund(db, payment.id, txn.id, actor)
    current = await repository.get_review(db, review.id)
    assert current is not None
    return current, refreshed


async def close_review_external(
    db: AsyncSession, review_id: UUID, reason: str, confirmed: bool, actor: str
) -> tuple[PaymentReview, Payment]:
    """The operator attests the money was dealt with outside Paintacles (for example a refund
    in the provider dashboard). The reason must say what was done; it is the only evidence."""
    _need_confirmation(confirmed)
    payment, review = await _open_review_locked(db, review_id)
    _record_decision(review, PaymentReviewStatus.CLOSED_EXTERNAL, reason, actor)
    review.resolved_at = review.decided_at
    await repository.save(db, review)
    await orders_service.record_adjustment(
        db,
        payment.order_id,
        actor,
        {
            "payment_review_closed_external": str(review.id),
            "kind": review.kind.value,
            "decision_reason": reason,
        },
    )
    await _release_payment(db, payment, review, actor)
    return review, payment


async def _settle_review_refund(
    db: AsyncSession, payment: Payment, txn: PaymentTransaction, actor: str
) -> Payment:
    """The provider returned a duplicate or mismatched charge. Only the review resolves: the
    order's payment status, cap, credit notes and order status are deliberately untouched."""
    txn.status = "succeeded"
    await repository.save(db, txn)
    assert txn.refund_of_id is not None
    review = await repository.get_review_for_charge_txn(db, txn.refund_of_id, lock=True)
    if review is not None and review.status == PaymentReviewStatus.REFUNDING:
        review.status = PaymentReviewStatus.REFUNDED
        review.resolved_at = datetime.now(UTC)
        await repository.save(db, review)
        await orders_service.record_adjustment(
            db,
            payment.order_id,
            actor,
            {"payment_review_refunded": str(review.id), "amount_minor": txn.amount_minor},
        )
        await _release_payment(db, payment, review, actor)
    return payment


async def _reopen_review(
    db: AsyncSession, payment: Payment, txn: PaymentTransaction, code: str, actor: str
) -> None:
    """The provider failed the refund: the money is still out, so the review is open again
    (the only backward step, and it is loud: the refund_failed alert is raised by the caller)."""
    assert txn.refund_of_id is not None
    review = await repository.get_review_for_charge_txn(db, txn.refund_of_id, lock=True)
    if review is not None and review.status == PaymentReviewStatus.REFUNDING:
        review.status = PaymentReviewStatus.OPEN
        await repository.save(db, review)
        await orders_service.record_adjustment(
            db,
            payment.order_id,
            actor,
            {"payment_review_refund_failed": str(review.id), "code": code},
        )


async def _notify_charge_returned(
    db: AsyncSession, payment: Payment, review: PaymentReview, refund_txn_id: UUID
) -> None:
    """Tell the customer money is being returned, atomically with the decision (outbox)."""
    order = (await db.execute(select(Order).where(Order.id == payment.order_id))).scalar_one()
    customer = await customers_repo.get_customer(db, order.customer_id)
    if customer is None:
        return
    from workers import dispatch

    await dispatch.enqueue_charge_returned(
        db,
        review_id=review.id,
        refund_txn_id=refund_txn_id,
        kind=review.kind.value,
        to_email=customer.email,
        to_name=customer.first_name or "there",
        context={
            "order_number": order.order_number,
            "amount": format_money(review.charged_minor, review.charged_currency),
            "charged_on": review.created_at.strftime("%Y-%m-%d"),
            "kind": review.kind.value,
        },
    )


async def list_reviews_admin(
    db: AsyncSession,
    status: PaymentReviewStatus | None,
    kind: PaymentReviewKind | None,
    page: int,
    page_size: int,
) -> tuple[list[repository.ReviewRow], int]:
    return await repository.list_review_rows(db, status, kind, page_size, (page - 1) * page_size)


async def get_review_admin(db: AsyncSession, review_id: UUID) -> repository.ReviewRow:
    row = await repository.get_review_row(db, review_id)
    if row is None:
        raise PaymentReviewNotFoundError(review_id)
    return row


# -- reconcile sweep -------------------------------------------------------------------------


async def reconcile(
    db: AsyncSession, now: datetime | None = None, limit: int = RECONCILE_BATCH
) -> dict:
    """Webhook-miss backstop (webhooks plus bounded polling, never one alone).

    Same code paths as the webhook, so a sweep racing a late webhook yields one
    confirm. Candidates are selected without locks; each item then try-locks its
    order (SKIP LOCKED: a busy order is someone else's work) and COMMITS before
    the next, so no lock is held across a batch of provider calls. A failing item
    is rolled back, dead-lettered, and the batch continues. Runs identically in
    worker (taskiq cron) and route (POST /internal/...) mode.
    """
    now = now or datetime.now(UTC)
    stats = {"charges_confirmed": 0, "charges_failed": 0, "charges_waiting": 0, "refunds_settled": 0,
             "refunds_waiting": 0, "invoices_backfilled": 0, "skipped": 0, "errors": 0}  # fmt: skip
    actor = "sync:payments"

    charge_ids = await repository.stale_charge_ids(db, ("initiated",), now - STALE_INITIATED, limit)
    charge_ids += await repository.stale_charge_ids(
        db, ("pending", "requires_action"), now - STALE_OPEN, limit
    )
    refund_ids = await repository.open_refund_ids(db, now - STALE_REFUND, limit)
    invoice_order_ids = await repository.confirmed_order_ids_without_invoice(
        db, limit, since=now - INVOICE_BACKFILL_WINDOW
    )
    await db.commit()  # end the read transaction; items below each get their own

    async def run(kind: str, key: UUID, work, tally) -> None:
        try:
            outcome = await work()
            await db.commit()
            tally(outcome)
        except Exception as exc:  # noqa: BLE001 - boundary: one bad item must not stop the sweep
            await db.rollback()
            stats["errors"] += 1
            await _alert(db, f"reconcile_{kind}", str(key), f"{type(exc).__name__}: {exc}", {})
            await db.commit()

    def charge_tally(outcome: str) -> None:
        stats[f"charges_{outcome}" if outcome != "skipped" else "skipped"] += 1

    def refund_tally(outcome: str) -> None:
        stats["skipped" if outcome == "skipped" else f"refunds_{outcome}"] += 1

    def invoice_tally(outcome: str) -> None:
        stats["skipped" if outcome == "skipped" else "invoices_backfilled"] += 1

    for txn_id in charge_ids:
        await run(
            "charge", txn_id, lambda t=txn_id: _reconcile_charge(db, t, now, actor), charge_tally
        )
    for txn_id in refund_ids:
        await run("refund", txn_id, lambda t=txn_id: _reconcile_refund(db, t, actor), refund_tally)
    for order_id in invoice_order_ids:
        await run(
            "invoice", order_id, lambda o=order_id: _backfill_invoice(db, o, actor), invoice_tally
        )
    return stats


async def _reconcile_charge(db: AsyncSession, txn_id: UUID, now: datetime, actor: str) -> str:
    payment_id = await repository.payment_id_for_txn(db, txn_id)
    payment = await _lock_payment(db, payment_id, skip_locked=True) if payment_id else None
    if payment is None:
        return "skipped"  # busy (a webhook or another sweep owns it) or gone
    txn = _txn_by_id(payment, txn_id)
    if txn.status in _SETTLED:
        return "waiting"
    if payment.status in _PAID_STATES:
        # A leftover attempt on an order that is already paid: confirm it is not a second charge.
        await _check_duplicate(db, payment, txn, txn.provider_ref, actor)
        if txn.status not in _SETTLED:
            txn.status = "failed"  # never charged (or no id): close it so it is not re-read forever
            _with_raw(txn, failure="superseded")
            await repository.save(db, txn)
        return "confirmed"
    age = now - _utc(txn.created_at)
    provider = _provider()
    if txn.provider_ref:
        snapshot: ChargeSnapshot | None = await provider.fetch_charge(charge_id=txn.provider_ref)
    else:
        snapshot = await provider.find_charge_by_reference(reference=txn.reference or "")
    if snapshot is None:
        if txn.status == "initiated" and age > ABANDON_INITIATED:
            # The provider never saw this attempt (confirmed by reference lookup): it did not happen.
            await _fail_attempt(db, payment, txn, "abandoned", actor)
            return "failed"
        return "waiting"
    await _settle_from_snapshot(db, payment, snapshot, actor)
    if payment.status == PaymentStatus.CONFIRMED:
        return "confirmed"
    if txn.status == "failed":
        return "failed"
    if txn.status == "requires_action" and age > EXPIRE_ACTION:
        await _fail_attempt(db, payment, txn, "expired", actor)  # customer walked away
        return "failed"
    return "waiting"


async def _reconcile_refund(db: AsyncSession, txn_id: UUID, actor: str) -> str:
    payment_id = await repository.payment_id_for_txn(db, txn_id)
    payment = await _lock_payment(db, payment_id, skip_locked=True) if payment_id else None
    if payment is None:
        return "skipped"
    txn = _txn_by_id(payment, txn_id)
    if txn.status in ("succeeded", "failed"):
        return "settled"
    if txn.status == "initiated":
        await _send_refund(db, payment.id, txn.id, actor)  # idempotent replay of the POST
    else:
        snapshot = await _provider().fetch_refund(
            refund_id=txn.provider_ref or "", currency=payment.currency
        )
        await _apply_refund_snapshot(db, payment, txn, snapshot, actor)
    refreshed = await repository.lock_payment(db, payment.id)
    assert refreshed is not None
    done = _txn_by_id(refreshed, txn_id).status in ("succeeded", "failed")
    return "settled" if done else "waiting"


async def _backfill_invoice(db: AsyncSession, order_id: UUID, actor: str) -> str:
    if await _lock_order(db, order_id, skip_locked=True) is None:
        return "skipped"
    await billing_service.issue_invoice(db, order_id, actor)
    return "issued"


# -- reads --------------------------------------------------------------------------------------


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


__all__ = [
    "apply_charge_event",
    "apply_refund_event",
    "approve_refund_request",
    "assert_paid",
    "continue_authorization",
    "get_for_order",
    "initiate",
    "reconcile",
    "reject_refund_request",
    "request_refund",
    "set_provider",
    "transactions",
]
