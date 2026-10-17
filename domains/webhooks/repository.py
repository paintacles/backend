"""Webhook data access: dedupe ledger reads/writes, claim listing."""

import hashlib
import json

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


MAX_RAW_BYTES = 16_384  # what one webhook row may keep of the body it arrived with


def bounded_raw(raw: dict | None) -> dict:
    """The body to store: whole when small, else a fingerprint. A webhook body is the sender's
    to size, and an event with no order to confirm against is recorded without any other check,
    so what we keep per event has a ceiling. Dedupe and dispatch use the parsed event, never
    this copy."""
    if not raw:
        return {}
    encoded = json.dumps(raw, separators=(",", ":"), default=str).encode()
    if len(encoded) <= MAX_RAW_BYTES:
        return raw
    return {"truncated": True, "bytes": len(encoded), "sha256": hashlib.sha256(encoded).hexdigest()}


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
        provider=provider, event_id=event_id, applied=applied, note=note, raw=bounded_raw(raw)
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
