"""Row-lock behavior that SQLite cannot show (it ignores FOR UPDATE).

Runs only against Postgres (PAINT_TEST_DB_URL=postgresql+asyncpg://...). These
tests commit for real from separate sessions, so each cleans up its own rows.
"""

import asyncio
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.catalog import artwork_service, service
from domains.catalog.artwork_models import ArtworkAsset, UploadGrant
from domains.catalog.errors import IllegalStatusTransitionError
from domains.catalog.models import Product, ProductStatus, Variant, VariantPriceChange
from domains.catalog.schemas import ProductUpdate, VariantAdd, VariantUpdate
from domains.fulfillment.models import ProviderVariantMap
from tests import imagefiles
from tests.fake_r2 import FakeBucket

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
        # Audit rows outlive their product on purpose (FKs are SET NULL), so they
        # must be removed explicitly or they leak into other tests.
        await s.execute(
            delete(VariantPriceChange).where(VariantPriceChange.product_id.in_(created))
        )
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


async def test_concurrent_variant_adds_get_distinct_positions(sessions):
    factory, make_product = sessions
    pid = await make_product()

    first, second = factory(), factory()
    try:
        a = await service.add_variant(
            first, pid, VariantAdd(sku=f"A-{uuid.uuid4().hex[:6]}", title="A", price_minor=100)
        )
        racing = asyncio.create_task(
            service.add_variant(
                second, pid, VariantAdd(sku=f"B-{uuid.uuid4().hex[:6]}", title="B", price_minor=100)
            )
        )
        assert await _blocked(racing), "the second add must wait for the product lock"
        await first.commit()
        b = await asyncio.wait_for(racing, 5)
        await second.commit()
    finally:
        await first.close()
        await second.close()
    # Both read the position list under the lock, so the second sees the first's row.
    assert (a.position, b.position) == (1, 2)


async def test_concurrent_price_edits_form_an_unbroken_audit_chain(sessions):
    factory, make_product = sessions
    pid = await make_product()
    async with factory() as s:
        variant_id = (await service.get_by_id(s, pid)).variants[0].id

    first, second = factory(), factory()
    try:
        await service.update_variant(
            first, variant_id, VariantUpdate(price_minor=200), actor="admin:a"
        )
        racing = asyncio.create_task(
            service.update_variant(
                second, variant_id, VariantUpdate(price_minor=300), actor="admin:b"
            )
        )
        assert await _blocked(racing), "the second edit must wait for the product lock"
        await first.commit()
        await asyncio.wait_for(racing, 5)
        await second.commit()
    finally:
        await first.close()
        await second.close()

    async with factory() as s:
        rows = list(
            (await s.execute(select(VariantPriceChange).order_by(VariantPriceChange.created_at)))
            .scalars()
            .all()
        )
        rows = [r for r in rows if r.variant_id == variant_id]
    # Each edit recorded the price it actually replaced: 100->200 then 200->300.
    assert [(r.old_price_minor, r.new_price_minor, r.actor) for r in rows] == [
        (100, 200, "admin:a"),
        (200, 300, "admin:b"),
    ]


async def test_concurrent_finalize_registers_the_artwork_once(sessions, monkeypatch):
    factory, make_product = sessions
    bucket = FakeBucket().install(monkeypatch)
    pid = await make_product()
    async with factory() as s:
        variant_id = (await service.get_by_id(s, pid)).variants[0].id
        grant, _ = await artwork_service.create_grant(s, variant_id, "image/png", "admin:t")
        await s.commit()
        grant_id, key = grant.id, grant.storage_key
    bucket.put(key, imagefiles.png(), "image/png")

    first, second = factory(), factory()
    try:
        asset_a, created_a = await artwork_service.finalize_grant(first, grant_id)  # lock held
        racing = asyncio.create_task(artwork_service.finalize_grant(second, grant_id))
        assert await _blocked(racing), "the second finalize must wait for the grant row lock"
        await first.commit()
        asset_b, created_b = await asyncio.wait_for(racing, 5)
        await second.commit()
    finally:
        await first.close()
        await second.close()

    assert created_a is True and created_b is False
    assert asset_a.id == asset_b.id
    async with factory() as s:
        count = len((await s.execute(select(ArtworkAsset))).scalars().all())
        await s.execute(delete(UploadGrant).where(UploadGrant.id == grant_id))
        await s.execute(delete(ArtworkAsset).where(ArtworkAsset.id == asset_a.id))
        await s.commit()
    assert count == 1
