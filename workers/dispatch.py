"""Dispatch helper: producers enqueue, runners execute.

Both modes write to the outbox INSIDE the request transaction (atomic with
the order — a rolled-back order never notifies). Worker mode relays outbox
rows to Redis tasks on a schedule; route mode executes them inline on pull.
"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from domains.ops import service as ops_service
from shared.money import format_money
from shared.notify_templates import render


async def _send(
    db: AsyncSession, dedupe: str, template: str, to_email: str, to_name: str, context: dict
) -> None:
    if to_email.endswith("@deleted.invalid"):
        return  # the account was deleted: there is nobody to write to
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
        },
        dedupe_key=dedupe,
    )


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
            "release_at": release_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        },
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
    )


async def enqueue_order_delivered(
    db: AsyncSession, *, order_id: object, order_number: str, to_email: str, to_name: str
) -> None:
    await _send(
        db,
        f"order:{order_id}:delivered",
        "order_delivered",
        to_email,
        to_name,
        {"order_number": order_number},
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


async def enqueue_receipt(
    db: AsyncSession,
    *,
    invoice_id: object,
    to_email: str,
    to_name: str,
    context: dict,
) -> None:
    """Receipt email, atomic with the invoice (outbox row commits or rolls back with it)."""
    subject, html, text = render("order_receipt", {**context, "name": to_name})
    dedupe = f"invoice:{invoice_id}:receipt"
    await ops_service.enqueue(
        db,
        "notify.send_email",
        {
            "dedupe_key": dedupe,
            "to_email": to_email,
            "to_name": to_name,
            "subject": subject,
            "html": html,
            "text": text,
        },
        dedupe_key=dedupe,
    )


async def enqueue_credit_note(
    db: AsyncSession,
    *,
    credit_note_id: object,
    to_email: str,
    to_name: str,
    context: dict,
) -> None:
    subject, html, text = render("credit_note_issued", context)
    dedupe = f"credit-note:{credit_note_id}:issued"
    await ops_service.enqueue(
        db,
        "notify.send_email",
        {
            "dedupe_key": dedupe,
            "to_email": to_email,
            "to_name": to_name,
            "subject": subject,
            "html": html,
            "text": text,
        },
        dedupe_key=dedupe,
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
    subject, html, text = render(f"refund_{outcome}", context)
    dedupe = f"refund-request:{request_id}:{outcome}"
    await ops_service.enqueue(
        db,
        "notify.send_email",
        {
            "dedupe_key": dedupe,
            "to_email": to_email,
            "to_name": to_name,
            "subject": subject,
            "html": html,
            "text": text,
        },
        dedupe_key=dedupe,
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
    subject, html, text = render("charge_returned", context)
    dedupe = f"payment-review:{review_id}:{refund_txn_id}"
    await ops_service.enqueue(
        db,
        "notify.send_email",
        {
            "dedupe_key": dedupe,
            "to_email": to_email,
            "to_name": to_name,
            "subject": subject,
            "html": html,
            "text": text,
        },
        dedupe_key=dedupe,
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
    until it expires: keep their lifetimes short."""
    await _send(
        db,
        f"account:{dedupe}",
        f"account_{kind}",
        to_email,
        to_name,
        {"name": to_name, **context},
    )


async def enqueue_admin_email(
    db: AsyncSession,
    *,
    kind: str,
    dedupe: str,
    to_email: str,
    to_name: str,
    **context: object,
) -> None:
    """Admin console emails (invitation, authenticator re-enrolment, password recovery). `kind`
    is the template without its `admin_` prefix."""
    await _send(
        db,
        f"admin:{dedupe}",
        f"admin_{kind}",
        to_email,
        to_name,
        {"name": to_name, **context},
    )
