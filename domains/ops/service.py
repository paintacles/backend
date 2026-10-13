"""Ops logic: dead-letter upsert, outbox enqueue/claim/complete.

Claim uses SELECT … FOR UPDATE SKIP LOCKED: concurrent pullers never take
the same row, and a crashed claim stays CLAIMED (never silently requeued —
operators re-drive explicitly).
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.ops.models import DeadLetter, OutboxStatus, TaskOutbox


async def record_failure(
    db: AsyncSession, task_name: str, dedupe_key: str, error: str, payload: dict | None = None
) -> DeadLetter:
    result = await db.execute(
        select(DeadLetter).where(
            DeadLetter.task_name == task_name, DeadLetter.dedupe_key == dedupe_key
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        row = DeadLetter(
            task_name=task_name,
            dedupe_key=dedupe_key,
            attempts=1,
            last_error=error[:2048],
            payload=payload or {},
        )
        db.add(row)
    else:
        row.attempts += 1
        row.last_error = error[:2048]
        if payload is not None:
            row.payload = payload
    await db.flush()
    await db.refresh(row)
    return row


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


async def complete(db: AsyncSession, outbox_id: UUID, ok: bool, error: str | None = None) -> None:
    row = await db.get(TaskOutbox, outbox_id)
    if row is None:
        return
    row.status = OutboxStatus.DONE if ok else OutboxStatus.FAILED
    if error:
        await record_failure(
            db, f"outbox:{row.task_name}", row.dedupe_key or str(row.id), error, row.payload
        )
