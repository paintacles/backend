"""Cross-domain admin reads and support actions: find and inspect orders, cancel one, help a
customer (sign out, unlock, confirm email), see how the shop and its background jobs are doing.
Every write is reasoned + confirmed and audited; reading an order's phone is logged like the
customer lookup is."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core import password_guard
from core.crypto import decrypt_field
from domains.admin import audit
from domains.admin.console_schemas import (
    AdminBulkInfo,
    AdminManualRefund,
    AdminOrderDetail,
    AdminOrderEvent,
    AdminOrderItem,
    AdminOrderSummary,
    AdminPayment,
    AdminRefundRow,
    AdminShipment,
    DashboardResponse,
    OutboxSummary,
)
from domains.admin.errors import UnconfirmedError
from domains.admin.models import Admin
from domains.billing.models import Invoice
from domains.customers import account_service
from domains.customers import repository as customers_repo
from domains.customers.models import Customer
from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.models import Fulfillment
from domains.notify import service as notify_service
from domains.ops.models import DeadLetter, OutboxStatus, TaskOutbox
from domains.orders import bulk, bulk_retention
from domains.orders import repository as orders_repo
from domains.orders import service as orders_service
from domains.orders.bulk_schemas import (
    BulkCreated,
    BulkCreateRequest,
    BulkOrderQuoteRequest,
    BulkOrderQuoteResponse,
)
from domains.orders.errors import OrderNotFoundError
from domains.orders.models import Order, OrderStatus
from domains.orders.schemas import OrderGift
from domains.payments.models import (
    OFFLINE_REF_PREFIX,
    Payment,
    PaymentReview,
    PaymentReviewStatus,
    RefundRequest,
    RefundRequestStatus,
)
from shared.notify import mask_email


class CustomerNotFoundError(Exception):
    def __init__(self, customer_id: object) -> None:
        """Initialize with missing customer identifier.

        :param customer_id: Customer identifier.
        """
        super().__init__(f"customer not found: {customer_id}")


class DeadLetterNotFoundError(Exception):
    def __init__(self, dead_letter_id: object) -> None:
        """Initialize with missing dead letter identifier.

        :param dead_letter_id: Dead letter task identifier.
        """
        super().__init__(f"dead letter not found: {dead_letter_id}")


class SuppressionNotFoundError(Exception):
    def __init__(self, suppression_id: object) -> None:
        """Initialize with missing suppression entry identifier.

        :param suppression_id: Email suppression identifier.
        """
        super().__init__(f"suppression not found: {suppression_id}")


class ReplayUnavailableError(Exception):
    """The email cannot be queued again; the message says why."""


def _confirm(confirmed: bool) -> None:
    """Ensure explicit action confirmation flag was passed.

    :param confirmed: Confirmation boolean flag.
    """
    if not confirmed:
        raise UnconfirmedError()


# -- orders ---------------------------------------------------------------------------------


def _bulk_info(order: Order) -> AdminBulkInfo | None:
    """The admin-only pricing record of an admin-created order, or None for any other order.
    The pay link is shown only while the order still waits for payment."""
    meta = order.bulk_meta
    if meta is None:
        return None
    retired = meta.get("retired_at")
    return AdminBulkInfo(
        created_by=meta.get("created_by"),
        cost_unit_usd_minor=meta.get("cost_unit_usd_minor") or {},
        regular_unit_usd_minor=meta.get("regular_unit_usd_minor") or {},
        set_unit_usd_minor=meta.get("set_unit_usd_minor") or {},
        floor=meta.get("floor"),
        tax_estimate_percent=meta.get("tax_estimate_percent"),
        print_provider_id=meta.get("print_provider_id"),
        expect_shipping_discount=bool(meta.get("expect_shipping_discount")),
        threshold=meta.get("threshold"),
        shipping_source=meta.get("shipping_source"),
        pay_url=bulk.order_pay_url(order.id)
        if order.status == OrderStatus.PENDING_PAYMENT
        else None,
        retire_on=None if retired else bulk_retention.retire_on(order),
        retired_at=datetime.fromisoformat(retired) if retired else None,
        observed=meta.get("observed"),
        offline_payment=meta.get("offline_payment"),
    )


def payment_view(p: Payment) -> AdminPayment:
    """A payment as the admin sees it, with its manual refunds (a refund on an offline payment
    that waits for the owner to send the money). `p.transactions` must be loaded."""
    return AdminPayment(
        id=p.id,
        status=p.status.value,
        amount_minor=p.amount_minor,
        currency=p.currency,
        provider=p.provider,
        # What the owner typed, without the prefix that keeps it out of the provider's id space.
        provider_ref=p.provider_ref.removeprefix(OFFLINE_REF_PREFIX) if p.provider_ref else None,
        failure_code=p.failure_code,
        created_at=p.created_at,
        manual_refunds=[
            AdminManualRefund(
                id=t.id, amount_minor=t.amount_minor, status=t.status, created_at=t.created_at
            )
            for t in p.transactions
            if t.kind == "refund" and (t.raw or {}).get("manual")
        ],
    )


async def quote_bulk(db: AsyncSession, request: BulkOrderQuoteRequest) -> BulkOrderQuoteResponse:
    return await bulk.quote_bulk(db, request)


async def create_bulk_order(
    db: AsyncSession, admin: Admin, request: BulkCreateRequest, idempotency_key: str
) -> BulkCreated:
    """Create the buyer's order, audited. The answer is deliberately compact and is not the
    admin order detail: that read discloses the recipient's phone and is logged, which creating
    an order must not trigger."""
    order, created = await bulk.create_bulk_order(
        db, actor=f"admin:{admin.id}", request=request, idempotency_key=idempotency_key
    )
    if created:
        await audit.record(
            db,
            admin,
            "bulk_order_created",
            "order",
            order.id,
            kind=order.kind,
            customer_id=str(order.customer_id),
            total_minor=order.total_minor,
        )
    return BulkCreated(
        id=order.id,
        order_number=order.order_number,
        status=order.status.value,
        kind=order.kind,
        customer_id=order.customer_id,
        currency=order.currency,
        total_minor=order.total_minor,
        pay_url=bulk.order_pay_url(order.id),
    )


async def list_orders(
    db: AsyncSession,
    *,
    status: str | None,
    email: str | None,
    number: str | None,
    since: datetime | None,
    until: datetime | None,
    limit: int,
    offset: int,
    kind: str | None = None,
) -> tuple[list[AdminOrderSummary], int]:
    query = select(Order, Customer.email).join(Customer, Customer.id == Order.customer_id)
    count = select(func.count()).select_from(Order).join(Customer, Customer.id == Order.customer_id)
    filters = []
    if status:
        filters.append(Order.status == OrderStatus(status))
    if kind:
        filters.append(Order.kind == kind)
    if email:
        like = email.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        filters.append(Customer.email.like(like, escape="\\"))
    if number:
        like = number.upper().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        filters.append(Order.order_number.like(like, escape="\\"))
    if since:
        filters.append(Order.created_at >= since)
    if until:
        filters.append(Order.created_at < until)
    for condition in filters:
        query = query.where(condition)
        count = count.where(condition)
    rows = (
        await db.execute(
            query.order_by(Order.created_at.desc(), Order.id.desc()).limit(limit).offset(offset)
        )
    ).all()
    items = [
        AdminOrderSummary(
            id=o.id,
            order_number=o.order_number,
            status=o.status.value,
            kind=o.kind,
            currency=o.currency,
            total_minor=o.total_minor,
            customer_id=o.customer_id,
            customer_email=customer_email,
            fulfillment_release_at=o.fulfillment_release_at,
            is_gift=o.is_gift,
            gift_recipient_email=mask_email(o.gift_recipient_email)
            if o.gift_recipient_email
            else None,
            created_at=o.created_at,
        )
        for o, customer_email in rows
    ]
    return items, await db.scalar(count) or 0


async def get_order(db: AsyncSession, admin: Admin, order_id: UUID) -> AdminOrderDetail:
    """Retrieve full order details including line items, payments, shipments, and notes.

    :param db: Active asynchronous database session.
    :param admin: Acting admin model instance.
    :param order_id: Order primary key UUID.
    :return: Detailed AdminOrderDetail model.
    """
    order = await db.get(Order, order_id)
    if order is None:
        raise OrderNotFoundError(order_id)
    order = await orders_repo.get_order(db, order.customer_id, order_id) or order
    customer = await customers_repo.get_customer(db, order.customer_id)
    payments = (
        (
            await db.execute(
                select(Payment)
                .options(selectinload(Payment.transactions))
                .where(Payment.order_id == order.id)
                .order_by(Payment.created_at)
            )
        )
        .scalars()
        .all()
    )
    refunds = (
        (
            await db.execute(
                select(RefundRequest)
                .where(RefundRequest.payment_id.in_([p.id for p in payments]))
                .order_by(RefundRequest.created_at)
            )
        )
        .scalars()
        .all()
        if payments
        else []
    )
    shipment = (
        await db.execute(select(Fulfillment).where(Fulfillment.order_id == order.id))
    ).scalar_one_or_none()
    invoice = await db.scalar(select(Invoice.number).where(Invoice.order_id == order.id))
    address = dict(order.shipping_address or {})
    encrypted = address.pop("phone_enc", None)
    address.pop("phone", None)
    if encrypted:
        address["phone"] = decrypt_field(encrypted, "order.shipping_phone")
        await customers_repo.log_access(db, order.customer_id, f"admin:{admin.id}", "order_phone")
    return AdminOrderDetail(
        id=order.id,
        order_number=order.order_number,
        status=order.status.value,
        currency=order.currency,
        total_minor=order.total_minor,
        provider=order.provider,
        fulfillment_release_at=order.fulfillment_release_at,
        customer_id=order.customer_id,
        customer_email=customer.email if customer else "",
        shipping_address=address,
        gift=OrderGift(**order.gift),
        kind=order.kind,
        bulk=_bulk_info(order),
        awaiting_owner=fulfillment_service.awaiting_owner(order, routed=shipment is not None),
        price_breakdown=order.price_breakdown,
        items=[
            AdminOrderItem(
                sku=i.sku,
                title=i.title,
                quantity=i.quantity,
                unit_minor=i.unit_minor,
                cost_minor=i.cost_minor,
                cost_currency=i.cost_currency,
            )
            for i in order.items
        ],
        events=[
            AdminOrderEvent(
                kind=e.kind.value,
                amount_minor=e.amount_minor,
                actor=e.actor,
                meta=e.meta,
                created_at=e.created_at,
            )
            for e in order.events
        ],
        payments=[payment_view(p) for p in payments],
        refund_requests=[
            AdminRefundRow(
                id=r.id,
                payment_id=r.payment_id,
                amount_minor=r.amount_minor,
                reason=r.reason,
                status=r.status.value,
                requested_by=r.requested_by,
                decided_by=r.decided_by,
                created_at=r.created_at,
            )
            for r in refunds
        ],
        shipment=AdminShipment(
            status=shipment.status.value,
            provider=shipment.provider,
            provider_order_id=shipment.provider_order_id,
            carrier=shipment.carrier,
            tracking_number=shipment.tracking_number,
            tracking_url=shipment.tracking_url,
        )
        if shipment
        else None,
        invoice_number=invoice,
        created_at=order.created_at,
    )


async def cancel_order(
    db: AsyncSession, admin: Admin, order_id: UUID, reason: str, confirmed: bool
) -> UUID:
    """Cancel on the customer's behalf until the order goes to print: same rules and the same
    automatic full refund as the customer's own cancel (OrderInProductionError afterwards; use
    the fulfillment cancel for those)."""
    _confirm(confirmed)
    order = await db.get(Order, order_id)
    if order is None:
        raise OrderNotFoundError(order_id)
    actor = f"admin:{admin.id}"
    cancelled = await orders_service.cancel(db, order.customer_id, order.id, actor)
    await orders_service.record_adjustment(db, cancelled.id, actor, {"admin_cancel_reason": reason})
    await audit.record(db, admin, "order_cancelled", "order", order_id, reason=reason)
    return cancelled.id


# -- customer support actions ---------------------------------------------------------------


async def _customer(db: AsyncSession, customer_id: UUID) -> Customer:
    """Retrieve active customer record or raise CustomerNotFoundError.

    :param db: Active asynchronous database session.
    :param customer_id: Customer UUID.
    :return: Customer model instance.
    """
    customer = await customers_repo.get_customer(db, customer_id)
    if customer is None or customer.deleted_at is not None:
        raise CustomerNotFoundError(customer_id)
    return customer


async def sign_customer_out(
    db: AsyncSession, admin: Admin, customer_id: UUID, reason: str, confirmed: bool
) -> None:
    _confirm(confirmed)
    customer = await _customer(db, customer_id)
    await account_service.end_all_sessions(db, customer.id)
    await audit.record(db, admin, "customer_signed_out", "customer", customer.id, reason=reason)


async def unlock_customer(
    db: AsyncSession, admin: Admin, customer_id: UUID, reason: str, confirmed: bool
) -> None:
    _confirm(confirmed)
    customer = await _customer(db, customer_id)
    password_guard.clear(customer)
    await customers_repo.save(db, customer)
    await audit.record(db, admin, "customer_unlocked", "customer", customer.id, reason=reason)


async def confirm_customer_email(
    db: AsyncSession, admin: Admin, customer_id: UUID, reason: str, confirmed: bool
) -> None:
    """For a customer who cannot receive the link (the address is certain, e.g. verified by
    phone): marks it confirmed so they can check out."""
    _confirm(confirmed)
    customer = await _customer(db, customer_id)
    customer.email_verified_at = customer.email_verified_at or datetime.now(UTC)
    await customers_repo.save(db, customer)
    await audit.record(
        db, admin, "customer_email_confirmed", "customer", customer.id, reason=reason
    )


# -- dashboard and background jobs ----------------------------------------------------------


async def dashboard(db: AsyncSession, days: int) -> DashboardResponse:
    """Aggregate storefront sales metrics, order counts, and issues over a time window.

    :param db: Active asynchronous database session.
    :param days: Lookback window in days.
    :return: Populated DashboardResponse metrics container.
    """
    now = datetime.now(UTC)
    start = now - timedelta(days=days)
    by_status = dict(
        (
            await db.execute(
                select(Order.status, func.count())
                .where(Order.created_at >= start)
                .group_by(Order.status)
            )
        ).all()
    )
    paid = (
        await db.execute(
            select(Order.currency, func.sum(Order.total_minor))
            .where(
                Order.created_at >= start,
                Order.status.in_((OrderStatus.PAID, OrderStatus.ROUTED, OrderStatus.FULFILLED)),
            )
            .group_by(Order.currency)
        )
    ).all()
    paid_orders = select(func.count()).select_from(Order).where(Order.status == OrderStatus.PAID)
    held = await db.scalar(paid_orders.where(Order.fulfillment_release_at > now)) or 0
    awaiting = (
        await db.scalar(
            paid_orders.where(
                (Order.fulfillment_release_at <= now) | Order.fulfillment_release_at.is_(None)
            )
        )
        or 0
    )
    return DashboardResponse(
        window_days=days,
        orders_by_status={status.value: n for status, n in by_status.items()},
        paid_total_minor_by_currency={currency: total or 0 for currency, total in paid},
        new_customers=await db.scalar(
            select(func.count())
            .select_from(Customer)
            .where(Customer.created_at >= start, Customer.deleted_at.is_(None))
        )
        or 0,
        held_orders=held,
        paid_awaiting_release=awaiting,
        open_refund_requests=await db.scalar(
            select(func.count())
            .select_from(RefundRequest)
            .where(RefundRequest.status == RefundRequestStatus.REQUESTED)
        )
        or 0,
        open_payment_reviews=await db.scalar(
            select(func.count())
            .select_from(PaymentReview)
            .where(PaymentReview.status == PaymentReviewStatus.OPEN)
        )
        or 0,
        dead_letters=await db.scalar(select(func.count()).select_from(DeadLetter)) or 0,
        pending_tasks=await db.scalar(
            select(func.count())
            .select_from(TaskOutbox)
            .where(TaskOutbox.status == OutboxStatus.PENDING)
        )
        or 0,
    )


async def list_dead_letters(
    db: AsyncSession, task: str | None, limit: int, offset: int
) -> tuple[list[DeadLetter], int]:
    query = select(DeadLetter)
    count = select(func.count()).select_from(DeadLetter)
    if task:
        query = query.where(DeadLetter.task_name == task)
        count = count.where(DeadLetter.task_name == task)
    rows = await db.execute(
        query.order_by(DeadLetter.updated_at.desc(), DeadLetter.id).limit(limit).offset(offset)
    )
    return list(rows.scalars()), await db.scalar(count) or 0


async def dismiss_dead_letter(
    db: AsyncSession, admin: Admin, dead_letter_id: UUID, reason: str, confirmed: bool
) -> None:
    """Remove an alert someone has dealt with. The payload is never shown, only the key."""
    _confirm(confirmed)
    row = await db.get(DeadLetter, dead_letter_id)
    if row is None:
        raise DeadLetterNotFoundError(dead_letter_id)
    await audit.record(
        db,
        admin,
        "dead_letter_dismissed",
        "dead_letter",
        row.id,
        task=row.task_name,
        key=row.dedupe_key,
        reason=reason,
    )
    await db.delete(row)
    await db.flush()


async def replay_notification(
    db: AsyncSession, admin: Admin, dead_letter_id: UUID, reason: str, confirmed: bool
) -> None:
    """Queue a failed email again. The dead letter keeps no message (only a masked recipient), so
    the replay re-queues the original outbox row, which holds it until the retention purge. Safe
    to repeat: the send ledger skips an email that already went out."""
    _confirm(confirmed)
    letter = await db.get(DeadLetter, dead_letter_id)
    if letter is None:
        raise DeadLetterNotFoundError(dead_letter_id)
    if letter.task_name != "notify.send_email":
        raise ReplayUnavailableError("only failed emails can be replayed here")
    row = (
        await db.execute(
            select(TaskOutbox)
            .where(
                TaskOutbox.task_name == "notify.send_email",
                TaskOutbox.dedupe_key == letter.dedupe_key,
            )
            .order_by(TaskOutbox.created_at.desc(), TaskOutbox.id)
            .limit(1)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise ReplayUnavailableError(
            "the original message has been purged; trigger the action that sends it again"
        )
    if row.status in (OutboxStatus.PENDING, OutboxStatus.CLAIMED):
        raise ReplayUnavailableError("this email is already queued")
    await audit.record(
        db,
        admin,
        "notification_replayed",
        "dead_letter",
        letter.id,
        key=letter.dedupe_key,
        reason=reason,
    )
    row.status = OutboxStatus.PENDING
    row.run_at = datetime.now(UTC)
    row.claimed_by = None
    await db.flush()


async def list_suppressions(
    db: AsyncSession, email: str | None, limit: int, offset: int
) -> tuple[list, int]:
    return await notify_service.list_suppressions(db, limit=limit, offset=offset, email=email)


async def lift_suppression(
    db: AsyncSession, admin: Admin, suppression_id: UUID, reason: str, confirmed: bool
) -> None:
    """Allow mail to an address again. A person's decision, recorded with who and why."""
    _confirm(confirmed)
    row = await notify_service.lift_suppression(db, suppression_id)
    if row is None:
        raise SuppressionNotFoundError(suppression_id)
    await audit.record(
        db,
        admin,
        "email_suppression_lifted",
        "email_suppression",
        row.id,
        email=mask_email(row.email),
        was=row.reason.value,
        reason=reason,
    )


async def outbox_summary(db: AsyncSession) -> OutboxSummary:
    """Calculate counts of transactional outbox tasks by status and find oldest pending task.

    :param db: Active asynchronous database session.
    :return: OutboxSummary model with status counts and oldest pending timestamp.
    """
    counts = dict(
        (
            await db.execute(select(TaskOutbox.status, func.count()).group_by(TaskOutbox.status))
        ).all()
    )
    oldest = await db.scalar(
        select(func.min(TaskOutbox.run_at)).where(TaskOutbox.status == OutboxStatus.PENDING)
    )
    return OutboxSummary(
        by_status={status.value: counts.get(status, 0) for status in OutboxStatus},
        oldest_pending_at=oldest,
    )
