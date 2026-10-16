"""Fulfillment data access."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.fulfillment.models import Fulfillment, ProviderVariantMap


async def save(db: AsyncSession, *instances: object) -> None:
    db.add_all(instances)
    await db.flush()
    for instance in instances:
        await db.refresh(instance)


async def get_for_order(db: AsyncSession, order_id: UUID) -> Fulfillment | None:
    result = await db.execute(select(Fulfillment).where(Fulfillment.order_id == order_id))
    return result.scalar_one_or_none()


async def get_by_provider_id(
    db: AsyncSession, provider: str, provider_order_id: str
) -> Fulfillment | None:
    result = await db.execute(
        select(Fulfillment).where(
            Fulfillment.provider == provider,
            Fulfillment.provider_order_id == provider_order_id,
        )
    )
    return result.scalar_one_or_none()


async def get_map(db: AsyncSession, variant_id: UUID, provider: str) -> ProviderVariantMap | None:
    result = await db.execute(
        select(ProviderVariantMap).where(
            ProviderVariantMap.variant_id == variant_id,
            ProviderVariantMap.provider == provider,
        )
    )
    return result.scalar_one_or_none()


async def list_maps(db: AsyncSession, variant_ids: list[UUID]) -> list[ProviderVariantMap]:
    """All provider mappings for a set of variants in one query (publish gate)."""
    if not variant_ids:
        return []
    rows = await db.execute(
        select(ProviderVariantMap).where(ProviderVariantMap.variant_id.in_(variant_ids))
    )
    return list(rows.scalars())


async def upsert_map(
    db: AsyncSession,
    variant_id: UUID,
    provider: str,
    provider_variant_id: str,
    print_files: dict,
    provider_refs: dict | None = None,
) -> ProviderVariantMap:
    """Create or update a mapping. `provider_refs` is only written when given, so an
    admin editing print files never wipes what the provider sync recorded."""
    existing = await get_map(db, variant_id, provider)
    if existing is None:
        row = ProviderVariantMap(
            variant_id=variant_id,
            provider=provider,
            provider_variant_id=provider_variant_id,
            print_files=print_files,
            provider_refs=provider_refs or {},
        )
        await save(db, row)
        return row
    existing.provider_variant_id = provider_variant_id
    existing.print_files = print_files
    if provider_refs is not None:
        existing.provider_refs = provider_refs
    await save(db, existing)
    return existing


async def set_refs(db: AsyncSession, row: ProviderVariantMap, provider_refs: dict) -> bool:
    """Record provider refs on an existing mapping without touching print files.
    Returns whether anything changed (a no-op write is skipped)."""
    if (row.provider_refs or {}) == provider_refs:
        return False
    row.provider_refs = provider_refs
    await save(db, row)
    return True
