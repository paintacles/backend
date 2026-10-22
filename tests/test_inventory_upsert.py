"""Stock level upserts are set-based: a product's variants are written in a few statements,
however many there are, with the same results as writing them one by one."""

from sqlalchemy import select

from domains.inventory import repository
from domains.inventory import service as inventory_service
from domains.inventory.models import InventoryItem, InventoryLevel, Provider


async def _levels(db, location) -> dict[str, int]:
    rows = await db.execute(
        select(InventoryItem.sku, InventoryLevel.quantity)
        .join(InventoryLevel, InventoryLevel.item_id == InventoryItem.id)
        .where(InventoryLevel.location_id == location.id)
    )
    return dict(rows.all())


async def test_creates_then_updates_levels_and_a_repeated_sku_keeps_its_last_quantity(db):
    await inventory_service.ensure_locations(db)
    location = await repository.get_location(db, Provider("printify"))

    assert await repository.upsert_levels(db, location, [("UP-B", 3), ("UP-A", 999)]) == 2
    assert await _levels(db, location) == {"UP-A": 999, "UP-B": 3}

    touched = await repository.upsert_levels(db, location, [("UP-A", 0), ("UP-C", 5), ("UP-C", 7)])
    assert touched == 3  # every entry counts, as before
    assert await _levels(db, location) == {"UP-A": 0, "UP-B": 3, "UP-C": 7}
    items = (await db.execute(select(InventoryItem.sku))).scalars().all()
    assert sorted(items) == ["UP-A", "UP-B", "UP-C"]  # no duplicate items


async def test_more_skus_than_one_chunk(db):
    await inventory_service.ensure_locations(db)
    location = await repository.get_location(db, Provider("printify"))
    snapshot = [(f"CHUNK-{i:04d}", i) for i in range(repository._UPSERT_CHUNK + 7)]
    assert await repository.upsert_levels(db, location, snapshot) == len(snapshot)
    levels = await _levels(db, location)
    assert len(levels) == len(snapshot) and levels["CHUNK-0506"] == 506
