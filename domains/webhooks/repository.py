"""Webhook data access: dedupe ledger reads/writes, claim listing."""

from sqlalchemy import select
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


async def list_claims(db: AsyncSession, limit: int, offset: int) -> list[ProviderClaim]:
    result = await db.execute(
        select(ProviderClaim)
        .order_by(ProviderClaim.created_at.desc(), ProviderClaim.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars())


async def recent_events(db: AsyncSession, limit: int) -> list[ProcessedEvent]:
    result = await db.execute(
        select(ProcessedEvent)
        .order_by(ProcessedEvent.created_at.desc(), ProcessedEvent.id.desc())
        .limit(limit)
    )
    return list(result.scalars())
