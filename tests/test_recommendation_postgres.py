"""What needs PostgreSQL: similar lists read from the search index, the refresh lock that keeps
two runs from counting an order twice, and the index the order walk relies on."""

import asyncio
import os
import uuid
from datetime import timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.catalog import recommendation_jobs as jobs
from domains.catalog import recommendation_repository as repo
from domains.catalog.models import Product
from domains.catalog.recommendation_models import (
    ProductPair,
    ProductSimilar,
    ProductStats,
    RecommendationState,
)
from domains.customers.models import Customer
from domains.orders.models import Order
from tests.recommendation_support import (
    NOW,
    P,
    make_customer,
    make_product,
    make_products,
    paid_order,
)

URL = os.environ.get("PAINT_TEST_DB_URL", "")
pytestmark = pytest.mark.skipif(
    not URL.startswith("postgresql"), reason="needs Postgres (search index, row locks)"
)


async def listed(db, product) -> list[str]:
    row = await db.get(ProductSimilar, product.id)
    return [entry[0] for entry in row.related] if row else []


async def test_similar_lists_follow_rare_shared_words_not_common_ones(db):
    for _ in range(100):  # "unisex" is everywhere; "fishing" (3 of ~100) is not
        await make_product(db, tags=["unisex"])
    anchor = await make_product(db, "Lake Trout Poster", tags=["fishing", "lake", "unisex"])
    close = await make_product(db, "Trout Mug", tags=["fishing", "lake", "trout", "unisex"])
    some = await make_product(db, "Pike Tee", tags=["fishing", "unisex"])
    only_common = await make_product(db, "Plain Cap", tags=["unisex"])
    await jobs.run_refresh(db, NOW)
    mine = await listed(db, anchor)
    assert mine[:2] == [str(close.id), str(some.id)]
    assert str(only_common.id) not in mine and str(anchor.id) not in mine


async def test_a_product_with_nothing_distinctive_gets_an_empty_list_not_an_error(db):
    for _ in range(45):
        await make_product(db, tags=["unisex"])
    plain = await make_product(db, tags=["unisex"])
    report = await jobs.run_refresh(db, NOW)
    assert report["similar"]["refreshed"] >= 1
    assert await listed(db, plain) == []


async def test_a_list_that_takes_too_long_is_stored_empty_and_the_run_goes_on(db, monkeypatch):
    from sqlalchemy.exc import DBAPIError

    slow = await make_product(db, "Slow Poster", tags=["north"])
    fine = await make_product(db, "Fine Poster", tags=["north"])
    real = jobs.repo.most_like

    async def sometimes_slow(session, product_id, query, limit):
        if product_id == slow.id:
            raise DBAPIError("s", None, Exception("canceling statement due to statement timeout"))
        return await real(session, product_id, query, limit)

    monkeypatch.setattr(jobs.repo, "most_like", sometimes_slow)
    report = await jobs.run_refresh(db, NOW)
    assert report["similar"]["refreshed"] == 2 and report["similar"]["slow"] == 1
    # its own search timed out, so it holds nothing of its own, but the product that did
    # compute pushed itself in
    assert await listed(db, slow) == [str(fine.id)] and await listed(db, fine) == [str(slow.id)]
    assert (await db.get(ProductSimilar, slow.id)).content_hash  # not retried every run
    assert (await jobs.run_refresh(db, NOW + timedelta(hours=1)))["similar"]["refreshed"] == 0


async def test_any_other_database_error_fails_the_step_not_silently_empties_lists(db, monkeypatch):
    from sqlalchemy.exc import DBAPIError

    await make_product(db, "Poster", tags=["north"])
    await make_product(db, "Mug", tags=["north"])

    async def broken(*_a, **_k):
        raise DBAPIError("s", None, Exception("connection reset"))

    monkeypatch.setattr(jobs.repo, "most_like", broken)
    report = await jobs.run_refresh(db, NOW)
    assert "similar" in report["failed"]
    assert await db.scalar(select(func.count()).select_from(ProductSimilar)) == 0
    assert await db.scalar(text("SHOW statement_timeout")) in ("0", "0ms")  # limit lifted again


async def test_awkward_characters_in_titles_and_tags_do_not_break_the_query(db):
    odd = await make_product(
        db, "O'Brien's \"Special\" \\ Mug | & ! :*", tags=["rock'n'roll", "a\\b"]
    )
    await make_product(db, "O'Brien Tee", tags=["rock'n'roll"])
    report = await jobs.run_refresh(db, NOW)
    assert "failed" not in report and report["similar"]["refreshed"] == 2
    assert odd is not None


async def test_new_products_come_first_and_a_batch_is_bounded(db, monkeypatch):
    monkeypatch.setattr(jobs, "SIMILAR_BATCH", 2)
    products = await make_products(db, 5)
    first = await jobs.run_refresh(db, NOW)
    assert first["similar"]["refreshed"] == 2 and first["similar"]["waiting"] is True
    second = await jobs.run_refresh(db, NOW)
    third = await jobs.run_refresh(db, NOW)
    assert second["similar"]["refreshed"] == 2
    assert third["similar"]["refreshed"] == 1 and third["similar"]["waiting"] is False
    assert await db.scalar(select(func.count()).select_from(ProductSimilar)) == len(products)
    assert (await jobs.run_refresh(db, NOW))["similar"]["refreshed"] == 0


async def test_only_title_and_tag_changes_recompute_a_list(db):
    product = await make_product(db, "Lake Poster", tags=["fishing"], description="first")
    await make_product(db, "Lake Mug", tags=["fishing"])
    await jobs.run_refresh(db, NOW)
    stamp = (await db.get(ProductSimilar, product.id)).computed_at

    product.description = "second, entirely different words"
    await db.flush()
    later = NOW + timedelta(hours=1)
    assert (await jobs.run_refresh(db, later))["similar"]["refreshed"] == 0
    assert (await db.get(ProductSimilar, product.id)).computed_at == stamp

    product.metafields = {"tags": ["fishing", "trout"]}
    await db.flush()
    assert (await jobs.run_refresh(db, later))["similar"]["refreshed"] == 1
    assert (await db.get(ProductSimilar, product.id)).computed_at == later


async def test_every_list_is_rechecked_about_monthly(db):
    await make_products(db, 3)
    await jobs.run_refresh(db, NOW)
    quiet = await jobs.run_refresh(db, NOW + timedelta(days=29))
    assert quiet["similar"]["refreshed"] == 0
    month = await jobs.run_refresh(db, NOW + timedelta(days=31))
    assert month["similar"]["refreshed"] == 3


async def test_a_changed_product_is_pushed_into_its_neighbours_lists_at_once(db):
    a = await make_product(db, "Alpha Poster", tags=["north"])
    b = await make_product(db, "Beta Mug", tags=["south"])
    await jobs.run_refresh(db, NOW)
    assert await listed(db, a) == []
    a_row = await db.get(ProductSimilar, a.id)
    a_stamp, a_hash = a_row.computed_at, a_row.content_hash

    b.metafields = {"tags": ["north"]}
    await db.flush()
    report = await jobs.run_refresh(db, NOW + timedelta(days=1))
    assert report["similar"]["refreshed"] == 1 and report["similar"]["pushed"] == 1
    assert str(a.id) in await listed(db, b)
    assert await listed(db, a) == [str(b.id)]  # a did not wait for its own recheck
    a_row = await db.get(ProductSimilar, a.id)
    assert (a_row.computed_at, a_row.content_hash) == (a_stamp, a_hash)  # its schedule is untouched


async def test_a_pushed_product_keeps_the_list_ordered_bounded_and_free_of_repeats(db):
    anchor, o0, o1, o2, newcomer = await make_products(db, 5)
    await repo.save_similar(
        db, anchor.id, "h", NOW, [[str(o0.id), 0.3], [str(o1.id), 0.2], [str(o2.id), 0.1]]
    )
    assert await repo.merge_into_similar(db, {anchor.id: 0.25}, newcomer.id, 3) == 1
    row = await db.get(ProductSimilar, anchor.id)
    assert row.related == [[str(o0.id), 0.3], [str(newcomer.id), 0.25], [str(o1.id), 0.2]]
    assert (row.content_hash, row.computed_at) == ("h", NOW)
    assert await repo.merge_into_similar(db, {anchor.id: 0.25}, newcomer.id, 3) == 0  # nothing new
    assert await repo.merge_into_similar(db, {anchor.id: 0.05}, newcomer.id, 3) == 1
    row = await db.get(ProductSimilar, anchor.id)  # a weaker score replaces the old one
    assert row.related == [[str(o0.id), 0.3], [str(o1.id), 0.2], [str(newcomer.id), 0.05]]
    assert await repo.merge_into_similar(db, {}, newcomer.id, 3) == 0
    assert await repo.merge_into_similar(db, {uuid.uuid4(): 0.9}, newcomer.id, 3) == 0  # no list


async def test_a_hidden_neighbour_in_a_stored_list_never_reaches_a_shopper(client, db):
    a = await make_product(db, "Alpha Poster", tags=["north"])
    b = await make_product(db, "Alpha Mug", tags=["north"])
    await jobs.run_refresh(db, NOW)
    assert str(b.id) in await listed(db, a)
    before = (await client.get(f"{P}/products/{a.id}/recommendations")).json()["items"]
    assert str(b.id) in [i["product"]["id"] for i in before if i["reason"]["source"] == "similar"]
    from domains.catalog.models import ProductStatus

    b.status = ProductStatus.ARCHIVED
    await db.flush()
    after = (await client.get(f"{P}/products/{a.id}/recommendations")).json()["items"]
    assert str(b.id) not in [i["product"]["id"] for i in after]


async def test_the_order_walk_uses_its_index(db):
    await db.execute(text("SET LOCAL enable_seqscan = off"))
    rows = await db.execute(
        text(
            "EXPLAIN SELECT order_id FROM order_events "
            "WHERE kind = 'PAID' AND created_at <= now() ORDER BY created_at, id LIMIT 500"
        )
    )
    assert "ix_order_events_kind_created" in "\n".join(r[0] for r in rows)


# --- real concurrency -------------------------------------------------------------------


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    made: dict[str, list] = {"products": [], "customers": [], "orders": []}
    yield factory, made
    async with factory() as s:
        await s.execute(delete(RecommendationState))
        await s.execute(delete(Order).where(Order.id.in_(made["orders"])))
        await s.execute(delete(Customer).where(Customer.id.in_(made["customers"])))
        await s.execute(delete(Product).where(Product.id.in_(made["products"])))
        await s.commit()
    await engine.dispose()


async def _seed(factory, made, orders: int):
    async with factory() as s:
        await s.execute(delete(RecommendationState))
        await repo.lock_state(s)  # the bookmark row exists and is committed before any run
        buyer = await make_customer(s)
        a, b = await make_product(s), await make_product(s)
        made["customers"].append(buyer.id)
        made["products"] += [a.id, b.id]
        for _ in range(orders):
            order = await paid_order(s, buyer, [a, b], paid_at=NOW - timedelta(days=3))
            made["orders"].append(order.id)
        await s.commit()
        return a.id, b.id


async def test_two_refreshes_never_count_an_order_twice(world):
    factory, made = world
    a, b = await _seed(factory, made, orders=6)

    async def one_run():
        async with factory() as s:
            report = await jobs.run_refresh(s, NOW)
            await s.commit()
            return report

    reports = await asyncio.wait_for(asyncio.gather(one_run(), one_run(), one_run()), timeout=30)
    counted = sum(r.get("count", {}).get("orders", 0) for r in reports)
    assert counted == 6
    async with factory() as s:
        low, high = sorted([a, b])
        pair = (
            await s.execute(
                select(ProductPair).where(
                    ProductPair.product_a == low, ProductPair.product_b == high
                )
            )
        ).scalar_one()
        assert pair.together == 6
        stats = (
            await s.execute(select(ProductStats).where(ProductStats.product_id == a))
        ).scalar_one()
        assert stats.orders_count == 6


async def test_a_refresh_stands_aside_while_another_holds_the_bookmark(world):
    factory, made = world
    await _seed(factory, made, orders=2)
    holder = factory()
    held = await jobs.run_refresh(holder, NOW)  # takes the lock, does the work, has not committed
    assert held["count"]["orders"] == 2
    async with factory() as other:
        report = await asyncio.wait_for(jobs.run_refresh(other, NOW), timeout=10)
        assert report == {"skipped": "another refresh is running"}
        await other.rollback()
    await holder.commit()
    await holder.close()
    async with factory() as after:
        again = await jobs.run_refresh(after, NOW + timedelta(minutes=30))
        await after.commit()
        assert again["count"] == {"orders": 0}


async def test_the_tuple_of_uuids_in_a_pair_check_matches_the_database_ordering(world):
    """product_a < product_b is checked by the database, so the job must order ids the way
    PostgreSQL compares uuids (bytewise), which Python's UUID ordering also does."""
    factory, _made = world
    async with factory() as s:
        for _ in range(30):
            first, second = uuid.uuid4(), uuid.uuid4()
            in_db = await s.scalar(
                text("SELECT CAST(:a AS uuid) < CAST(:b AS uuid)"), {"a": first, "b": second}
            )
            assert in_db == (first < second)
