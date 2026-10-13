"""Webhook data access: dedupe ledger reads/writes, claim listing."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.webhooks.models import ProcessedEvent, ProviderClaim


async def save(db: AsyncSession, *instances: object) -> None:
    db.add_all(instances)
    await db.flush()
    for instance in instances:
        await db.refresh(instance)


async def get_event(db: AsyncSession, provider: str, event_id: str) -> ProcessedEvent | None:
    result = await db.execute(
        select(ProcessedEvent).where(
            ProcessedEvent.provider == provider, ProcessedEvent.event_id == event_id
        )
    )
    return result.scalar_one_or_none()


async def record(
    db: AsyncSession,
    provider: str,
    event_id: str,
    *,
    applied: bool,
    note: str | None = None,
    raw: dict | None = None,
) -> ProcessedEvent:
    event = ProcessedEvent(
        provider=provider, event_id=event_id, applied=applied, note=note, raw=raw or {}
    )
    await save(db, event)
    return event


async def list_claims(db: AsyncSession, limit: int, offset: int) -> tuple[list[ProviderClaim], int]:
    result = await db.execute(
        select(ProviderClaim)
        .order_by(ProviderClaim.created_at.desc(), ProviderClaim.id.desc())
        .limit(limit)
        .offset(offset)
    )
    total = await db.scalar(select(func.count()).select_from(ProviderClaim))
    return list(result.scalars()), total or 0


async def recent_events(
    db: AsyncSession, page: int, page_size: int
) -> tuple[list[ProcessedEvent], int]:
    result = await db.execute(
        select(ProcessedEvent)
        .order_by(ProcessedEvent.created_at.desc(), ProcessedEvent.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    total = await db.scalar(select(func.count()).select_from(ProcessedEvent))
    return list(result.scalars()), total or 0
