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
from tests.search_support import variant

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
    # its own search timed out, so it holds nothing of its own; the product that did compute
    # may have pushed itself in (depending on which was handled first)
    assert await listed(db, slow) in ([], [str(fine.id)])
    assert await listed(db, fine) == [str(slow.id)]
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


# --- forcing a refresh (needs the search index) -----------------------------------------

REFRESH = f"{P}/recommendations/refresh"


async def refresh(client, headers, **body):
    return await client.post(REFRESH, json=body, headers=headers)


async def damage(db, product):
    """Make a product's stored list wrong without changing the content it was made from."""
    row = await db.get(ProductSimilar, product.id)
    planted = str(uuid.uuid4())
    row.related = [[planted, 0.99]]
    await db.flush()
    return planted


async def test_refresh_rebuilds_one_product_even_though_nothing_changed(client, db, admin_headers):
    a = await make_product(db, "Lake Poster", tags=["fishing"])
    b = await make_product(db, "Lake Mug", tags=["fishing"])
    await jobs.run_refresh(db, NOW)
    await damage(db, a)
    quiet = await jobs.run_refresh(db, NOW + timedelta(hours=1))
    assert quiet["similar"]["refreshed"] == 0  # the scheduled run trusts the hash
    reply = await refresh(client, admin_headers, scope="product", product_id=str(a.id))
    body = reply.json()
    assert reply.status_code == 200
    assert (body["mode"], body["matched"], body["recomputed"]) == ("inline", 1, 1)
    assert await listed(db, a) == [str(b.id)]


async def test_refresh_covers_a_list_of_products(client, db, admin_headers):
    a, b, c = [await make_product(db, f"Item {i}", tags=["x"]) for i in range(3)]
    await jobs.run_refresh(db, NOW)
    planted = {each.id: await damage(db, each) for each in (a, b, c)}
    reply = await refresh(
        client, admin_headers, scope="products", product_ids=[str(a.id), str(b.id)]
    )
    assert reply.json()["recomputed"] == 2
    assert planted[a.id] not in await listed(db, a) and planted[b.id] not in await listed(db, b)
    assert planted[c.id] in await listed(db, c)  # c was left alone


async def test_refresh_covers_a_tag_and_a_rule(client, db, admin_headers):
    cheap = await make_product(db, "Cheap Mug", tags=["mugs"], variants=[variant(900)])
    dear = await make_product(db, "Dear Mug", tags=["mugs"], variants=[variant(9000)])
    other = await make_product(db, "Poster", tags=["prints"])
    await jobs.run_refresh(db, NOW)
    for each in (cheap, dear, other):
        await damage(db, each)
    by_tag = await refresh(client, admin_headers, scope="tag", tag="Mugs")
    assert by_tag.json()["matched"] == 2 and by_tag.json()["recomputed"] == 2
    assert (await listed(db, other))[0] != str(cheap.id)  # untouched
    for each in (cheap, dear):
        await damage(db, each)
    rule = {"match": "all", "conditions": [{"field": "price_minor", "op": "gte", "value": 5000}]}
    by_rule = await refresh(client, admin_headers, scope="rule", rule=rule)
    assert by_rule.json()["matched"] == 1 and by_rule.json()["recomputed"] == 1
    assert await listed(db, dear) == [str(cheap.id)]


async def test_refresh_covers_a_collection_as_a_shopper_sees_it(client, db, admin_headers):
    from domains.catalog import service as catalog_service
    from domains.catalog.schemas import CollectionCreate, CollectionRule

    pinned = await make_product(db, "Pinned Thing", tags=["odd"])
    matched = await make_product(db, "Matched Mug", tags=["mugs"])
    excluded = await make_product(db, "Excluded Mug", tags=["mugs"])
    outside = await make_product(db, "Outside", tags=["prints"])
    rule = CollectionRule.model_validate(
        {"match": "all", "conditions": [{"field": "tag", "op": "equals", "value": "mugs"}]}
    )
    collection = await catalog_service.create_collection(
        db, CollectionCreate(slug=f"c-{uuid.uuid4().hex[:6]}", title="C", rule=rule)
    )
    await catalog_service.add_member(db, collection.id, pinned.id)
    await catalog_service.exclude_product(db, collection.id, excluded.id)
    await jobs.run_refresh(db, NOW)
    planted = {each.id: await damage(db, each) for each in (pinned, matched, excluded, outside)}
    reply = await refresh(
        client, admin_headers, scope="collection", collection_id=str(collection.id)
    )
    assert reply.json()["matched"] == 2  # the pin and the rule's match; not the exclusion
    assert planted[pinned.id] not in await listed(db, pinned)
    assert planted[matched.id] not in await listed(db, matched)
    assert planted[excluded.id] in await listed(db, excluded)
    assert planted[outside.id] in await listed(db, outside)


async def test_a_large_scope_is_queued_to_the_front_not_done_in_the_request(
    client, db, admin_headers, monkeypatch
):
    from domains.catalog import recommendation_service as svc

    monkeypatch.setattr(svc, "INLINE_LIMIT", 2)
    tagged = [await make_product(db, f"Tagged {i}", tags=["batch"]) for i in range(3)]
    untagged = [await make_product(db, f"Untagged {i}", tags=["rest"]) for i in range(2)]
    await jobs.run_refresh(db, NOW)
    stamps = {}
    for p in tagged + untagged:
        stamps[p.id] = (await db.get(ProductSimilar, p.id)).computed_at
    reply = await refresh(client, admin_headers, scope="tag", tag="batch")
    assert reply.status_code == 202
    body = reply.json()
    assert (body["mode"], body["matched"], body["queued"], body["recomputed"]) == (
        "queued",
        3,
        3,
        0,
    )
    for p in tagged:
        assert (await db.get(ProductSimilar, p.id)).computed_at < stamps[p.id]
    for p in untagged:
        assert (await db.get(ProductSimilar, p.id)).computed_at == stamps[p.id]

    monkeypatch.setattr(jobs, "SIMILAR_BATCH", 2)  # the scheduled run drains it, a batch at a time
    later = NOW + timedelta(hours=1)
    first = await jobs.run_refresh(db, later)
    assert first["similar"]["refreshed"] == 2 and first["similar"]["waiting"] is True
    done = 0
    for p in tagged:
        done += (await db.get(ProductSimilar, p.id)).computed_at == later
    assert done == 2
    second = await jobs.run_refresh(db, later)
    assert second["similar"]["refreshed"] == 1
    for p in tagged:
        assert (await db.get(ProductSimilar, p.id)).computed_at == later
    assert (await jobs.run_refresh(db, later))["similar"]["refreshed"] == 0


async def test_everything_needs_confirm_and_is_queued(client, db, admin_headers, monkeypatch):
    from domains.catalog import recommendation_service as svc

    monkeypatch.setattr(svc, "INLINE_LIMIT", 1)
    await make_products(db, 3)
    assert (await refresh(client, admin_headers, scope="all")).status_code == 422
    reply = await refresh(client, admin_headers, scope="all", confirm=True)
    assert reply.status_code == 202 and reply.json()["queued"] == 3
    (row,) = await audit_rows(db, "recommendations_refreshed")
    assert (row.meta["scope"], row.meta["mode"], row.meta["matched"]) == ("all", "queued", 3)


async def test_global_steps_stand_aside_while_a_refresh_is_running(world):
    from domains.catalog import recommendation_service as svc
    from domains.catalog.recommendation_schemas import RefreshRequest

    factory, made = world
    await _seed(factory, made, orders=2)
    holder = factory()
    await jobs.run_refresh(holder, NOW)  # holds the bookmark: counted, not yet committed
    # a scope with nothing in it, so only the global steps are exercised (list writes would
    # wait on the rows the holder has just written, which is the point of the next test)
    request = RefreshRequest(scope="tag", tag="nothing-has-this", count_orders=True, trending=True)
    async with factory() as other:
        out = await asyncio.wait_for(svc.refresh(other, request, NOW), timeout=15)
        await other.rollback()
    busy = {"skipped": "another refresh is running"}
    assert out.orders == busy and out.trending == busy
    await holder.commit()
    await holder.close()


async def audit_rows(db, action):
    from domains.admin.models import AdminAuditLog

    return list(
        (await db.execute(select(AdminAuditLog).where(AdminAuditLog.action == action))).scalars()
    )


async def test_two_pins_added_at_once_get_different_places(world):
    from domains.catalog import recommendation_service as svc
    from domains.catalog.recommendation_models import OverrideAction, RecommendationOverride

    factory, made = world
    async with factory() as s:
        anchor = await make_product(s)
        others = await make_products(s, 6)
        made["products"] += [anchor.id, *[o.id for o in others]]
        await s.commit()

    async def pin_one(related):
        async with factory() as s:
            await svc.set_override(s, anchor.id, related.id, OverrideAction.PIN)
            await s.commit()

    await asyncio.wait_for(asyncio.gather(*(pin_one(o) for o in others)), timeout=30)
    async with factory() as s:
        rows = list(
            (
                await s.execute(
                    select(RecommendationOverride).where(
                        RecommendationOverride.product_id == anchor.id
                    )
                )
            ).scalars()
        )
    assert sorted(r.position for r in rows) == list(range(6))


async def test_overlapping_list_rebuilds_take_turns_instead_of_deadlocking(world):
    from domains.catalog import recommendation_jobs

    factory, made = world
    async with factory() as s:
        products = [await make_product(s, f"Shared {i}", tags=["same"]) for i in range(8)]
        made["products"] += [p.id for p in products]
        await s.commit()
    ids = [p.id for p in products]

    async def rebuild(order):
        async with factory() as s:
            await recommendation_jobs.recompute_similar(s, order, NOW)
            await s.commit()

    forward, backward = ids, list(reversed(ids))
    await asyncio.wait_for(
        asyncio.gather(rebuild(forward), rebuild(backward), rebuild(forward), rebuild(backward)),
        timeout=60,
    )
    async with factory() as s:
        for product_id in ids:
            row = await s.get(ProductSimilar, product_id)
            assert row is not None and len(row.related) == 7
