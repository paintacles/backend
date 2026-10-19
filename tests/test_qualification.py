"""Who qualifies: the closed set of rules, over settled orders only."""

import uuid
from datetime import UTC, datetime

import pytest

from domains.customers.models import Customer
from domains.orders.models import OrderStatus
from domains.promotions import qualification as q
from shared.fx import FxRate, to_usd_minor
from tests.rewards_support import customer, settled_order
from tests.test_cart_quote_checkout import _product


def rule(*rules, match="all"):
    return q.Qualification.model_validate({"match": match, "rules": list(rules)})


async def test_a_milestone_counts_settled_orders_only(client, db):
    _, cid, _ = await customer(client)
    for _ in range(3):
        await settled_order(db, cid)
    only_two = rule({"type": "orders_count", "min": 3})
    assert await q.qualifies(db, only_two, cid)
    assert not await q.qualifies(db, rule({"type": "orders_count", "min": 4}), cid)


@pytest.mark.parametrize(
    "case",
    [
        {"days_ago": 10},  # delivered too recently: still inside the defect window
        {"status": OrderStatus.PAID},
        {"status": OrderStatus.CANCELLED},
        {"status": OrderStatus.REFUNDED},
        {"refunded": True},  # any refund at all, even if the order says fulfilled
    ],
)
async def test_orders_that_have_not_settled_do_not_count(client, db, case):
    _, cid, _ = await customer(client)
    await settled_order(db, cid, **case)
    assert not await q.qualifies(db, rule({"type": "orders_count", "min": 1}), cid)


async def test_an_order_without_a_delivery_event_never_counts(client, db):
    from sqlalchemy import delete

    from domains.orders.models import OrderEvent

    _, cid, _ = await customer(client)
    order = await settled_order(db, cid)
    await db.execute(delete(OrderEvent).where(OrderEvent.order_id == order.id))
    assert not await q.qualifies(db, rule({"type": "orders_count", "min": 1}), cid)


async def test_the_settling_period_is_configurable(client, db, monkeypatch):
    _, cid, _ = await customer(client)
    await settled_order(db, cid, days_ago=10)
    want = rule({"type": "orders_count", "min": 1})
    assert not await q.qualifies(db, want, cid)
    monkeypatch.setenv("REWARD_SETTLE_DAYS", "7")
    assert await q.qualifies(db, want, cid)
    monkeypatch.setenv("REWARD_SETTLE_DAYS", "0")
    assert await q.qualifies(db, want, cid)


async def test_frequency_counts_orders_in_the_window(client, db):
    _, cid, _ = await customer(client)
    for days in (35, 40, 100):  # settled a month or more ago
        await settled_order(db, cid, days_ago=days)
    recent = rule({"type": "orders_in_window", "min": 2, "days": 60})
    assert await q.qualifies(db, recent, cid)
    assert not await q.qualifies(db, rule({"type": "orders_in_window", "min": 3, "days": 60}), cid)
    assert await q.qualifies(db, rule({"type": "orders_in_window", "min": 3, "days": 120}), cid)


async def test_spend_is_measured_in_usd_whatever_the_order_currency(client, db):
    _, cid, _ = await customer(client)
    await settled_order(db, cid, usd=4000)
    eur = await settled_order(db, cid, usd=3500, currency="EUR")
    eur.total_minor = 3150  # what they paid in euros; its USD worth is the 3500
    await db.flush()
    assert await q.qualifies(db, rule({"type": "lifetime_spend", "min_usd_minor": 7500}), cid)
    assert not await q.qualifies(db, rule({"type": "lifetime_spend", "min_usd_minor": 7501}), cid)


async def test_the_birthday_month_rule_is_true_only_in_that_month(client, db):
    _, cid, _ = await customer(client)
    row = await db.get(Customer, cid)
    month = datetime.now(UTC).month
    row.birthday_month = month
    await db.flush()
    want = rule({"type": "birthday_month"})
    assert await q.qualifies(db, want, cid)
    row.birthday_month = month % 12 + 1
    await db.flush()
    assert not await q.qualifies(db, want, cid)
    row.birthday_month = None
    await db.flush()
    assert not await q.qualifies(db, want, cid)


async def test_buying_a_product_qualifies_only_when_it_was_settled(client, db, admin_headers):
    pid, (vid,) = await _product(client, admin_headers)
    _, bought, _ = await customer(client)
    _, other, _ = await customer(client)
    _, recent, _ = await customer(client)
    await settled_order(db, bought, variant_id=uuid.UUID(vid))
    await settled_order(db, other)  # an order of something else
    await settled_order(db, recent, variant_id=uuid.UUID(vid), days_ago=3)
    want = rule({"type": "purchased_product", "product_id": pid})
    assert await q.qualifies(db, want, bought)
    assert not await q.qualifies(db, want, other)
    assert not await q.qualifies(db, want, recent)


async def test_buying_from_a_collection_follows_the_collections_membership(
    client, db, admin_headers
):
    from tests.test_catalog_collections import _add, _collection

    pid, (vid,) = await _product(client, admin_headers)
    coll = await _collection(client, admin_headers)
    await _add(client, admin_headers, coll["id"], pid)
    _, buyer, _ = await customer(client)
    await settled_order(db, buyer, variant_id=uuid.UUID(vid))
    assert await q.qualifies(
        db, rule({"type": "purchased_collection", "collection_id": coll["id"]}), buyer
    )
    gone = rule({"type": "purchased_collection", "collection_id": str(uuid.uuid4())})
    assert not await q.qualifies(db, gone, buyer)  # a missing collection matches no one


async def test_all_and_any_combine_rules(client, db):
    _, cid, _ = await customer(client)
    await settled_order(db, cid, usd=1000)
    one = {"type": "orders_count", "min": 1}
    big = {"type": "lifetime_spend", "min_usd_minor": 99_999}
    assert not await q.qualifies(db, rule(one, big, match="all"), cid)
    assert await q.qualifies(db, rule(one, big, match="any"), cid)


async def test_deleted_accounts_and_counts(client, db):
    _, kept, _ = await customer(client)
    _, gone, _ = await customer(client, marketing=False)
    for cid in (kept, gone):
        await settled_order(db, cid)
    (await db.get(Customer, gone)).deleted_at = datetime.now(UTC)
    await db.flush()
    want = rule({"type": "orders_count", "min": 1})
    assert await q.qualifies(db, want, kept) and not await q.qualifies(db, want, gone)
    assert await q.count(db, want) == 1
    assert await q.count(db, want, marketing_only=True) == 1
    ids = await q.customers_after(db, want, after=None, limit=10, marketing_only=False)
    assert ids == [kept]


async def test_no_rule_means_every_live_account(client, db):
    _, a, _ = await customer(client)
    _, b, _ = await customer(client, marketing=False)
    everyone = await q.count(db, None)
    consenting = await q.count(db, None, marketing_only=True)
    assert everyone >= 2 and 1 <= consenting < everyone
    assert await q.qualifies(db, None, a) and await q.qualifies(db, None, b)


def test_the_rules_are_a_closed_set():
    for bad in (
        {"type": "inactive_for_days", "days": 90},
        {"type": "first_order"},
        {"type": "orders_count", "min": 0},
        {"type": "orders_count", "min": 1, "extra": 1},
        {"type": "orders_in_window", "min": 1, "days": 30},
    ):
        with pytest.raises(ValueError):
            q.Qualification.model_validate({"rules": [bad]})
    with pytest.raises(ValueError):
        q.Qualification.model_validate({"rules": []})
    with pytest.raises(ValueError):
        q.Qualification.model_validate({"rules": [{"type": "birthday_month"}] * 6})


def test_the_settling_period_is_bounded(monkeypatch):
    from core.config import ConfigError, reward_settle_days

    assert reward_settle_days() == 30
    for bad in ("-1", "366", "later"):
        monkeypatch.setenv("REWARD_SETTLE_DAYS", bad)
        with pytest.raises(ConfigError):
            reward_settle_days()


def test_converting_back_to_usd_rounds_down():
    from decimal import Decimal

    rate = FxRate("EUR", Decimal("0.9"), 1, datetime.now(UTC))
    assert to_usd_minor(900, rate) == 1000
    assert to_usd_minor(899, rate) == 998  # never rounds up into a threshold
    assert to_usd_minor(5, None) == 5
    with pytest.raises(ValueError):
        to_usd_minor(-1, rate)
