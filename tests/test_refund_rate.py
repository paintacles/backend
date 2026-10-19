"""Refund rate: refunds counted once against the products they refund, scaled by reason and by
how much of the order was refunded, and the high-rate products held back from recommendations.

Timeline used throughout: sales are paid three days before NOW, their refunds are decided one
day before NOW (after the 24 hour settle window), and the refresh runs at NOW.
"""

from datetime import timedelta

from sqlalchemy import select

from domains.catalog import recommendation_jobs as jobs
from domains.catalog.recommendation_models import ProductStats, RecommendationState
from domains.payments.models import RefundRequestStatus
from tests.recommendation_support import (
    NOW,
    make_customer,
    make_product,
    paid_order,
    refund,
)

SOLD = NOW - timedelta(days=3)
DECIDED = NOW - timedelta(days=1)


async def sell(db, customer, product, count, *, paid_at=SOLD, quantity=1):
    return [
        await paid_order(db, customer, [product], paid_at=paid_at, quantity=quantity)
        for _ in range(count)
    ]


async def row(db, product) -> ProductStats:
    found = (
        await db.execute(select(ProductStats).where(ProductStats.product_id == product.id))
    ).scalar_one()
    await db.refresh(found)
    return found


async def state(db) -> RecommendationState:
    found = (await db.execute(select(RecommendationState))).scalar_one()
    await db.refresh(found)
    return found


async def shop(db, bad_sold=12, bad_refunded=5, healthy_sold=60):
    """A bad product (refunded often) beside a healthy best seller that sets the average."""
    me = await make_customer(db)
    bad, good = await make_product(db), await make_product(db)
    orders = await sell(db, me, bad, bad_sold)
    await sell(db, me, good, healthy_sold)
    for order in orders[:bad_refunded]:
        await refund(db, order, 1000, "defect", decided_at=DECIDED)
    return me, bad, good


# --- counting ------------------------------------------------------------------------------


async def test_sales_record_units_and_refunds_record_their_share(db):
    me = await make_customer(db)
    item = await make_product(db)
    order, other = await sell(db, me, item, 1, quantity=3) + await sell(db, me, item, 1)
    await refund(db, order, 500, "defect", decided_at=DECIDED)  # half of a 3 unit order
    report = await jobs.run_refresh(db, NOW)
    assert report["count"]["orders"] == 2 and report["refunds"]["refunds"] == 1
    found = await row(db, item)
    # Stored as of the sale day: 3 units + 1 unit sold, half of the 3 unit order refunded.
    assert found.as_of == SOLD.date()
    assert found.units_w == pytest_approx(4)
    assert found.refund_w == pytest_approx(1.5)
    assert other  # the second order was an ordinary sale


def pytest_approx(value):
    import pytest

    return pytest.approx(value, rel=1e-6)


async def test_a_refund_is_counted_once_however_often_the_job_runs(db):
    me = await make_customer(db)
    item = await make_product(db)
    (order,) = await sell(db, me, item, 1)
    await refund(db, order, 1000, "defect", decided_at=DECIDED)
    for _ in range(3):
        await jobs.run_refresh(db, NOW)
    assert (await row(db, item)).refund_w == pytest_approx(1.0)
    assert (await state(db)).refund_cursor_at is not None


async def test_reasons_scale_the_refund(db):
    me = await make_customer(db)
    defect, change, cancel = [await make_product(db) for _ in range(3)]
    for item, reason in (
        (defect, "defect"),
        (change, "preference"),
        (cancel, "cancel_pre_production"),
    ):
        (order,) = await sell(db, me, item, 1)
        await refund(db, order, 1000, reason, decided_at=DECIDED)
    await jobs.run_refresh(db, NOW)
    full = (await row(db, defect)).refund_w
    assert full > 0
    assert (await row(db, change)).refund_w == pytest_approx(full / 2)
    assert (await row(db, cancel)).refund_w == 0


async def test_a_partial_refund_is_spread_over_the_orders_products(db):
    me = await make_customer(db)
    a, b = await make_product(db), await make_product(db)
    order = await paid_order(db, me, [a, b], paid_at=SOLD)
    await refund(db, order, 400, "defect", decided_at=DECIDED)  # 40% of the order
    await jobs.run_refresh(db, NOW)
    assert (await row(db, a)).refund_w == pytest_approx(0.4)
    assert (await row(db, b)).refund_w == pytest_approx(0.4)


async def test_a_refund_cannot_exceed_the_order(db):
    me = await make_customer(db)
    item = await make_product(db)
    (order,) = await sell(db, me, item, 1)
    await refund(db, order, 5000, "defect", decided_at=DECIDED)  # more than the 1000 total
    await jobs.run_refresh(db, NOW)
    found = await row(db, item)
    assert found.refund_w <= found.units_w + 1e-9


async def test_only_approved_refunds_count(db):
    me = await make_customer(db)
    item = await make_product(db)
    orders = await sell(db, me, item, 3)
    await refund(db, orders[0], 1000, decided_at=DECIDED, status=RefundRequestStatus.REQUESTED)
    await refund(db, orders[1], 1000, decided_at=DECIDED, status=RefundRequestStatus.REJECTED)
    await refund(db, orders[2], 1000, decided_at=DECIDED, status=RefundRequestStatus.CANCELLED)
    await jobs.run_refresh(db, NOW)
    assert (await row(db, item)).refund_w == 0


async def test_a_refund_inside_the_settle_window_is_left_to_the_settle_rule(db):
    me = await make_customer(db)
    item = await make_product(db)
    (order,) = await sell(db, me, item, 1)
    await refund(db, order, 1000, "defect", decided_at=SOLD + timedelta(hours=3))
    await jobs.run_refresh(db, NOW)
    assert (await row(db, item)).refund_w == 0
    assert (await state(db)).refund_cursor_at is not None  # consumed, not stuck


async def test_a_refund_waits_until_its_sale_has_been_counted(db):
    me = await make_customer(db)
    item = await make_product(db)
    (order,) = await sell(db, me, item, 1)
    await refund(db, order, 1000, "defect", decided_at=DECIDED)
    # The count step has not reached the sale yet (it is still inside the settle window).
    report = await jobs.fold_refunds(db, await _locked(db), SOLD + timedelta(hours=2))
    assert report == {"refunds": 0, "waiting": 1}
    assert (await state(db)).refund_cursor_at is None  # nothing skipped
    await jobs.run_refresh(db, NOW)  # now the sale counts first, then the refund
    assert (await row(db, item)).refund_w > 0


async def _locked(db):
    from domains.catalog import recommendation_repository as repo

    return await repo.lock_state(db)


async def test_refunds_behind_a_waiting_one_wait_with_it(db):
    me = await make_customer(db)
    old, fresh = await make_product(db), await make_product(db)
    (settled,) = await sell(db, me, old, 1)
    (recent,) = await sell(db, me, fresh, 1, paid_at=NOW - timedelta(hours=30))
    await refund(db, recent, 1000, decided_at=NOW - timedelta(hours=2))  # sale not counted yet
    await refund(db, settled, 1000, decided_at=NOW - timedelta(hours=1))  # behind it in line
    await jobs.run_refresh(db, NOW - timedelta(hours=29))
    assert (await row(db, old)).refund_w == 0  # order kept: never skipped past the waiting one
    await jobs.run_refresh(db, NOW)
    assert (await row(db, old)).refund_w > 0 and (await row(db, fresh)).refund_w > 0


# --- the guard -----------------------------------------------------------------------------


async def test_a_product_refunded_far_more_than_the_catalog_is_held_back(db):
    _, bad, good = await shop(db)
    report = await jobs.run_refresh(db, NOW)
    assert report["guard"]["held_back"] == 1
    assert (await row(db, bad)).held_back is True
    assert (await row(db, good)).held_back is False
    assert 0 < (await state(db)).refund_prior < 0.2  # the average the bad one is measured by


async def test_a_few_sales_cannot_hold_a_product_back(db):
    _, bad, _ = await shop(db, bad_sold=4, bad_refunded=4)  # every sale refunded, but only 4
    await jobs.run_refresh(db, NOW)
    assert (await row(db, bad)).held_back is False


async def test_a_modest_refund_rate_is_left_alone(db):
    _, bad, _ = await shop(db, bad_sold=40, bad_refunded=2)  # 5%
    await jobs.run_refresh(db, NOW)
    assert (await row(db, bad)).held_back is False


async def test_a_shop_where_everything_comes_back_holds_nothing_back(db):
    me = await make_customer(db)
    items = [await make_product(db) for _ in range(3)]
    for item in items:
        for order in await sell(db, me, item, 20):
            await refund(db, order, 1000, "defect", decided_at=DECIDED)
    report = await jobs.run_refresh(db, NOW)
    assert report["guard"]["held_back"] == 0  # unusual means unusual for this catalog


async def test_more_sales_lift_a_flag_and_time_lets_it_lapse(db):
    me, bad, _ = await shop(db)
    await jobs.run_refresh(db, NOW)
    assert (await row(db, bad)).held_back is True
    await sell(db, me, bad, 80, paid_at=NOW)  # it sells well afterwards, with no more refunds
    await jobs.run_refresh(db, NOW + timedelta(hours=25))
    assert (await row(db, bad)).held_back is False


async def test_the_flag_fades_by_itself_when_a_product_stops_selling(db):
    _, bad, _ = await shop(db)
    await jobs.run_refresh(db, NOW)
    assert (await row(db, bad)).held_back is True
    # Nothing more happens for a year: the evidence has faded below the sales floor.
    await jobs.run_refresh(db, NOW + timedelta(days=365))
    assert (await row(db, bad)).held_back is False


async def test_the_sweep_runs_once_a_day(db):
    await shop(db)
    first = await jobs.run_refresh(db, NOW)
    assert first["guard"]["swept"] is True
    assert (await jobs.run_refresh(db, NOW + timedelta(hours=1)))["guard"] == {"swept": False}
    assert (await jobs.run_refresh(db, NOW + timedelta(days=1)))["guard"]["swept"] is True


async def test_thresholds_can_be_tuned(db, monkeypatch):
    _, bad, _ = await shop(db)
    monkeypatch.setenv("REFUND_GUARD_MIN_PERCENT", "90")
    await jobs.run_refresh(db, NOW)
    assert (await row(db, bad)).held_back is False
