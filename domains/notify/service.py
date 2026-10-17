"""Notification send logic: claim the dedupe key first, send second.

should_send inserts a CLAIMED placeholder row; concurrent senders collide
on the unique constraint and exactly one wins. Winners send, then flip to
SENT; losers (and replays) skip. Failed sends raise so taskiq retries with
backoff; the claim stays sendable (CLAIMED or FAILED) so the retry goes out.

Honesty note: a crash between vendor-send and mark_sent can duplicate one
email on retry (taskiq is at-least-once; Brevo SMTP takes no idempotency
key). Concurrent double-sends are impossible; crash-window duplicates are
possible but rare, and email duplicates are benign — unlike money, which is
why checkout uses DB-enforced idempotency instead of this pattern.

Who may be written to is decided before anything is queued (skip_reason): an address the
provider told us is dead or complained is never written to again, and a customer's choices
switch optional categories off. Mandatory mail (money trail, account security, admin) ignores
choices, because its absence breaks the account, not just the inbox.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domains.customers.models import Customer
from domains.notify.models import (
    CustomerEmailPreference,
    EmailSuppression,
    NotificationLog,
    NotificationStatus,
    SuppressionReason,
)
from domains.notify.registry import CATEGORY_DEFAULTS, MARKETING, TEMPLATE_META
from shared.notify import EmailMessage, NotificationPort, NotifyError

# What the provider's event names mean for the address. Everything not listed here (opens,
# clicks, soft bounces, deferrals) only updates the ledger row's last_event.
_SUPPRESSING_EVENTS: dict[str, SuppressionReason] = {
    "hard_bounce": SuppressionReason.HARD_BOUNCE,
    "invalid_email": SuppressionReason.HARD_BOUNCE,
    "blocked": SuppressionReason.BLOCKED,
    "spam": SuppressionReason.COMPLAINT,
    "unsubscribe": SuppressionReason.UNSUBSCRIBE,
}
_BOUNCE_EVENTS = frozenset({"hard_bounce", "invalid_email", "blocked"})


def normalize_email(address: str) -> str:
    return address.strip().lower()


async def _get_log(db: AsyncSession, channel: str, dedupe_key: str) -> NotificationLog | None:
    return (
        await db.execute(
            select(NotificationLog).where(
                NotificationLog.channel == channel, NotificationLog.dedupe_key == dedupe_key
            )
        )
    ).scalar_one_or_none()


async def should_send(db: AsyncSession, channel: str, dedupe_key: str) -> bool:
    existing = await _get_log(db, channel, dedupe_key)
    if existing is not None and existing.status == NotificationStatus.SENT:
        return False
    if existing is None:
        try:
            db.add(
                NotificationLog(
                    channel=channel, dedupe_key=dedupe_key, status=NotificationStatus.CLAIMED
                )
            )
            await db.flush()
        except IntegrityError:
            await db.rollback()
            return False  # lost the race: the other sender owns this key
    return True


async def mark_sent(db: AsyncSession, channel: str, dedupe_key: str, provider_ref: str) -> None:
    row = (
        await db.execute(
            select(NotificationLog).where(
                NotificationLog.channel == channel, NotificationLog.dedupe_key == dedupe_key
            )
        )
    ).scalar_one()
    row.status = NotificationStatus.SENT
    row.provider_ref = provider_ref
    row.error = None
    await db.flush()
    await db.refresh(row)


def failure_label(exc: BaseException) -> str:
    """What the ledger keeps of a failed send. NotifyError messages are written to carry no
    recipient or body (status and provider code only); anything else is reduced to its type."""
    if isinstance(exc, NotifyError):
        return str(exc)[:200]
    return type(exc).__name__


async def mark_failed(db: AsyncSession, channel: str, dedupe_key: str, error: str) -> None:
    """Record that the send raised. The row stays sendable, so the retry goes out."""
    row = await _get_log(db, channel, dedupe_key)
    if row is None or row.status == NotificationStatus.SENT:
        return
    row.status = NotificationStatus.FAILED
    row.error = error[:1000]
    await db.flush()


async def send_email(
    db: AsyncSession,
    port: NotificationPort,
    *,
    dedupe_key: str,
    to_email: str,
    to_name: str,
    subject: str,
    html: str,
    text: str,
    unsubscribe_url: str | None = None,
) -> str | None:
    """Sends once per key. Returns provider ref, or None when skipped."""
    if not await should_send(db, "email", dedupe_key):
        return None
    ref = await port.send_email(
        EmailMessage(to_email, to_name, subject, html, text, unsubscribe_url=unsubscribe_url)
    )
    await mark_sent(db, "email", dedupe_key, ref)
    return ref


# ---------------------------------------------------------------------------------------------
# Suppression: addresses we must not write to again
# ---------------------------------------------------------------------------------------------


async def get_suppression(db: AsyncSession, email: str) -> EmailSuppression | None:
    return (
        await db.execute(
            select(EmailSuppression).where(EmailSuppression.email == normalize_email(email))
        )
    ).scalar_one_or_none()


async def suppress(
    db: AsyncSession, email: str, reason: SuppressionReason, source_ref: str | None
) -> bool:
    """Add the address, or strengthen an existing UNSUBSCRIBE into a delivery-level reason.
    Returns True when a row was created. Safe under concurrent events for one address."""
    address = normalize_email(email)
    existing = await get_suppression(db, address)
    if existing is not None:
        if (
            existing.reason == SuppressionReason.UNSUBSCRIBE
            and reason != SuppressionReason.UNSUBSCRIBE
        ):
            existing.reason = reason
            existing.source_ref = source_ref
            await db.flush()
        return False
    try:
        async with db.begin_nested():
            db.add(EmailSuppression(email=address, reason=reason, source_ref=source_ref))
    except IntegrityError:
        return False  # a concurrent event for the same address won; its row stands
    return True


async def list_suppressions(
    db: AsyncSession, *, limit: int, offset: int, email: str | None = None
) -> tuple[list[EmailSuppression], int]:
    query = select(EmailSuppression)
    count = select(func.count()).select_from(EmailSuppression)
    if email:
        needle = normalize_email(email)
        query = query.where(EmailSuppression.email == needle)
        count = count.where(EmailSuppression.email == needle)
    rows = (
        await db.execute(
            query.order_by(EmailSuppression.created_at.desc(), EmailSuppression.id)
            .limit(limit)
            .offset(offset)
        )
    ).scalars()
    return list(rows), (await db.execute(count)).scalar_one()


async def lift_suppression(db: AsyncSession, suppression_id: uuid.UUID) -> EmailSuppression | None:
    """An operator's decision, never automatic. Returns the removed row, or None if unknown."""
    row = await db.get(EmailSuppression, suppression_id)
    if row is None:
        return None
    await db.delete(row)
    await db.flush()
    return row


# ---------------------------------------------------------------------------------------------
# Preferences: which optional categories a customer receives
# ---------------------------------------------------------------------------------------------


def optional_categories() -> tuple[str, ...]:
    return tuple(CATEGORY_DEFAULTS)


async def category_enabled(db: AsyncSession, customer_id: uuid.UUID | None, category: str) -> bool:
    default = CATEGORY_DEFAULTS[category]
    if customer_id is None:
        return default
    if category == MARKETING:
        value = (
            await db.execute(select(Customer.marketing_emails).where(Customer.id == customer_id))
        ).scalar_one_or_none()
        return bool(value)
    stored = (
        await db.execute(
            select(CustomerEmailPreference.enabled).where(
                CustomerEmailPreference.customer_id == customer_id,
                CustomerEmailPreference.category == category,
            )
        )
    ).scalar_one_or_none()
    return default if stored is None else stored


async def customer_preferences(db: AsyncSession, customer_id: uuid.UUID) -> dict[str, bool]:
    return {c: await category_enabled(db, customer_id, c) for c in optional_categories()}


async def set_category(
    db: AsyncSession, customer_id: uuid.UUID, category: str, enabled: bool
) -> None:
    """Stores a choice for a non-marketing optional category. A choice equal to the default is
    stored as no row, keeping the table to what differs. Marketing lives on the customer row
    (see customers.service.update_email_preferences)."""
    if category not in CATEGORY_DEFAULTS or category == MARKETING:
        raise ValueError(f"not a stored preference category: {category}")
    row = (
        await db.execute(
            select(CustomerEmailPreference).where(
                CustomerEmailPreference.customer_id == customer_id,
                CustomerEmailPreference.category == category,
            )
        )
    ).scalar_one_or_none()
    if enabled == CATEGORY_DEFAULTS[category]:
        if row is not None:
            await db.delete(row)
            await db.flush()
        return
    if row is not None:
        row.enabled = enabled
        await db.flush()
        return
    try:
        async with db.begin_nested():
            db.add(
                CustomerEmailPreference(customer_id=customer_id, category=category, enabled=enabled)
            )
    except IntegrityError:
        # A concurrent request stored the same choice first: apply ours over it.
        row = (
            await db.execute(
                select(CustomerEmailPreference).where(
                    CustomerEmailPreference.customer_id == customer_id,
                    CustomerEmailPreference.category == category,
                )
            )
        ).scalar_one()
        row.enabled = enabled
        await db.flush()


async def skip_reason(
    db: AsyncSession, *, template: str, to_email: str, customer_id: uuid.UUID | None
) -> str | None:
    """Why this message must not be queued, or None to queue it."""
    meta = TEMPLATE_META.get(template)
    if meta is None:
        raise ValueError(f"unknown template: {template}")
    suppression = await get_suppression(db, to_email)
    if suppression is not None and (
        suppression.reason != SuppressionReason.UNSUBSCRIBE or not meta.mandatory
    ):
        return f"suppressed:{suppression.reason.value}"
    if not meta.mandatory and not await category_enabled(db, customer_id, meta.category):
        return f"preference:{meta.category}"
    return None


# ---------------------------------------------------------------------------------------------
# Provider feedback
# ---------------------------------------------------------------------------------------------


async def record_provider_event(
    db: AsyncSession,
    *,
    event: str,
    provider_ref: str | None,
    email: str | None,
) -> str:
    """Applies one delivery event from the provider. Idempotent: the same event twice leaves the
    same state. Returns what happened (`updated`, `suppressed`, `ignored`) for the caller's log."""
    event = event.strip().lower()
    outcome = "ignored"
    if provider_ref:
        bare = provider_ref.strip().strip("<>")
        row = (
            (
                await db.execute(
                    select(NotificationLog).where(
                        NotificationLog.provider_ref.in_([provider_ref.strip(), bare, f"<{bare}>"])
                    )
                )
            )
            .scalars()
            .first()
        )
        if row is not None:
            now = datetime.now(UTC)
            if event == "delivered":
                if row.bounced_at is None:
                    row.delivered_at = row.delivered_at or now
                    row.last_event = event
            elif event in _BOUNCE_EVENTS:
                row.bounced_at = row.bounced_at or now
                row.last_event = event
            elif row.bounced_at is None:
                row.last_event = event[:32]
            await db.flush()
            outcome = "updated"
    reason = _SUPPRESSING_EVENTS.get(event)
    if reason is not None and email:
        await suppress(db, email, reason, provider_ref)
        outcome = "suppressed"
    return outcome
