"""Notification send logic: claim the dedupe key first, send second.

should_send inserts a FAILED placeholder row; concurrent senders collide
on the unique constraint and exactly one wins. Winners send, then flip to
SENT; losers (and replays) skip. Failed sends raise so taskiq retries with
backoff; the placeholder keeps the retry sendable.

Honesty note: a crash between vendor-send and mark_sent can duplicate one
email on retry (taskiq is at-least-once; SendPulse SMTP takes no idempotency
key). Concurrent double-sends are impossible; crash-window duplicates are
possible but rare, and email duplicates are benign — unlike money, which is
why checkout uses DB-enforced idempotency instead of this pattern.
"""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domains.notify.models import NotificationLog, NotificationStatus
from shared.notify import EmailMessage, NotificationPort


async def should_send(db: AsyncSession, channel: str, dedupe_key: str) -> bool:
    existing = (
        await db.execute(
            select(NotificationLog).where(
                NotificationLog.channel == channel, NotificationLog.dedupe_key == dedupe_key
            )
        )
    ).scalar_one_or_none()
    if existing is not None and existing.status == NotificationStatus.SENT:
        return False
    if existing is None:
        try:
            db.add(
                NotificationLog(
                    channel=channel,
                    dedupe_key=dedupe_key,
                    status=NotificationStatus.FAILED,
                    error="claimed",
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
) -> str | None:
    """Sends once per key. Returns provider ref, or None when skipped."""
    if not await should_send(db, "email", dedupe_key):
        return None
    ref = await port.send_email(EmailMessage(to_email, to_name, subject, html, text))
    await mark_sent(db, "email", dedupe_key, ref)
    return ref
