"""Collection changes serialize on the collection row (SQLite ignores FOR UPDATE).

Runs only against Postgres (PAINT_TEST_DB_URL=postgresql+asyncpg://...). These tests commit
for real from separate sessions, so each cleans up its own rows.
"""

import asyncio
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.catalog import service
from domains.catalog.errors import ProductIsExcludedError, ProductIsPinnedError
from domains.catalog.models import Collection, CollectionExclusion, CollectionMember, Product
from domains.catalog.schemas import CollectionCreate, CollectionUpdate

URL = os.environ.get("PAINT_TEST_DB_URL", "")

pytestmark = pytest.mark.skipif(
    not URL.startswith("postgresql"), reason="needs Postgres (row locks)"
)


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    collections: list[uuid.UUID] = []
    products: list[uuid.UUID] = []

    async def make_product() -> uuid.UUID:
        async with factory() as s:
            product = Product(slug=f"race-{uuid.uuid4().hex[:10]}", title="T")
            s.add(product)
            await s.commit()
            products.append(product.id)
            return product.id

    async def make_collection(
        pinned: int = 0, rule: dict | None = None
    ) -> tuple[uuid.UUID, list[uuid.UUID]]:
        async with factory() as s:
            collection = await service.create_collection(
                s, CollectionCreate(slug=f"race-{uuid.uuid4().hex[:8]}", title="Race", rule=rule)
            )
            collections.append(collection.id)
            ids = []
            for _ in range(pinned):
                product = Product(slug=f"race-{uuid.uuid4().hex[:10]}", title="T")
                s.add(product)
                await s.flush()
                products.append(product.id)
                await service.add_member(s, collection.id, product.id)
                ids.append(product.id)
            await s.commit()
            return collection.id, ids

    yield factory, make_collection, make_product

    async with factory() as s:
        await s.execute(delete(Collection).where(Collection.id.in_(collections)))
        await s.execute(delete(Product).where(Product.id.in_(products)))
        await s.commit()
    await engine.dispose()


async def _blocked(task: asyncio.Task, seconds: float = 0.6) -> bool:
    done, _ = await asyncio.wait({task}, timeout=seconds)
    return not done


async def test_two_edits_to_one_collection_run_one_after_the_other(world):
    factory, make_collection, _ = world
    cid, _ = await make_collection()

    first = factory()
    await service.update_collection(first, cid, CollectionUpdate(title="First"))  # lock held

    async def second_edit():
        async with factory() as s:
            await service.update_collection(s, cid, CollectionUpdate(slug="second-slug"))
            await s.commit()

    waiting = asyncio.create_task(second_edit())
    assert await _blocked(waiting)  # the second edit waits for the first to finish
    await first.commit()
    await first.close()
    await asyncio.wait_for(waiting, timeout=5)

    async with factory() as s:
        row = (await s.execute(select(Collection).where(Collection.id == cid))).scalar_one()
    assert (row.title, row.slug) == ("First", "second-slug")  # neither edit was lost


async def test_two_reorders_never_interleave(world):
    factory, make_collection, _ = world
    cid, ids = await make_collection(pinned=3)
    a, b, c = ids

    first = factory()
    await service.reorder_members(first, cid, [c, b, a])  # lock held

    async def second_reorder():
        async with factory() as s:
            await service.reorder_members(s, cid, [b, a, c])
            await s.commit()

    waiting = asyncio.create_task(second_reorder())
    assert await _blocked(waiting)
    await first.commit()
    await first.close()
    await asyncio.wait_for(waiting, timeout=5)

    async with factory() as s:
        rows = (
            await s.execute(
                select(CollectionMember.product_id, CollectionMember.position)
                .where(CollectionMember.collection_id == cid)
                .order_by(CollectionMember.position)
            )
        ).all()
    assert [(pid, pos) for pid, pos in rows] == [(b, 0), (a, 1), (c, 2)]  # the later one wins whole


async def test_a_delete_waits_for_a_reorder_and_then_removes_everything(world):
    factory, make_collection, _ = world
    cid, ids = await make_collection(pinned=2)

    first = factory()
    await service.reorder_members(first, cid, list(reversed(ids)))  # lock held

    async def delete_it():
        async with factory() as s:
            await service.delete_collection(s, cid)
            await s.commit()

    waiting = asyncio.create_task(delete_it())
    assert await _blocked(waiting)
    await first.commit()
    await first.close()
    await asyncio.wait_for(waiting, timeout=5)

    async with factory() as s:
        assert (await s.execute(select(Collection).where(Collection.id == cid))).first() is None
        pins = await s.execute(
            select(CollectionMember).where(CollectionMember.collection_id == cid)
        )
        assert pins.first() is None


_RULE = {"match": "all", "conditions": [{"field": "tag", "op": "equals", "value": "x"}]}


async def test_pinning_waits_for_a_concurrent_exclusion_and_is_then_refused(world):
    factory, make_collection, make_product = world
    cid, _ = await make_collection(rule=_RULE)
    pid = await make_product()

    first = factory()
    await service.exclude_product(first, cid, pid)  # lock held, exclusion not yet committed

    async def pin():
        async with factory() as s:
            await service.add_member(s, cid, pid)

    waiting = asyncio.create_task(pin())
    assert await _blocked(waiting)
    await first.commit()
    await first.close()
    with pytest.raises(ProductIsExcludedError):
        await asyncio.wait_for(waiting, timeout=5)

    async with factory() as s:
        pins = await s.execute(select(CollectionMember).where(CollectionMember.product_id == pid))
        assert pins.first() is None  # never both


async def test_excluding_waits_for_a_concurrent_pin_and_is_then_refused(world):
    factory, make_collection, make_product = world
    cid, _ = await make_collection(rule=_RULE)
    pid = await make_product()

    first = factory()
    await service.add_member(first, cid, pid)  # lock held, pin not yet committed

    async def exclude():
        async with factory() as s:
            await service.exclude_product(s, cid, pid)

    waiting = asyncio.create_task(exclude())
    assert await _blocked(waiting)
    await first.commit()
    await first.close()
    with pytest.raises(ProductIsPinnedError):
        await asyncio.wait_for(waiting, timeout=5)

    async with factory() as s:
        found = await s.execute(
            select(CollectionExclusion).where(CollectionExclusion.product_id == pid)
        )
        assert found.first() is None
