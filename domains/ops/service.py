"""Ops logic: dead-letter upsert, outbox enqueue/claim/complete.

Claim uses SELECT … FOR UPDATE SKIP LOCKED: concurrent pullers never take
the same row, and a crashed claim stays CLAIMED (never silently requeued —
operators re-drive explicitly).
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domains.ops.models import DeadLetter, OutboxStatus, TaskOutbox
from shared.notify import mask_email


async def _find(db: AsyncSession, task_name: str, dedupe_key: str) -> DeadLetter | None:
    """Fetch (and row-lock, on databases that lock) the dead letter for this task and key."""
    result = await db.execute(
        select(DeadLetter)
        .where(DeadLetter.task_name == task_name, DeadLetter.dedupe_key == dedupe_key)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def record_failure(
    db: AsyncSession, task_name: str, dedupe_key: str, error: str, payload: dict | None = None
) -> DeadLetter:
    """Upsert by (task, key). Safe under concurrency: two sweeps alerting on the same stuck
    item both succeed (the one that loses the insert race updates the winner's row), so an
    alert can never crash the batch that raised it."""
    row = await _find(db, task_name, dedupe_key)
    if row is None:
        try:
            async with db.begin_nested():
                row = DeadLetter(
                    task_name=task_name,
                    dedupe_key=dedupe_key,
                    attempts=1,
                    last_error=error[:2048],
                    payload=payload or {},
                )
                db.add(row)
                await db.flush()
        except IntegrityError:
            row = await _find(db, task_name, dedupe_key)  # lost the race: the row exists now
            if row is None:
                raise
        else:
            await db.refresh(row)
            return row
    row.attempts += 1
    row.last_error = error[:2048]
    if payload is not None:
        row.payload = payload
    await db.flush()
    await db.refresh(row)
    return row


async def clear_failure(db: AsyncSession, task_name: str, dedupe_key: str) -> None:
    """The item finally succeeded: its dead letter no longer describes anything broken."""
    await db.execute(
        delete(DeadLetter).where(
            DeadLetter.task_name == task_name, DeadLetter.dedupe_key == dedupe_key
        )
    )


async def count_recent_failures(db: AsyncSession, task_name: str, since: datetime) -> int:
    """Dead letters for a task touched since `since` (a failure or another failed attempt)."""
    return (
        await db.scalar(
            select(func.count())
            .select_from(DeadLetter)
            .where(DeadLetter.task_name == task_name, DeadLetter.updated_at >= since)
        )
    ) or 0


async def enqueue(
    db: AsyncSession,
    task_name: str,
    payload: dict,
    dedupe_key: str | None = None,
    run_at: datetime | None = None,
) -> TaskOutbox:
    row = TaskOutbox(
        task_name=task_name,
        dedupe_key=dedupe_key,
        payload=payload,
        run_at=run_at or datetime.now(UTC),
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def enqueue_once(
    db: AsyncSession, task_name: str, payload: dict, dedupe_key: str
) -> TaskOutbox | None:
    """Enqueue unless an unfinished row with this dedupe key already exists (the outbox has
    no unique constraint, so repeated triggers would otherwise queue duplicates)."""
    pending = await db.scalar(
        select(TaskOutbox.id)
        .where(
            TaskOutbox.task_name == task_name,
            TaskOutbox.dedupe_key == dedupe_key,
            TaskOutbox.status.in_((OutboxStatus.PENDING, OutboxStatus.CLAIMED)),
        )
        .limit(1)
    )
    if pending is not None:
        return None
    return await enqueue(db, task_name, payload, dedupe_key=dedupe_key)


async def claim_due(db: AsyncSession, worker_id: str, limit: int = 10) -> list[TaskOutbox]:
    now = datetime.now(UTC)
    result = await db.execute(
        select(TaskOutbox)
        .where(TaskOutbox.status == OutboxStatus.PENDING, TaskOutbox.run_at <= now)
        .order_by(TaskOutbox.run_at, TaskOutbox.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    rows = list(result.scalars())
    for row in rows:
        row.status = OutboxStatus.CLAIMED
        row.claimed_by = worker_id
    if rows:
        await db.flush()
    return rows


def _failure_payload(task_name: str, payload: dict) -> dict:
    """What the dead letter keeps of a failed task. An email task carries the whole rendered
    message (recipient, text, live links); the dead letter is an operator's alert list and is
    never replayed from, so it keeps a masked recipient and the subject only."""
    if task_name != "notify.send_email":
        return payload
    return {
        "dedupe_key": payload.get("dedupe_key"),
        "to": mask_email(str(payload.get("to_email", ""))),
        "subject": payload.get("subject"),
    }


async def complete(db: AsyncSession, outbox_id: UUID, ok: bool, error: str | None = None) -> None:
    row = await db.get(TaskOutbox, outbox_id)
    if row is None:
        return
    row.status = OutboxStatus.DONE if ok else OutboxStatus.FAILED
    if error:
        await record_failure(
            db,
            f"outbox:{row.task_name}",
            row.dedupe_key or str(row.id),
            error,
            _failure_payload(row.task_name, row.payload),
        )


async def forget_recipient(db: AsyncSession, email: str) -> int:
    """Drop the finished and failed-for-good email tasks addressed to someone who deleted their
    account (their rendered messages hold their name and address). Unsent ones stay until they
    go out."""
    result = await db.execute(
        delete(TaskOutbox).where(
            TaskOutbox.task_name == "notify.send_email",
            TaskOutbox.status.in_((OutboxStatus.DONE, OutboxStatus.FAILED)),
            TaskOutbox.payload["to_email"].as_string() == email,
        )
    )
    return result.rowcount or 0


async def purge_finished(db: AsyncSession, older_than: timedelta) -> int:
    """Outbox rows that are over have done their job; the rendered emails in them (some carrying
    live links until they expire) should not be kept. Over means done, or failed for good: a
    failed row past the retention window is long past every link's lifetime, and its failure
    already lives in the dead letters. Pending and claimed rows are live work and stay."""
    cutoff = datetime.now(UTC) - older_than
    result = await db.execute(
        delete(TaskOutbox).where(
            TaskOutbox.status.in_((OutboxStatus.DONE, OutboxStatus.FAILED)),
            TaskOutbox.updated_at < cutoff,
        )
    )
    return result.rowcount or 0
