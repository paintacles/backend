"""Dispatch helper: producers enqueue, runners execute.

Both modes write to the outbox INSIDE the request transaction (atomic with
the order — a rolled-back order never notifies). Worker mode relays outbox
rows to Redis tasks on a schedule; route mode executes them inline on pull.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from domains.ops import service as ops_service
from shared.notify_templates import render


async def enqueue_order_confirmation(
    db: AsyncSession,
    *,
    order_id: object,
    order_number: str,
    total_minor: int,
    to_email: str,
    to_name: str,
) -> None:
    subject, html, text = render(
        "order_confirmation",
        {"order_number": order_number, "name": to_name, "total": str(total_minor)},
    )
    dedupe = f"order:{order_id}:confirmation"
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
