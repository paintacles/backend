"""The refresh job: orders counted once and only when settled, views folded, trending rebuilt
at most hourly, nothing kept past retention, and one failing step not stopping the rest."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from domains.catalog import recommendation_jobs as jobs
from domains.catalog import recommendation_math as rmath
from domains.catalog.recommendation_models import (
    ProductPair,
    ProductStats,
    ProductView,
    RecommendationState,
)
from domains.ops.models import DeadLetter
from domains.orders.models import OrderItem, OrderStatus
from tests.recommendation_support import (
    NOW,
    make_customer,
    make_product,
    make_products,
    paid_order,
    together,
)

LONG_AGO = NOW - timedelta(days=3)


async def stats(db, product):
    return (
        await db.execute(select(ProductStats).where(ProductStats.product_id == product.id))
    ).scalar_one_or_none()


async def pair(db, first, second):
    a, b = sorted([first.id, second.id])
    return (
        await db.execute(
            select(ProductPair).where(ProductPair.product_a == a, ProductPair.product_b == b)
        )
    ).scalar_one_or_none()


async def pair_count(db) -> int:
    return await db.scalar(select(func.count()).select_from(ProductPair))


async def test_an_order_is_counted_once_it_has_settled(db):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    await paid_order(db, me, [a, b], paid_at=NOW - timedelta(hours=1))
    report = await jobs.run_refresh(db, NOW)
    assert report["count"] == {"orders": 0}
    assert await pair(db, a, b) is None
    later = NOW + timedelta(hours=24)
    report = await jobs.run_refresh(db, later)
    assert report["count"]["orders"] == 1
    assert (await pair(db, a, b)).together == 1
    assert (await stats(db, a)).orders_count == 1


async def test_cancelled_and_refunded_orders_never_count(db):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    await paid_order(db, me, [a, b], paid_at=LONG_AGO, status=OrderStatus.CANCELLED)
    await paid_order(db, me, [a, b], paid_at=LONG_AGO, status=OrderStatus.REFUNDED)
    await paid_order(db, me, [a, b], paid_at=LONG_AGO, status=OrderStatus.PENDING_PAYMENT)
    await jobs.run_refresh(db, NOW)
    assert await pair(db, a, b) is None and await stats(db, a) is None


@pytest.mark.parametrize("status", [OrderStatus.PAID, OrderStatus.ROUTED, OrderStatus.FULFILLED])
async def test_every_state_of_a_live_sale_counts(db, status):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    await paid_order(db, me, [a, b], paid_at=LONG_AGO, status=status)
    await jobs.run_refresh(db, NOW)
    assert (await pair(db, a, b)).together == 1


async def test_running_again_counts_nothing_twice(db):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    await together(db, me, a, b, 2, paid_at=LONG_AGO)
    await jobs.run_refresh(db, NOW)
    first = (await pair(db, a, b)).weight
    again = await jobs.run_refresh(db, NOW + timedelta(minutes=30))
    assert again["count"] == {"orders": 0}
    row = await pair(db, a, b)
    assert row.together == 2 and row.weight == first
    assert (await stats(db, a)).orders_count == 2


async def test_pairs_are_stored_once_in_a_fixed_order(db):
    me = await make_customer(db)
    a, b, c = await make_products(db, 3)
    await paid_order(db, me, [c, b, a], paid_at=LONG_AGO)
    await jobs.run_refresh(db, NOW)
    assert await pair_count(db) == 3
    for row in (await db.execute(select(ProductPair))).scalars():
        assert row.product_a < row.product_b


async def test_a_product_twice_in_one_order_counts_once(db):
    me = await make_customer(db)
    a = await make_product(db)
    b = await make_product(db)
    await paid_order(db, me, [a, a, b], paid_at=LONG_AGO, quantity=4)
    await jobs.run_refresh(db, NOW)
    assert (await stats(db, a)).orders_count == 1
    assert (await pair(db, a, b)).together == 1


async def test_two_paid_events_for_one_order_are_one_sale(db):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    await paid_order(db, me, [a, b], paid_at=LONG_AGO, paid_events=2)
    await jobs.run_refresh(db, NOW)
    assert (await pair(db, a, b)).together == 1


async def test_a_huge_order_is_capped_so_pairs_stay_bounded(db):
    me = await make_customer(db)
    items = [await make_product(db) for _ in range(14)]
    await paid_order(db, me, items, paid_at=LONG_AGO)
    await jobs.run_refresh(db, NOW)
    assert await pair_count(db) == 45  # 10 products
    counted = await db.scalar(select(func.count()).select_from(ProductStats))
    assert counted == jobs.MAX_PRODUCTS_PER_ORDER


async def test_a_single_product_order_counts_a_sale_but_no_pair(db):
    me = await make_customer(db)
    a = await make_product(db)
    await paid_order(db, me, [a], paid_at=LONG_AGO)
    await jobs.run_refresh(db, NOW)
    assert (await stats(db, a)).orders_count == 1 and await pair_count(db) == 0


async def test_a_line_whose_variant_was_deleted_is_skipped(db):
    me = await make_customer(db)
    a, b, gone = await make_product(db), await make_product(db), await make_product(db)
    await paid_order(db, me, [a, b, gone], paid_at=LONG_AGO)
    await db.execute(
        update(OrderItem).where(OrderItem.sku == gone.variants[0].sku).values(variant_id=None)
    )
    await jobs.run_refresh(db, NOW)
    assert await pair_count(db) == 1 and await stats(db, gone) is None


async def test_batches_resume_exactly_where_they_stopped_even_on_equal_times(db, monkeypatch):
    monkeypatch.setattr(jobs, "ORDER_BATCH", 2)
    monkeypatch.setattr(jobs, "MAX_BATCHES_PER_RUN", 1)
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    await together(db, me, a, b, 5, paid_at=LONG_AGO)  # five orders, one identical timestamp
    seen = []
    for _ in range(4):
        report = await jobs.run_refresh(db, NOW)
        seen.append(report["count"]["orders"])
    assert seen == [2, 2, 1, 0]
    assert (await pair(db, a, b)).together == 5


async def test_a_long_backlog_is_worked_through_in_a_few_runs_not_one_batch_per_run(
    db, monkeypatch
):
    monkeypatch.setattr(jobs, "ORDER_BATCH", 2)
    monkeypatch.setattr(jobs, "MAX_BATCHES_PER_RUN", 3)
    me = await make_customer(db)
    a, b = await make_products(db, 2)
    await together(db, me, a, b, 9, paid_at=LONG_AGO)
    first = await jobs.run_refresh(db, NOW)
    assert first["count"]["orders"] == 6  # three full batches, then it stops
    second = await jobs.run_refresh(db, NOW)
    assert second["count"]["orders"] == 3  # a short batch ends the run
    assert (await pair(db, a, b)).together == 9


async def test_a_counter_fades_between_sales(db):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    await paid_order(db, me, [a, b], paid_at=NOW - timedelta(days=100))
    await paid_order(db, me, [a, b], paid_at=NOW - timedelta(days=10))
    await jobs.run_refresh(db, NOW)
    row = await pair(db, a, b)
    assert row.together == 2
    assert row.weight == pytest.approx(1 + 0.5 ** (90 / 90))
    assert row.as_of == (NOW - timedelta(days=10)).date()


async def test_the_state_bookmark_advances_with_the_counters(db):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    order = (await together(db, me, a, b, 1, paid_at=LONG_AGO))[0]
    await jobs.run_refresh(db, NOW)
    state = (await db.execute(select(RecommendationState))).scalar_one()
    assert state.cursor_id is not None and state.cursor_at is not None
    assert state.trending_dirty is False or state.trending_built_at is not None
    assert order.id is not None


# --- views ------------------------------------------------------------------------------


async def test_views_are_folded_in_and_removed(db):
    a = await make_product(db)
    db.add(ProductView(day=NOW.date(), product_id=a.id, views=50))
    await db.flush()
    report = await jobs.run_refresh(db, NOW)
    assert report["views"]["views"] == 50
    assert (await stats(db, a)).views_w == pytest.approx(50.0)
    assert await db.scalar(select(func.count()).select_from(ProductView)) == 0


async def test_one_days_views_for_a_product_are_capped(db):
    a = await make_product(db)
    db.add(ProductView(day=NOW.date(), product_id=a.id, views=10**6))
    await db.flush()
    await jobs.run_refresh(db, NOW)
    assert (await stats(db, a)).views_w == pytest.approx(float(jobs.VIEW_DAY_CAP))


# --- trending ---------------------------------------------------------------------------


async def trending_ids(db):
    state = (await db.execute(select(RecommendationState))).scalar_one()
    return [entry[0] for entry in state.trending]


async def test_trending_ranks_by_recent_sales_and_only_lists_live_products(db):
    me = await make_customer(db)
    hot, warm, cold, hidden = await make_products(db, 4)
    from domains.catalog.models import ProductStatus

    hidden.status = ProductStatus.DRAFT
    for _ in range(4):
        await paid_order(db, me, [hot], paid_at=NOW - timedelta(days=3))
    await paid_order(db, me, [warm], paid_at=NOW - timedelta(days=3))
    await paid_order(db, me, [cold], paid_at=NOW - timedelta(days=50))
    for _ in range(5):
        await paid_order(db, me, [hidden], paid_at=NOW - timedelta(days=3))
    await db.flush()
    await jobs.run_refresh(db, NOW)
    listed = await trending_ids(db)
    assert listed[:2] == [str(hot.id), str(warm.id)]
    assert str(hidden.id) not in listed


async def test_trending_is_rebuilt_at_most_hourly_and_only_when_something_changed(db):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    await paid_order(db, me, [a], paid_at=LONG_AGO)
    first = await jobs.run_refresh(db, NOW)
    assert first["trending"]["rebuilt"] is True
    quiet = await jobs.run_refresh(db, NOW + timedelta(minutes=30))
    assert quiet["trending"] == {"rebuilt": False}  # nothing changed
    await paid_order(db, me, [b], paid_at=NOW - timedelta(hours=1))
    soon = await jobs.run_refresh(db, NOW + timedelta(hours=25, minutes=1))
    assert soon["count"]["orders"] == 1 and soon["trending"]["rebuilt"] is True
    await paid_order(db, me, [a], paid_at=NOW + timedelta(hours=25))
    again = await jobs.run_refresh(db, NOW + timedelta(hours=51))
    assert again["count"]["orders"] == 1 and again["trending"]["rebuilt"] is True
    state = (await db.execute(select(RecommendationState))).scalar_one()
    state.trending_dirty = True
    await db.flush()
    held = await jobs.run_refresh(db, NOW + timedelta(hours=51, minutes=20))
    assert held["trending"] == {"rebuilt": False}  # dirty, but built under an hour ago


# --- retention --------------------------------------------------------------------------


async def test_counters_untouched_for_two_years_are_dropped_once_a_day(db):
    a, b = await make_product(db), await make_product(db)
    old = (NOW - timedelta(days=jobs.RETENTION_DAYS + 5)).date()
    db.add(
        ProductStats(product_id=a.id, orders_w=1, trend_w=1, views_w=0, orders_count=1, as_of=old)
    )
    db.add(
        ProductPair(
            product_a=min(a.id, b.id), product_b=max(a.id, b.id), together=3, weight=1, as_of=old
        )
    )
    await db.flush()
    first = await jobs.run_refresh(db, NOW)
    assert first["prune"]["pruned"] is True and first["prune"]["pairs"] == 1
    assert await pair_count(db) == 0
    assert (await jobs.run_refresh(db, NOW + timedelta(hours=1)))["prune"] == {"pruned": False}


async def test_recent_counters_survive_the_prune(db):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    await together(db, me, a, b, 1, paid_at=LONG_AGO)
    await jobs.run_refresh(db, NOW)
    assert await pair(db, a, b) is not None


# --- one step failing -------------------------------------------------------------------


async def test_a_failing_step_is_recorded_and_the_others_still_run(db, monkeypatch):
    me = await make_customer(db)
    a = await make_product(db)
    db.add(ProductView(day=NOW.date(), product_id=a.id, views=7))
    await db.flush()

    async def boom(*_a, **_k):
        raise RuntimeError("count exploded")

    monkeypatch.setattr(jobs, "count_orders", boom)
    report = await jobs.run_refresh(db, NOW)
    assert "count" in report["failed"] and "RuntimeError" in report["failed"]["count"]
    assert report["views"]["views"] == 7  # the next step ran
    assert report["trending"]["rebuilt"] is True
    letters = list((await db.execute(select(DeadLetter))).scalars())
    assert [(d.task_name, d.dedupe_key) for d in letters] == [(jobs.TASK, "count")]
    assert me is not None


async def test_a_failed_step_leaves_no_half_counted_orders(db, monkeypatch):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    await together(db, me, a, b, 2, paid_at=LONG_AGO)
    original = jobs.repo.load_pairs

    async def broken_after_stats(*_a, **_k):
        raise RuntimeError("database hiccup")

    monkeypatch.setattr(jobs.repo, "load_pairs", broken_after_stats)
    report = await jobs.run_refresh(db, NOW)
    assert "count" in report["failed"]
    assert await stats(db, a) is None and await pair_count(db) == 0
    monkeypatch.setattr(jobs.repo, "load_pairs", original)
    good = await jobs.run_refresh(db, NOW + timedelta(minutes=30))
    assert good["count"]["orders"] == 2 and (await pair(db, a, b)).together == 2


async def test_similar_lists_are_skipped_without_postgres_search(db):
    if db.get_bind().dialect.name == "postgresql":
        pytest.skip("SQLite behavior")
    await make_product(db)
    report = await jobs.run_refresh(db, NOW)
    assert "skipped" in report["similar"]


def test_the_settle_window_and_batch_are_what_the_docs_say():
    assert jobs.SETTLE == timedelta(hours=24) and jobs.ORDER_BATCH == 500
    assert rmath.MIN_TOGETHER == 3
