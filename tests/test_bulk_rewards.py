"""Bulk orders and the things that learn from orders: reward qualification and recommendations.

An organizer's 100 shirt order says nothing about retail behaviour, so it is kept out of the
retail rules and the recommendation counts, and has a rule of its own."""

from uuid import UUID

import pytest
from sqlalchemy import select

from domains.catalog import recommendation_service as service
from domains.catalog.recommendation_models import ProductPair
from domains.orders.models import ORDER_KIND_BULK
from domains.promotions import qualification
from domains.promotions.qualification import Qualification
from tests import rewards_support as rs
from tests.recommendation_support import NOW, make_customer, make_products, together
from tests.test_recommendation_api import LONG_AGO, counted


@pytest.fixture(autouse=True)
def _today_is_the_day_the_orders_were_placed(monkeypatch):
    monkeypatch.setattr(service, "_today", lambda: NOW.date())


def _rule(**rule) -> Qualification:
    return Qualification.model_validate({"match": "all", "rules": [rule]})


async def _qualifies(db, customer_id: UUID, **rule) -> bool:
    return await qualification.qualifies(db, _rule(**rule), customer_id)


async def _bulk(db, customer_id, **kw):
    order = await rs.settled_order(db, customer_id, **kw)
    order.kind = ORDER_KIND_BULK
    await db.flush()
    return order


async def test_a_bulk_order_does_not_count_toward_the_retail_rules(client, db):
    _, cid, _ = await rs.customer(client)
    await rs.settled_order(db, cid, usd=5000)
    await _bulk(db, cid, usd=40_000)
    assert await _qualifies(db, cid, type="orders_count", min=1)
    assert not await _qualifies(db, cid, type="orders_count", min=2)  # one retail order only
    assert not await _qualifies(db, cid, type="lifetime_spend", min_usd_minor=6000)
    assert await _qualifies(db, cid, type="lifetime_spend", min_usd_minor=5000)
    assert not await _qualifies(db, cid, type="orders_in_window", min=2, days=365)


async def test_bulk_orders_have_a_rule_of_their_own(client, db):
    _, buyer_id, _ = await rs.customer(client)
    _, retail_id, _ = await rs.customer(client)
    await _bulk(db, buyer_id)
    await rs.settled_order(db, retail_id)
    assert await _qualifies(db, buyer_id, type="bulk_orders_count", min=1)
    assert not await _qualifies(db, buyer_id, type="bulk_orders_count", min=2)
    assert not await _qualifies(db, retail_id, type="bulk_orders_count", min=1)
    await _bulk(db, buyer_id)
    assert await _qualifies(db, buyer_id, type="bulk_orders_count", min=2)


async def test_a_refunded_or_unsettled_bulk_order_does_not_count(client, db):
    _, cid, _ = await rs.customer(client)
    await _bulk(db, cid, refunded=True)
    await _bulk(db, cid, days_ago=1)  # delivered too recently to be settled
    assert not await _qualifies(db, cid, type="bulk_orders_count", min=1)


async def test_a_bulk_reward_can_be_set_up_by_an_admin(client, db, admin_headers):
    made = await rs.create(
        client,
        admin_headers,
        qualification={"match": "all", "rules": [{"type": "bulk_orders_count", "min": 1}]},
    )
    assert made.status_code == 201, made.text[:400]
    wrong = await rs.create(
        client,
        admin_headers,
        qualification={"match": "all", "rules": [{"type": "bulk_orders_count", "min": 0}]},
    )
    assert wrong.status_code == 422


async def test_bulk_orders_are_not_counted_for_recommendations(db):
    me = await make_customer(db)
    a, b, c = await make_products(db, 3)
    for order in await together(db, me, a, b, 3, paid_at=LONG_AGO):
        order.kind = ORDER_KIND_BULK
    await together(db, me, a, c, 3, paid_at=LONG_AGO)
    await db.flush()
    await counted(db)
    pairs = (await db.execute(select(ProductPair))).scalars().all()
    held = {frozenset((p.product_a, p.product_b)) for p in pairs}
    assert frozenset((a.id, c.id)) in held  # the retail orders were counted
    assert frozenset((a.id, b.id)) not in held  # the bulk orders were not
