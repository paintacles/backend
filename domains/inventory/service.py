"""Inventory logic: locations are seeded facts, levels are synced snapshots.

Unknown providers fail fast; unknown SKUs materialize as items (POD catalogs
gain SKUs from the provider side). Availability sums across locations.
"""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from domains.inventory import repository
from domains.inventory.errors import LocationMissingError, UnknownProviderError
from domains.inventory.models import Location, Provider
from domains.inventory.schemas import LevelSnapshot


async def ensure_locations(db: AsyncSession) -> list[Location]:
    """Seed one location per provider. Idempotent — safe to run every boot."""
    out = []
    for provider in Provider:
        location = await repository.get_location(db, provider)
        if location is None:
            location = Location(provider=provider, display_name=provider.value.title())
            await repository.save(db, location)
        out.append(location)
    return out


async def sync_levels(db: AsyncSession, provider_raw: str, snapshot: list[LevelSnapshot]) -> int:
    try:
        provider = Provider(provider_raw)
    except ValueError as exc:
        raise UnknownProviderError(provider_raw) from exc
    location = await repository.get_location(db, provider)
    if location is None:
        raise LocationMissingError(provider)
    # Bounded batch: callers chunk (plan: explicit limit/offset discipline).
    return await repository.upsert_levels(db, location, [(s.sku, s.quantity) for s in snapshot])


async def availability(db: AsyncSession, sku: str) -> tuple[int, dict[str, int]]:
    return await repository.availability(db, sku)


async def levels(db: AsyncSession, sku: str) -> list[tuple[str, int, datetime]]:
    rows = await repository.levels_for_sku(db, sku)
    return [(provider.value, qty, updated) for provider, qty, updated in rows]
