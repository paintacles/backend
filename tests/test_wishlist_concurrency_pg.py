"""The two races the wishlist must win on a real database (SQLite ignores row locks): a saved
item moved to the cart from two devices at once, and two digest runs in flight together.

Runs only against Postgres (PAINT_TEST_DB_URL=postgresql+asyncpg://...). These tests commit for
real from separate sessions and remove their own rows.
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.catalog.models import Product, ProductStatus, Variant
from domains.customers.models import Customer
from domains.ops.models import TaskOutbox
from domains.orders.models import Cart, CartItem
from domains.wishlist import digest, service, spec_token
from domains.wishlist.errors import WishlistFullError, WishlistItemNotFoundError
from domains.wishlist.models import WishlistItem

URL = os.environ.get("PAINT_TEST_DB_URL", "")

pytestmark = pytest.mark.skipif(
    not URL.startswith("postgresql"), reason="needs Postgres (row locks)"
)

SATURDAY_NOON = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    made: dict[str, list] = {"customers": [], "products": []}

    async def seed(customers: int = 1) -> tuple[list[uuid.UUID], uuid.UUID]:
        tag = uuid.uuid4().hex[:10]
        async with factory() as s:
            product = Product(slug=f"w-{tag}", title="Tee", status=ProductStatus.ACTIVE)
            people = [
                Customer(
                    email=f"w{i}-{tag}@example.com",
                    password_hash="x",
                    phone="+14155550100",
                    email_verified_at=SATURDAY_NOON,
                )
                for i in range(customers)
            ]
            s.add_all([product, *people])
            await s.flush()
            variant = Variant(product_id=product.id, sku=f"W-{tag}", title="M", price_minor=2500)
            s.add(variant)
            await s.flush()
            for person in people:
                s.add(
                    WishlistItem(
                        customer_id=person.id, variant_id=variant.id, restocked_at=SATURDAY_NOON
                    )
                )
            await s.commit()
            made["customers"] += [p.id for p in people]
            made["products"].append(product.id)
            return [p.id for p in people], variant.id

    yield factory, seed
    async with factory() as s:
        ids = made["customers"]
        carts = select(Cart.id).where(Cart.customer_id.in_(ids))
        await s.execute(delete(CartItem).where(CartItem.cart_id.in_(carts)))
        await s.execute(delete(Cart).where(Cart.customer_id.in_(ids)))
        await s.execute(delete(WishlistItem).where(WishlistItem.customer_id.in_(ids)))
        await s.execute(delete(TaskOutbox).where(TaskOutbox.task_name == "notify.send_email"))
        await s.execute(delete(Customer).where(Customer.id.in_(ids)))
        await s.execute(delete(Variant).where(Variant.product_id.in_(made["products"])))
        await s.execute(delete(Product).where(Product.id.in_(made["products"])))
        await s.commit()
    await engine.dispose()


async def test_two_devices_moving_the_same_item_add_it_once(world):
    factory, seed = world
    (customer_id,), variant_id = await seed()
    async with factory() as s:
        preview = await service.cart_preview(s, customer_id, variant_id, "USD")
    token = preview.spec_token
    assert spec_token.read(token, customer_id, variant_id) is not None

    async def tap() -> str:
        async with factory() as s:
            try:
                await service.move_to_cart(s, customer_id, variant_id, token, 1, "USD")
                await s.commit()
                return "moved"
            except WishlistItemNotFoundError:
                await s.rollback()
                return "gone"

    results = await asyncio.gather(tap(), tap(), tap())
    assert sorted(results) == ["gone", "gone", "moved"]
    async with factory() as s:
        quantity = (
            await s.execute(
                select(func.sum(CartItem.quantity))
                .join(Cart, Cart.id == CartItem.cart_id)
                .where(Cart.customer_id == customer_id)
            )
        ).scalar_one()
        left = (
            await s.execute(
                select(func.count())
                .select_from(WishlistItem)
                .where(WishlistItem.customer_id == customer_id)
            )
        ).scalar_one()
    assert quantity == 1 and left == 0


async def test_two_digest_runs_in_flight_never_email_the_same_customer(world):
    factory, seed = world
    people, _ = await seed(customers=4)

    async def run() -> int:
        async with factory() as s:
            report = await digest.run(s, SATURDAY_NOON)
            await asyncio.sleep(0.2)  # hold the locks while the other run starts
            await s.commit()
            return report["wishlist_digests"]

    first, second = await asyncio.gather(run(), run())
    assert first + second == 4
    async with factory() as s:
        keys = (
            (
                await s.execute(
                    select(TaskOutbox.dedupe_key).where(TaskOutbox.task_name == "notify.send_email")
                )
            )
            .scalars()
            .all()
        )
    mine = [k for k in keys if any(str(p) in k for p in people)]
    assert len(mine) == len(set(mine)) == 4


async def test_devices_adding_at_the_cap_together_never_pass_it(world, monkeypatch):
    factory, seed = world
    monkeypatch.setenv("WISHLIST_MAX_ITEMS", "3")
    (customer_id,), first = await seed()
    async with factory() as s:
        product_id = (
            await s.execute(select(Variant.product_id).where(Variant.id == first))
        ).scalar_one()
        extra = [
            Variant(
                product_id=product_id,
                sku=f"X-{uuid.uuid4().hex[:8]}",
                title=f"S{i}",
                price_minor=2500,
                position=i + 1,
            )
            for i in range(6)
        ]
        s.add_all(extra)
        await s.commit()
        ids = [v.id for v in extra]

    async def add(variant_id) -> str:
        async with factory() as s:
            try:
                await service.add_item(s, customer_id, variant_id)
                await s.commit()
                return "added"
            except WishlistFullError:
                await s.rollback()
                return "full"

    results = await asyncio.gather(*(add(v) for v in ids))
    assert results.count("added") == 2 and results.count("full") == 4  # one slot was taken
    async with factory() as s:
        total = (
            await s.execute(
                select(func.count())
                .select_from(WishlistItem)
                .where(WishlistItem.customer_id == customer_id)
            )
        ).scalar_one()
    assert total == 3
