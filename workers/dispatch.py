"""Dispatch helper: producers enqueue, runners execute.

Both modes write to the outbox INSIDE the request transaction (atomic with
the order — a rolled-back order never notifies). Worker mode relays outbox
rows to Redis tasks on a schedule; route mode executes them inline on pull.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from domains.notify import service as notify_service
from domains.notify import unsubscribe
from domains.notify.registry import TEMPLATE_META
from domains.notify.rendering import render
from domains.ops import service as ops_service
from shared.money import format_money

log = get_logger("paintacles.notify")


async def _send(
    db: AsyncSession,
    dedupe: str,
    template: str,
    to_email: str,
    to_name: str,
    context: dict,
    customer_id: uuid.UUID | None = None,
) -> bool:
    """The one way an email reaches the outbox: every message passes the same gate (deleted
    account, suppressed address, the customer's choices) before anything is queued. True when
    it was queued, False when the gate stopped it."""
    if to_email.endswith("@deleted.invalid"):
        return False  # the account was deleted: there is nobody to write to
    reason = await notify_service.skip_reason(
        db, template=template, to_email=to_email, customer_id=customer_id
    )
    if reason is not None:
        log.info("notify.skipped template=%s reason=%s", template, reason)
        return False
    meta = TEMPLATE_META[template]
    unsubscribe_url = None
    if not meta.mandatory and customer_id is not None:
        # Optional mail carries its own way out: a link in the body, and the one-click header
        # when the API's public address is configured.
        context = {
            **context,
            "unsubscribe_url": unsubscribe.link_for_page(customer_id, meta.category),
        }
        unsubscribe_url = unsubscribe.link_for_one_click(customer_id, meta.category)
    subject, html, text = render(template, context)
    await ops_service.enqueue(
        db,
        "notify.send_email",
        {
            "dedupe_key": dedupe,  # in-payload too: task functions take it explicitly
            "to_email": to_email,
            "to_name": to_name,
            "subject": subject,
            "html": html,
            "text": text,
            "unsubscribe_url": unsubscribe_url,
            "template": template,
        },
        dedupe_key=dedupe,
    )
    return True


async def enqueue_order_confirmation(
    db: AsyncSession,
    *,
    order_id: object,
    order_number: str,
    total_minor: int,
    currency: str,
    release_at: datetime,
    hold_minutes: int,
    to_email: str,
    to_name: str,
    is_gift: bool = False,
) -> None:
    """ "Payment received": what happens next and until when the order can be cancelled.
    Written with the payment confirmation, so a rolled-back payment sends nothing."""
    await _send(
        db,
        f"order:{order_id}:confirmation",
        "order_confirmation",
        to_email,
        to_name,
        {
            "order_number": order_number,
            "name": to_name,
            "total": format_money(total_minor, currency),
            "hold_minutes": hold_minutes,
            "is_gift": is_gift,
            "release_at": release_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        },
    )


async def enqueue_bulk_order_ready(
    db: AsyncSession,
    *,
    order_id: object,
    order_number: str,
    total_minor: int,
    currency: str,
    to_email: str,
    to_name: str,
    link: str,
) -> None:
    """An admin-created order is waiting for its buyer to pay. Written with the order, so a
    rolled-back creation sends nothing, and keyed on the order so a replayed create sends
    nothing twice. The retention delay is stated because the buyer's designs are deleted."""
    from core.config import bulk_retire_after_days

    await _send(
        db,
        f"order:{order_id}:bulk-ready",
        "bulk_order_ready",
        to_email,
        to_name,
        {
            "order_number": order_number,
            "name": to_name,
            "total": format_money(total_minor, currency),
            "link": link,
            "retire_days": bulk_retire_after_days(),
        },
    )


async def enqueue_bulk_payment_reminder(
    db: AsyncSession,
    *,
    order_id: object,
    order_number: str,
    total_minor: int,
    currency: str,
    to_email: str,
    to_name: str,
    link: str,
) -> bool:
    """The one reminder for an admin-created order its buyer has not paid. Keyed on the order,
    so a sweep that runs twice sends it once."""
    return await _send(
        db,
        f"order:{order_id}:bulk-payment-reminder",
        "bulk_payment_reminder",
        to_email,
        to_name,
        {
            "order_number": order_number,
            "name": to_name,
            "total": format_money(total_minor, currency),
            "link": link,
        },
    )


async def enqueue_bulk_design_deleted(
    db: AsyncSession, *, order_id: object, order_number: str, to_email: str, to_name: str
) -> bool:
    """Tell the buyer their custom design was deleted, as the first email promised. Keyed on
    the order, so a retried sweep sends it once."""
    from core.config import bulk_retire_after_days

    return await _send(
        db,
        f"order:{order_id}:bulk-design-deleted",
        "bulk_design_deleted",
        to_email,
        to_name,
        {
            "order_number": order_number,
            "name": to_name,
            "retire_days": bulk_retire_after_days(),
        },
    )


async def enqueue_admin_bulk_order_paid(
    db: AsyncSession,
    *,
    order_id: object,
    order_number: str,
    total_minor: int,
    currency: str,
    link: str,
    offline: bool = False,
    method: str = "",
    reference: str = "",
    recorded_by: str = "",
) -> int:
    """Tell the owners an admin-created order was paid: by the buyer's card, or recorded by an
    owner as money received outside the card processor (then it also tells the other owners
    what was recorded and by whom). Returns how many were queued."""
    return await enqueue_staff_alert(
        db,
        kind="bulk_order_paid",
        dedupe=f"order:{order_id}:bulk-paid",
        order_number=order_number,
        total=format_money(total_minor, currency),
        offline=offline,
        method=method.replace("_", " "),
        reference=reference,
        recorded_by=recorded_by,
        link=link,
    )


async def enqueue_admin_manual_refund_due(
    db: AsyncSession,
    *,
    transaction_id: object,
    order_number: str,
    amount_minor: int,
    currency: str,
    original_method: str,
    original_reference: str,
    link: str,
) -> int:
    """Tell the owners that a refund on an offline payment is waiting for them to send. Goes to
    the same people as the other staff alerts. Returns how many were queued."""
    return await enqueue_staff_alert(
        db,
        kind="manual_refund_due",
        dedupe=f"refund:{transaction_id}:manual-due",
        order_number=order_number,
        amount=format_money(amount_minor, currency),
        original_method=original_method,
        original_reference=original_reference,
        link=link,
    )


async def enqueue_order_shipped(
    db: AsyncSession,
    *,
    order_id: object,
    order_number: str,
    to_email: str,
    to_name: str,
    carrier: str | None,
    tracking_number: str | None,
    tracking_url: str | None,
    customer_id: uuid.UUID | None = None,
) -> None:
    await _send(
        db,
        f"order:{order_id}:shipped",
        "order_shipped",
        to_email,
        to_name,
        {
            "order_number": order_number,
            "carrier": carrier or "",
            "tracking": tracking_number or "",
            "tracking_url": tracking_url or "",
        },
        customer_id,
    )


async def enqueue_order_delivered(
    db: AsyncSession,
    *,
    order_id: object,
    order_number: str,
    to_email: str,
    to_name: str,
    customer_id: uuid.UUID | None = None,
) -> None:
    await _send(
        db,
        f"order:{order_id}:delivered",
        "order_delivered",
        to_email,
        to_name,
        {"order_number": order_number},
        customer_id,
    )


async def enqueue_order_cancelled(
    db: AsyncSession,
    *,
    order_id: object,
    order_number: str,
    to_email: str,
    to_name: str,
    refunded: bool,
) -> None:
    await _send(
        db,
        f"order:{order_id}:cancelled",
        "order_cancelled",
        to_email,
        to_name,
        {"order_number": order_number, "refunded": refunded},
    )


async def enqueue_promotion_email(
    db: AsyncSession,
    *,
    template: str,
    dedupe: str,
    customer_id: uuid.UUID,
    to_email: str,
    to_name: str,
    context: dict,
) -> None:
    """Promotional mail about an offer or a reward. Promotional, so it goes through the same gate
    as every optional message: only to a customer who agreed to promotional email, never to a
    suppressed address, and with its way out in the body and the headers."""
    await _send(db, dedupe, template, to_email, to_name, {**context, "name": to_name}, customer_id)


async def enqueue_cart_reminder(
    db: AsyncSession,
    *,
    dedupe: str,
    customer_id: uuid.UUID,
    to_email: str,
    to_name: str,
    context: dict,
) -> bool:
    """The one reminder about a cart left alone. Promotional, so it goes through the same gate as
    every optional message (opt-in, suppression list, unsubscribe link). True when queued."""
    return await _send(
        db, dedupe, "cart_reminder", to_email, to_name, {**context, "name": to_name}, customer_id
    )


async def enqueue_wishlist_digest(
    db: AsyncSession,
    *,
    dedupe: str,
    customer_id: uuid.UUID,
    to_email: str,
    to_name: str,
    context: dict,
) -> bool:
    """The weekly list of saved items that are back in stock. Optional (the customer's
    `wishlist_alerts` choice), so it goes through the same gate as every optional message and
    carries its own unsubscribe link, which switches off this email and nothing else. The key
    names the ISO week, so a customer gets at most one per week. True when queued."""
    return await _send(
        db, dedupe, "wishlist_digest", to_email, to_name, {**context, "name": to_name}, customer_id
    )


async def enqueue_review_request(
    db: AsyncSession,
    *,
    dedupe: str,
    customer_id: uuid.UUID,
    to_email: str,
    to_name: str,
    context: dict,
    reminder: bool = False,
) -> bool:
    """The "how did it turn out" email for a delivered order (or its one reminder). Optional (the
    customer's `reviews` choice); it offers nothing and recommends nothing. True when queued."""
    return await _send(
        db,
        dedupe,
        "review_reminder" if reminder else "review_request",
        to_email,
        to_name,
        {**context, "name": to_name},
        customer_id,
    )


async def enqueue_review_thanks(
    db: AsyncSession,
    *,
    dedupe: str,
    customer_id: uuid.UUID,
    to_email: str,
    to_name: str,
    context: dict,
) -> bool:
    """Thanks for a submitted review. Optional (`reviews`); once per submission."""
    return await _send(
        db, dedupe, "review_thanks", to_email, to_name, {**context, "name": to_name}, customer_id
    )


async def enqueue_review_added(
    db: AsyncSession, *, dedupe: str, to_email: str, to_name: str, context: dict
) -> None:
    """Tell a customer an admin recorded their emailed feedback as a review. Mandatory: it is a
    record of something done in their name, whatever their email choices."""
    await _send(db, dedupe, "review_added", to_email, to_name, {**context, "name": to_name})


async def enqueue_receipt(
    db: AsyncSession,
    *,
    invoice_id: object,
    to_email: str,
    to_name: str,
    context: dict,
) -> None:
    """Receipt email, atomic with the invoice (outbox row commits or rolls back with it)."""
    await _send(
        db,
        f"invoice:{invoice_id}:receipt",
        "order_receipt",
        to_email,
        to_name,
        {**context, "name": to_name},
    )


async def enqueue_credit_note(
    db: AsyncSession,
    *,
    credit_note_id: object,
    to_email: str,
    to_name: str,
    context: dict,
) -> None:
    await _send(
        db, f"credit-note:{credit_note_id}:issued", "credit_note_issued", to_email, to_name, context
    )


async def enqueue_refund_decision(
    db: AsyncSession,
    *,
    request_id: object,
    approved: bool,
    to_email: str,
    to_name: str,
    context: dict,
) -> None:
    """Tell the customer how their refund request was decided, atomically with the decision.
    One email per request outcome (the dedupe key includes the outcome)."""
    outcome = "approved" if approved else "declined"
    await _send(
        db,
        f"refund-request:{request_id}:{outcome}",
        f"refund_{outcome}",
        to_email,
        to_name,
        context,
    )


async def enqueue_charge_returned(
    db: AsyncSession,
    *,
    review_id: object,
    refund_txn_id: object,
    kind: str,
    to_email: str,
    to_name: str,
    context: dict,
) -> None:
    """Tell the customer an unexpected charge on their card is being returned, atomically with
    the operator's decision. One email per refund decision (a refund the provider fails and an
    operator re-decides gets its own)."""
    _ = kind
    await _send(
        db,
        f"payment-review:{review_id}:{refund_txn_id}",
        "charge_returned",
        to_email,
        to_name,
        context,
    )


async def enqueue_account_email(
    db: AsyncSession,
    *,
    kind: str,
    dedupe: str,
    to_email: str,
    to_name: str,
    **context: object,
) -> None:
    """Account emails (verify, reset, notices). `kind` is the template without its
    `account_` prefix. The outbox row keeps the rendered message, so a link in it is live
    until it expires: keep their lifetimes short.

    `dedupe` decides how often the same event may email: a key built from the thing itself
    (a token row, an account id) sends once, however often it is queued; a key with a random
    suffix (notices of a password change, a lockout, an export) sends every time the event
    happens, which is what those mean."""
    await _send(
        db,
        f"account:{dedupe}",
        f"account_{kind}",
        to_email,
        to_name,
        {"name": to_name, **context},
    )


async def enqueue_staff_alert(
    db: AsyncSession,
    *,
    kind: str,
    dedupe: str,
    **context: object,
) -> int:
    """Tell the owners about work waiting for them (`kind` is the template without its
    `admin_` prefix). Goes to every active owner, or to every active admin when no owner is
    active, so an alert is never lost to an empty list. Returns how many were queued: an
    address the send gate stops (suppressed after a bounce, say) is not counted, and an alert
    nobody could be sent is logged as lost. The message never carries customer text: it points
    at the admin console."""
    from sqlalchemy import select

    from domains.admin.models import ACTIVE, OWNER, Admin

    owners = (
        (
            await db.execute(
                select(Admin)
                .where(Admin.status == ACTIVE, Admin.role == OWNER)
                .order_by(Admin.email)
            )
        )
        .scalars()
        .all()
    )
    recipients = owners or (
        (await db.execute(select(Admin).where(Admin.status == ACTIVE).order_by(Admin.email)))
        .scalars()
        .all()
    )
    queued = 0
    for admin in recipients:
        queued += await enqueue_admin_email(
            db,
            kind=kind,
            dedupe=f"{dedupe}:{admin.id}",
            to_email=admin.email,
            to_name=admin.name,
            **context,
        )
    if recipients and not queued:
        log.warning("notify.staff_alert_lost kind=%s recipients=%d", kind, len(recipients))
    return queued


async def enqueue_admin_email(
    db: AsyncSession,
    *,
    kind: str,
    dedupe: str,
    to_email: str,
    to_name: str,
    **context: object,
) -> bool:
    """Admin console emails (invitation, authenticator changes, sign-in alerts, password recovery). `kind`
    is the template without its `admin_` prefix. True when it was queued (see `_send`)."""
    return await _send(
        db,
        f"admin:{dedupe}",
        f"admin_{kind}",
        to_email,
        to_name,
        {"name": to_name, **context},
    )


async def enqueue_quote_received(
    db: AsyncSession,
    *,
    quote_id: object,
    quote_type: str,
    item_title: str,
    details: str,
    to_email: str,
    to_name: str,
    customer_id: uuid.UUID | None = None,
) -> bool:
    """Confirmation receipt to customer for a submitted quote request."""
    return await _send(
        db,
        f"quote:{quote_id}:received",
        "quote_received",
        to_email,
        to_name,
        {
            "name": to_name,
            "quote_type": quote_type,
            "item_title": item_title,
            "details": details,
        },
        customer_id=customer_id,
    )


async def enqueue_admin_quote_alert(
    db: AsyncSession,
    *,
    quote_id: object,
    quote_type: str,
    item_title: str,
    customer_name: str,
    customer_email: str,
    details: str,
) -> int:
    """Alert staff inboxes about a new quote waiting for review."""
    from core.config import admin_base_url

    return await enqueue_staff_alert(
        db,
        kind="quote_waiting",
        dedupe=f"quote:{quote_id}:staff",
        quote_type=quote_type,
        item_title=item_title,
        customer_name=customer_name,
        customer_email=customer_email,
        details=details,
        link=f"{admin_base_url()}/quotes",
    )


async def enqueue_quote_declined(
    db: AsyncSession,
    *,
    quote_id: object,
    item_title: str,
    customer_message: str | None,
    to_email: str,
    to_name: str,
    customer_id: uuid.UUID | None = None,
) -> bool:
    """Polite notice to customer when a quote cannot be fulfilled."""
    return await _send(
        db,
        f"quote:{quote_id}:declined",
        "quote_declined",
        to_email,
        to_name,
        {
            "name": to_name,
            "item_title": item_title,
            "customer_message": customer_message or "",
        },
        customer_id=customer_id,
    )
