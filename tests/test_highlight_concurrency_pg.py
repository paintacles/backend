"""Archiving a product and replacing the highlights at the same moment never leaves an archived
product highlighted (the archive and the replacement lock the product row against each other).

Runs only against Postgres. These tests commit for real from separate sessions.
"""

import asyncio
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.catalog import highlight_service, service
from domains.catalog.errors import (
    HighlightProductsError,
    IllegalStatusTransitionError,
    ProductInHighlightsError,
)
from domains.catalog.models import Product, ProductStatus, StoreHighlight

URL = os.environ.get("PAINT_TEST_DB_URL", "")

pytestmark = pytest.mark.skipif(
    not URL.startswith("postgresql"), reason="needs Postgres (row locks)"
)


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    made: list[uuid.UUID] = []

    async def make_product() -> uuid.UUID:
        async with factory() as s:
            product = Product(
                slug=f"race-{uuid.uuid4().hex[:10]}", title="T", status=ProductStatus.ACTIVE
            )
            s.add(product)
            await s.commit()
            made.append(product.id)
            return product.id

    async with factory() as s:
        await s.execute(delete(StoreHighlight))
        await s.commit()
    yield factory, make_product
    async with factory() as s:
        await s.execute(delete(StoreHighlight))
        await s.execute(delete(Product).where(Product.id.in_(made)))
        await s.commit()
    await engine.dispose()


async def _highlighted(factory) -> set[uuid.UUID]:
    async with factory() as s:
        return set((await s.execute(select(StoreHighlight.product_id))).scalars())


async def _status(factory, product_id) -> ProductStatus:
    async with factory() as s:
        return (await s.get(Product, product_id)).status


async def test_a_replacement_that_waits_on_an_archive_sees_it_and_refuses(world):
    factory, make_product = world
    pid = await make_product()
    archived, release = asyncio.Event(), asyncio.Event()

    async def archive():
        async with factory() as s:
            await service.transition(s, pid, ProductStatus.ARCHIVED)
            archived.set()
            await release.wait()  # hold the row lock, uncommitted
            await s.commit()

    async def replace():
        async with factory() as s:
            await archived.wait()
            try:
                await highlight_service.set_highlights(s, [pid])
                await s.commit()
            except HighlightProductsError as exc:
                return exc.code

    first = asyncio.create_task(archive())
    second = asyncio.create_task(replace())
    await asyncio.sleep(0.5)
    assert not second.done()  # waiting for the archive's lock
    release.set()
    await first
    assert await second == "highlight_not_active"
    assert await _highlighted(factory) == set()
    assert await _status(factory, pid) == ProductStatus.ARCHIVED


async def test_an_archive_that_waits_on_a_replacement_sees_it_and_refuses(world):
    factory, make_product = world
    pid = await make_product()
    replaced, release = asyncio.Event(), asyncio.Event()

    async def replace():
        async with factory() as s:
            await highlight_service.set_highlights(s, [pid])
            replaced.set()
            await release.wait()
            await s.commit()

    async def archive():
        async with factory() as s:
            await replaced.wait()
            try:
                await service.transition(s, pid, ProductStatus.ARCHIVED)
                await s.commit()
            except ProductInHighlightsError as exc:
                return exc.position

    first = asyncio.create_task(replace())
    second = asyncio.create_task(archive())
    await asyncio.sleep(0.5)
    assert not second.done()
    release.set()
    await first
    assert await second == 0
    assert await _highlighted(factory) == {pid}
    assert await _status(factory, pid) == ProductStatus.ACTIVE


async def test_an_archive_that_removes_waits_for_a_replacement_and_still_ends_consistent(world):
    factory, make_product = world
    pid = await make_product()
    replaced, release = asyncio.Event(), asyncio.Event()

    async def replace():
        async with factory() as s:
            await highlight_service.set_highlights(s, [pid])
            replaced.set()
            await release.wait()
            await s.commit()

    async def archive_and_remove():
        async with factory() as s:
            await replaced.wait()
            await service.transition(s, pid, ProductStatus.ARCHIVED, remove_from_highlights=True)
            await s.commit()

    first = asyncio.create_task(replace())
    second = asyncio.create_task(archive_and_remove())
    await asyncio.sleep(0.5)
    release.set()
    await asyncio.gather(first, second)
    assert await _highlighted(factory) == set()
    assert await _status(factory, pid) == ProductStatus.ARCHIVED


async def test_racing_archives_and_replacements_never_leave_an_archived_highlight(world):
    factory, make_product = world
    products = [await make_product() for _ in range(6)]

    async def archive(pid):
        async with factory() as s:
            try:
                await service.transition(s, pid, ProductStatus.ARCHIVED)
                await s.commit()
            except ProductInHighlightsError, IllegalStatusTransitionError:
                await s.rollback()  # on the list, or already archived by another job

    async def replace(ids):
        async with factory() as s:
            try:
                await highlight_service.set_highlights(s, ids)
                await s.commit()
            except HighlightProductsError:
                await s.rollback()

    jobs = []
    for n in range(12):
        jobs.append(replace(products[n % 3 : n % 3 + 4]))
        jobs.append(archive(products[(n * 5) % 6]))
    await asyncio.gather(*jobs)
    async with factory() as s:
        bad = (
            (
                await s.execute(
                    select(StoreHighlight.product_id)
                    .join(Product, Product.id == StoreHighlight.product_id)
                    .where(Product.status != ProductStatus.ACTIVE)
                )
            )
            .scalars()
            .all()
        )
    assert bad == []


async def test_two_replacements_at_once_leave_one_whole_list(world):
    factory, make_product = world
    products = [await make_product() for _ in range(8)]

    async def replace(ids):
        async with factory() as s:
            await highlight_service.set_highlights(s, ids)
            await s.commit()

    await asyncio.gather(replace(products[:5]), replace(products[3:]))
    async with factory() as s:
        stored = (
            (await s.execute(select(StoreHighlight).order_by(StoreHighlight.position)))
            .scalars()
            .all()
        )
    ids = [h.product_id for h in stored]
    assert ids in (products[:5], products[3:])  # one list or the other, never a mix
    assert [h.position for h in stored] == list(range(len(stored)))
