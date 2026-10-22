"""Inventory data access. Sync is chunked upsert with deterministic order."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.inventory.models import InventoryItem, InventoryLevel, Location, Provider


async def get_location(db: AsyncSession, provider: Provider) -> Location | None:
    result = await db.execute(select(Location).where(Location.provider == provider))
    return result.scalar_one_or_none()


async def list_locations(db: AsyncSession) -> list[Location]:
    result = await db.execute(select(Location).order_by(Location.provider))
    return list(result.scalars())


async def save(db: AsyncSession, *instances: object) -> None:
    db.add_all(instances)
    await db.flush()
    for instance in instances:
        await db.refresh(instance)


# Big enough for any product's variants, small enough for SQLite's bound-parameter limit.
_UPSERT_CHUNK = 500


async def upsert_levels(
    db: AsyncSession, location: Location, snapshot: list[tuple[str, int]]
) -> int:
    """Insert-or-update one snapshot. Sorted input → deterministic write order.

    Set-based per chunk (one read of the items, one of their levels, one flush) rather than
    several statements per SKU: a product's variants arrive together, and on a remote database
    each round trip costs far more than the rows it carries."""
    ordered = sorted(snapshot)
    for start in range(0, len(ordered), _UPSERT_CHUNK):
        # A SKU listed twice keeps its last quantity, as the one-at-a-time loop did.
        wanted = dict(ordered[start : start + _UPSERT_CHUNK])
        items = {
            item.sku: item
            for item in (
                await db.execute(select(InventoryItem).where(InventoryItem.sku.in_(wanted)))
            ).scalars()
        }
        created = [InventoryItem(sku=sku) for sku in wanted if sku not in items]
        if created:
            db.add_all(created)
            await db.flush()
            items.update({item.sku: item for item in created})
        levels = {
            level.item_id: level
            for level in (
                await db.execute(
                    select(InventoryLevel).where(
                        InventoryLevel.location_id == location.id,
                        InventoryLevel.item_id.in_([items[sku].id for sku in wanted]),
                    )
                )
            ).scalars()
        }
        for sku, quantity in wanted.items():
            item = items[sku]
            level = levels.get(item.id)
            if level is None:
                db.add(InventoryLevel(item_id=item.id, location_id=location.id, quantity=quantity))
            else:
                level.quantity = quantity
    await db.flush()
    return len(ordered)


async def availability(db: AsyncSession, sku: str) -> tuple[int, dict[str, int]]:
    rows = (
        await db.execute(
            select(Location.provider, InventoryLevel.quantity)
            .join(InventoryLevel, InventoryLevel.location_id == Location.id)
            .join(InventoryItem, InventoryItem.id == InventoryLevel.item_id)
            .where(InventoryItem.sku == sku)
        )
    ).all()
    by_provider = {provider.value: qty for provider, qty in rows}
    return sum(by_provider.values()), by_provider


async def levels_for_sku(db: AsyncSession, sku: str) -> list[tuple[Provider, int, datetime]]:
    rows = (
        await db.execute(
            select(Location.provider, InventoryLevel.quantity, InventoryLevel.updated_at)
            .join(InventoryLevel, InventoryLevel.location_id == Location.id)
            .join(InventoryItem, InventoryItem.id == InventoryLevel.item_id)
            .where(InventoryItem.sku == sku)
        )
    ).all()
    return [(provider, qty, updated) for provider, qty, updated in rows]


async def get_item_id(db: AsyncSession, sku: str) -> UUID | None:
    return (
        await db.execute(select(InventoryItem.id).where(InventoryItem.sku == sku))
    ).scalar_one_or_none()
