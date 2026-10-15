"""Row-lock behavior that SQLite cannot show (it ignores FOR UPDATE).

Runs only against Postgres (PAINT_TEST_DB_URL=postgresql+asyncpg://...). These
tests commit for real from separate sessions, so each cleans up its own rows.
"""

import asyncio
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.catalog import service
from domains.catalog.errors import IllegalStatusTransitionError
from domains.catalog.models import Product, ProductStatus, Variant
from domains.catalog.schemas import ProductUpdate
from domains.fulfillment.models import ProviderVariantMap

URL = os.environ.get("PAINT_TEST_DB_URL", "")

pytestmark = pytest.mark.skipif(
    not URL.startswith("postgresql"), reason="needs Postgres (row locks)"
)


@pytest_asyncio.fixture
async def sessions():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    created: list[uuid.UUID] = []

    async def make_product() -> uuid.UUID:
        slug = f"race-{uuid.uuid4().hex[:8]}"
        async with factory() as s:
            product = Product(slug=slug, title="T", metafields={"base": 1})
            s.add(product)
            await s.flush()
            variant = Variant(product_id=product.id, sku=f"S-{slug}", title="M", price_minor=100)
            s.add(variant)
            await s.flush()
            s.add(
                ProviderVariantMap(variant_id=variant.id, provider="test", provider_variant_id="1")
            )
            await s.commit()
            created.append(product.id)
            return product.id

    yield factory, make_product

    async with factory() as s:
        await s.execute(delete(Product).where(Product.id.in_(created)))
        await s.commit()
    await engine.dispose()


async def _blocked(task: asyncio.Task, seconds: float = 0.6) -> bool:
    """True if the task is still waiting (on the row lock) after `seconds`."""
    done, _ = await asyncio.wait({task}, timeout=seconds)
    return not done


async def test_publish_waits_for_a_concurrent_archive_and_then_refuses(sessions):
    factory, make_product = sessions
    pid = await make_product()

    archiver = factory()
    publisher = factory()
    try:
        await service.transition(archiver, pid, ProductStatus.ARCHIVED)  # lock held, uncommitted
        racing = asyncio.create_task(service.transition(publisher, pid, ProductStatus.ACTIVE))
        assert await _blocked(racing), "publish must wait for the archive's row lock"

        await archiver.commit()
        # Re-read after the lock: archived is terminal, so the publish is refused
        # instead of resurrecting the product (the last-write-wins bug).
        with pytest.raises(IllegalStatusTransitionError):
            await asyncio.wait_for(racing, 5)
    finally:
        await archiver.close()
        await publisher.rollback()
        await publisher.close()

    async with factory() as s:
        assert (await service.get_by_id(s, pid)).status == ProductStatus.ARCHIVED


async def test_concurrent_metafield_edits_both_survive(sessions):
    factory, make_product = sessions
    pid = await make_product()

    first, second = factory(), factory()
    try:
        await service.update(first, pid, ProductUpdate(metafields={"a": 1}))
        racing = asyncio.create_task(
            service.update(second, pid, ProductUpdate(metafields={"b": 2}))
        )
        assert await _blocked(racing), "second edit must wait for the first's row lock"

        await first.commit()
        await asyncio.wait_for(racing, 5)
        await second.commit()
    finally:
        await first.close()
        await second.close()

    async with factory() as s:
        meta = (await service.get_by_id(s, pid)).metafields
    assert meta == {"base": 1, "a": 1, "b": 2}  # no lost update
