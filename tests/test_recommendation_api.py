"""Recommendations over HTTP: what a product page, the home page, a cart and an account are
shown, that it is always current about what can be bought, and that admins can steer it."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import event, select

from core.security import verify_token
from domains.admin.models import AdminAuditLog
from domains.catalog import recommendation_jobs as jobs
from domains.catalog import recommendation_repository as repo
from domains.catalog import recommendation_service as service
from domains.catalog.models import ProductStatus
from domains.catalog.recommendation_models import (
    ProductPair,
    ProductStats,
    ProductView,
)
from domains.orders.models import Cart, CartItem
from main import app
from tests.recommendation_support import (
    NOW,
    P,
    make_customer,
    make_product,
    make_products,
    paid_order,
    together,
    variant,
)

LONG_AGO = NOW - timedelta(days=3)


@pytest.fixture(autouse=True)
def _today_is_the_day_the_orders_were_placed(monkeypatch):
    """Pairs fade with the real date; the tests place orders on a fixed one."""
    monkeypatch.setattr(service, "_today", lambda: NOW.date())


async def recs(client, product, headers=None, **params):
    reply = await client.get(
        f"{P}/products/{product.id}/recommendations", params=params, headers=headers
    )
    assert reply.status_code == 200, reply.text[:300]
    return reply.json()["items"]


def ids(items):
    return [i["product"]["id"] for i in items]


def sources(items):
    return [i["reason"]["source"] for i in items]


async def counted(db, now=None):
    """Run the refresh as the scheduler would, a while after the orders were placed."""
    return await jobs.run_refresh(db, now or NOW)


async def similar(db, product, others):
    """Set a product's similar list by hand (replacing any the refresh made)."""
    await repo.save_similar(db, product.id, "x", NOW, [[str(o.id), score] for o, score in others])
    await db.flush()


# --- the product page -------------------------------------------------------------------


async def test_bought_together_needs_three_sales_and_says_how_many(client, db):
    me = await make_customer(db)
    a, twice, thrice = await make_products(db, 3)
    await together(db, me, a, twice, 2, paid_at=LONG_AGO)
    await together(db, me, a, thrice, 3, paid_at=LONG_AGO)
    await counted(db)
    items = await recs(client, a)
    reasons = {i["product"]["id"]: i["reason"] for i in items}
    assert reasons[str(thrice.id)] == {"source": "bought_together", "times": 3}
    assert reasons[str(twice.id)]["source"] != "bought_together"


async def test_a_niche_partner_beats_a_best_seller_that_is_in_every_order(client, db):
    me = await make_customer(db)
    a, niche, bestseller = await make_products(db, 3)
    await together(db, me, a, niche, 4, paid_at=LONG_AGO)
    await together(db, me, a, bestseller, 4, paid_at=LONG_AGO)
    others = await make_products(db, 3)
    for other in others:
        for _ in range(12):
            await paid_order(db, me, [bestseller, other], paid_at=LONG_AGO)
    await counted(db)
    assert ids(await recs(client, a))[:2] == [str(niche.id), str(bestseller.id)]


async def test_an_old_pairing_stops_being_suggested(client, db):
    me = await make_customer(db)
    a, old = await make_products(db, 2)
    await together(db, me, a, old, 5, paid_at=NOW - timedelta(days=400))
    await counted(db)
    assert str(old.id) not in [
        i
        for i, s in zip(ids(await recs(client, a)), sources(await recs(client, a)))
        if s == "bought_together"
    ]


async def test_similar_products_fill_in_and_the_stronger_evidence_leads(client, db):
    me = await make_customer(db)
    a, buddy, twin, other = await make_products(db, 4)
    await together(db, me, a, buddy, 3, paid_at=LONG_AGO)
    await counted(db)
    await similar(db, a, [(twin, 0.9), (other, 0.3)])
    items = await recs(client, a)
    assert ids(items)[:3] == [str(buddy.id), str(twin.id), str(other.id)]
    assert sources(items)[:3] == ["bought_together", "similar", "similar"]


async def test_a_product_is_never_recommended_to_itself_or_twice(client, db):
    me = await make_customer(db)
    a, b = await make_products(db, 2)
    await together(db, me, a, b, 3, paid_at=LONG_AGO)
    await counted(db)
    await similar(db, a, [(a, 1.0), (b, 0.9)])
    listed = ids(await recs(client, a))
    assert str(a.id) not in listed and listed.count(str(b.id)) == 1


async def test_what_cannot_be_bought_is_dropped_at_once_without_a_refresh(client, db):
    me = await make_customer(db)
    a, b, c = await make_products(db, 3)
    await together(db, me, a, b, 3, paid_at=LONG_AGO)
    await together(db, me, a, c, 3, paid_at=LONG_AGO)
    await counted(db)
    assert {str(b.id), str(c.id)} <= set(ids(await recs(client, a)))
    b.variants[0].attributes = {"provider_available": False}
    c.status = ProductStatus.ARCHIVED
    await db.flush()
    listed = ids(await recs(client, a))
    assert str(b.id) not in listed and str(c.id) not in listed


async def test_draft_products_are_never_recommended(client, db):
    me = await make_customer(db)
    a, draft = await make_products(db, 2)
    draft.status = ProductStatus.DRAFT
    await together(db, me, a, draft, 4, paid_at=LONG_AGO)
    await counted(db)
    await similar(db, a, [(draft, 1.0)])
    assert str(draft.id) not in ids(await recs(client, a))


async def test_the_list_is_never_empty_for_a_store_with_no_sales(client, db):
    a, b, c = await make_products(db, 3)
    items = await recs(client, a)
    assert set(sources(items)) == {"new"} and set(ids(items)) == {str(b.id), str(c.id)}


async def test_trending_then_new_fill_what_evidence_leaves(client, db):
    me = await make_customer(db)
    a, buddy, hot, fresh = await make_products(db, 4)
    await together(db, me, a, buddy, 3, paid_at=LONG_AGO)
    for _ in range(3):
        await paid_order(db, me, [hot], paid_at=LONG_AGO)
    await counted(db)
    items = await recs(client, a)
    assert sources(items)[0] == "bought_together"
    assert "trending" in sources(items) and sources(items)[-1] == "new"
    assert ids(items).index(str(hot.id)) < ids(items).index(str(fresh.id))


async def test_limit_is_respected_and_bounded(client, db):
    seed, *rest = await make_products(db, 8)
    assert len(await recs(client, seed, limit=3)) == 3
    assert len(await recs(client, seed, limit=24)) == len(rest)
    for bad in (0, 25, -1):
        reply = await client.get(f"{P}/products/{seed.id}/recommendations", params={"limit": bad})
        assert reply.status_code == 422


async def test_the_page_of_a_hidden_or_unknown_product_does_not_exist_for_the_public(
    client, db, admin_headers
):
    draft = await make_product(db, status=ProductStatus.DRAFT)
    await make_product(db)
    url = f"{P}/products/{draft.id}/recommendations"
    assert (await client.get(url)).status_code == 404
    assert (await client.get(f"{P}/products/{uuid.uuid4()}/recommendations")).status_code == 404
    assert (await client.get(url, headers=admin_headers)).status_code == 200


async def test_items_are_the_storefront_view_in_the_asked_currency(client, db):
    from tests.search_support import rate

    await rate(db, "NGN", per_usd="1500")
    a = await make_product(db)
    await make_product(db, variants=[variant(1000)])
    item = (await recs(client, a, currency="NGN"))[0]
    assert item["product"]["variants"][0]["price_minor"] == 1_500_000
    assert "provider" not in item["product"].get("metafields", {})


async def test_caching_is_public_for_shoppers_and_private_for_admins(client, db, admin_headers):
    a = await make_product(db)
    await make_product(db)
    url = f"{P}/products/{a.id}/recommendations"
    assert (await client.get(url)).headers["cache-control"] == "public, max-age=300"
    assert (await client.get(url, headers=admin_headers)).headers[
        "cache-control"
    ] == "private, no-store"


async def test_a_read_costs_a_handful_of_queries(client, db):
    me = await make_customer(db)
    seed, *rest = await make_products(db, 12)
    for other in rest[:6]:
        await together(db, me, seed, other, 3, paid_at=LONG_AGO)
    await counted(db)
    await similar(db, seed, [(o, 0.5) for o in rest[6:]])
    engine = db.get_bind().sync_engine if hasattr(db.get_bind(), "sync_engine") else db.get_bind()
    statements: list[str] = []

    def count(_conn, _cursor, statement, *_rest):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        assert len(await recs(client, seed)) == 8
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(statements) <= 12, [x[:90].replace(chr(10), " ") for x in statements]


# --- home page --------------------------------------------------------------------------


async def test_trending_endpoint_lists_what_sold_lately(client, db):
    me = await make_customer(db)
    hot, other = await make_products(db, 2)
    for _ in range(3):
        await paid_order(db, me, [hot], paid_at=LONG_AGO)
    await counted(db)
    reply = await client.get(f"{P}/recommendations/trending")
    assert reply.status_code == 200
    assert reply.headers["cache-control"] == "public, max-age=300"
    items = reply.json()["items"]
    assert ids(items) == [str(hot.id), str(other.id)] and sources(items) == ["trending", "new"]


# --- cart -------------------------------------------------------------------------------


def customer_id(headers) -> uuid.UUID:
    return uuid.UUID(verify_token(headers["Authorization"].split()[1]).sub)


async def put_in_cart(db, customer, products):
    cart = Cart(customer_id=customer)
    db.add(cart)
    await db.flush()
    for each in products:
        db.add(CartItem(cart_id=cart.id, variant_id=each.variants[0].id, quantity=1))
    await db.flush()


async def test_the_cart_gets_what_goes_with_it_and_never_what_is_in_it(
    client, db, customer_headers
):
    buyer = await make_customer(db)
    in_cart, partner, bystander = await make_products(db, 3)
    await together(db, buyer, in_cart, partner, 3, paid_at=LONG_AGO)
    await counted(db)
    await put_in_cart(db, customer_id(customer_headers), [in_cart])
    reply = await client.get(f"{P}/recommendations/cart", headers=customer_headers)
    assert reply.status_code == 200
    assert reply.headers["cache-control"] == "private, no-store"
    items = reply.json()["items"]
    assert ids(items)[0] == str(partner.id) and str(in_cart.id) not in ids(items)
    assert str(bystander.id) in ids(items)


async def test_an_empty_or_missing_cart_gets_the_general_list(client, db, customer_headers):
    await make_product(db)
    reply = await client.get(f"{P}/recommendations/cart", headers=customer_headers)
    assert reply.status_code == 200 and len(reply.json()["items"]) == 1


async def test_cart_and_account_picks_need_a_signed_in_customer(client, db, admin_headers):
    for path in ("cart", "me"):
        assert (await client.get(f"{P}/recommendations/{path}")).status_code == 401
        assert (
            await client.get(f"{P}/recommendations/{path}", headers=admin_headers)
        ).status_code == 403


async def test_another_customers_cart_is_never_used(client, db, customer_headers):
    buyer = await make_customer(db)
    mine, theirs, partner = await make_products(db, 3)
    await together(db, buyer, theirs, partner, 3, paid_at=LONG_AGO)
    await counted(db)
    other = await make_customer(db)
    await put_in_cart(db, other.id, [theirs])
    items = (await client.get(f"{P}/recommendations/cart", headers=customer_headers)).json()[
        "items"
    ]
    assert "bought_together" not in sources(items)  # nothing about their cart leaked in
    assert mine is not None


# --- account ----------------------------------------------------------------------------


async def test_account_picks_come_from_the_customers_own_purchases_and_skip_what_they_own(
    client, db, customer_headers
):
    stranger = await make_customer(db)
    me = customer_id(customer_headers)
    owned, partner, also_owned, unrelated = await make_products(db, 4)
    await together(db, stranger, owned, partner, 3, paid_at=LONG_AGO)
    await together(db, stranger, owned, also_owned, 3, paid_at=LONG_AGO)
    await counted(db)
    mine = await db.get(__import__("domains.customers.models", fromlist=["Customer"]).Customer, me)
    await paid_order(db, mine, [owned, also_owned], paid_at=LONG_AGO)
    reply = await client.get(f"{P}/recommendations/me", headers=customer_headers)
    body = reply.json()
    assert reply.headers["cache-control"] == "private, no-store"
    assert body["personalized"] is True
    assert ids(body["items"])[0] == str(partner.id)
    assert not {str(owned.id), str(also_owned.id)} & set(ids(body["items"]))
    assert str(unrelated.id) in ids(body["items"])


async def test_a_customer_with_no_history_gets_the_general_list_and_is_told_so(
    client, db, customer_headers
):
    await make_products(db, 2)
    body = (await client.get(f"{P}/recommendations/me", headers=customer_headers)).json()
    assert body["personalized"] is False and len(body["items"]) == 2


async def test_cancelled_purchases_do_not_shape_account_picks(client, db, customer_headers):
    from domains.orders.models import OrderStatus

    mine = await db.get(
        __import__("domains.customers.models", fromlist=["Customer"]).Customer,
        customer_id(customer_headers),
    )
    bought = await make_product(db)
    await paid_order(db, mine, [bought], paid_at=LONG_AGO, status=OrderStatus.CANCELLED)
    body = (await client.get(f"{P}/recommendations/me", headers=customer_headers)).json()
    assert body["personalized"] is False and str(bought.id) in ids(body["items"])


# --- overrides --------------------------------------------------------------------------


async def audit_rows(db, action):
    return list(
        (await db.execute(select(AdminAuditLog).where(AdminAuditLog.action == action))).scalars()
    )


def overrides_url(product):
    return f"{P}/products/{product.id}/recommendation-overrides"


async def test_a_pin_leads_and_an_exclusion_removes(client, db, admin_headers):
    me = await make_customer(db)
    a, buddy, twin, pinned = await make_products(db, 4)
    await together(db, me, a, buddy, 3, paid_at=LONG_AGO)
    await similar(db, a, [(twin, 0.9)])
    await counted(db)
    first = await client.post(
        overrides_url(a),
        json={"related_id": str(pinned.id), "action": "pin"},
        headers=admin_headers,
    )
    assert first.status_code == 201 and first.json()["action"] == "pin"
    gone = await client.post(
        overrides_url(a),
        json={"related_id": str(buddy.id), "action": "exclude"},
        headers=admin_headers,
    )
    assert gone.status_code == 201
    items = await recs(client, a)
    assert ids(items)[:2] == [str(pinned.id), str(twin.id)]
    assert sources(items)[0] == "pinned" and str(buddy.id) not in ids(items)


async def test_pins_keep_the_order_they_were_added_in(client, db, admin_headers):
    a, first, second, third = await make_products(db, 4)
    for each in (second, first, third):
        await client.post(
            overrides_url(a),
            json={"related_id": str(each.id), "action": "pin"},
            headers=admin_headers,
        )
    assert ids(await recs(client, a))[:3] == [str(second.id), str(first.id), str(third.id)]


async def test_repeating_an_override_changes_nothing_and_is_not_audited_again(
    client, db, admin_headers
):
    a, b = await make_products(db, 2)
    body = {"related_id": str(b.id), "action": "pin"}
    assert (
        await client.post(overrides_url(a), json=body, headers=admin_headers)
    ).status_code == 201
    assert (
        await client.post(overrides_url(a), json=body, headers=admin_headers)
    ).status_code == 200
    assert len(await audit_rows(db, "recommendation_pinned")) == 1


async def test_a_product_is_pinned_or_excluded_never_both(client, db, admin_headers):
    a, b = await make_products(db, 2)
    await client.post(
        overrides_url(a), json={"related_id": str(b.id), "action": "pin"}, headers=admin_headers
    )
    switched = await client.post(
        overrides_url(a), json={"related_id": str(b.id), "action": "exclude"}, headers=admin_headers
    )
    assert switched.status_code == 200 and switched.json()["action"] == "exclude"
    listed = (await client.get(overrides_url(a), headers=admin_headers)).json()
    assert [(o["related_id"], o["action"]) for o in listed["items"]] == [(str(b.id), "exclude")]
    assert str(b.id) not in ids(await recs(client, a))
    assert len(await audit_rows(db, "recommendation_excluded")) == 1


async def test_removing_an_override_restores_the_default(client, db, admin_headers):
    a, b = await make_products(db, 2)
    await client.post(
        overrides_url(a), json={"related_id": str(b.id), "action": "exclude"}, headers=admin_headers
    )
    assert str(b.id) not in ids(await recs(client, a))
    gone = await client.delete(f"{overrides_url(a)}/{b.id}", headers=admin_headers)
    assert gone.status_code == 204
    assert str(b.id) in ids(await recs(client, a))
    again = await client.delete(f"{overrides_url(a)}/{b.id}", headers=admin_headers)
    assert again.status_code == 404 and again.json()["error"]["code"] == "override_not_found"
    removed = await audit_rows(db, "recommendation_override_removed")
    assert len(removed) == 1 and removed[0].meta["was"] == "exclude"


async def test_override_errors(client, db, admin_headers):
    a, b = await make_products(db, 2)
    me = {"related_id": str(a.id), "action": "pin"}
    assert (await client.post(overrides_url(a), json=me, headers=admin_headers)).status_code == 422
    ghost = {"related_id": str(uuid.uuid4()), "action": "pin"}
    assert (
        await client.post(overrides_url(a), json=ghost, headers=admin_headers)
    ).status_code == 404
    nowhere = f"{P}/products/{uuid.uuid4()}/recommendation-overrides"
    assert (
        await client.post(
            nowhere, json={"related_id": str(b.id), "action": "pin"}, headers=admin_headers
        )
    ).status_code == 404
    assert (await client.get(nowhere, headers=admin_headers)).status_code == 404
    bad = {"related_id": str(b.id), "action": "boost"}
    assert (await client.post(overrides_url(a), json=bad, headers=admin_headers)).status_code == 422
    assert await audit_rows(db, "recommendation_pinned") == []


async def test_only_admins_manage_overrides(client, db, customer_headers):
    a, b = await make_products(db, 2)
    body = {"related_id": str(b.id), "action": "pin"}
    assert (await client.post(overrides_url(a), json=body)).status_code == 401
    assert (
        await client.post(overrides_url(a), json=body, headers=customer_headers)
    ).status_code == 403
    assert (await client.get(overrides_url(a), headers=customer_headers)).status_code == 403
    assert (
        await client.delete(f"{overrides_url(a)}/{b.id}", headers=customer_headers)
    ).status_code == 403


async def test_overrides_are_audited_with_who_and_what(client, db, admin_headers):
    a, b = await make_products(db, 2)
    await client.post(
        overrides_url(a), json={"related_id": str(b.id), "action": "pin"}, headers=admin_headers
    )
    (row,) = await audit_rows(db, "recommendation_pinned")
    assert (row.target_type, row.target_id) == ("product", str(a.id))
    assert row.meta["related_id"] == str(b.id) and row.admin_email


async def test_the_override_list_is_paginated(client, db, admin_headers):
    a, *rest = await make_products(db, 4)
    for each in rest:
        await client.post(
            overrides_url(a),
            json={"related_id": str(each.id), "action": "pin"},
            headers=admin_headers,
        )
    page = (
        await client.get(overrides_url(a), params={"page_size": 2}, headers=admin_headers)
    ).json()
    assert page["total"] == 3 and len(page["items"]) == 2 and page["pages"] == 2


# --- the view beacon --------------------------------------------------------------------


async def views(db):
    return list((await db.execute(select(ProductView))).scalars())


async def test_a_sampled_view_is_counted_for_the_day(client, db, monkeypatch):
    monkeypatch.setattr(service, "_sampled", lambda: True)
    a = await make_product(db)
    for _ in range(3):
        assert (await client.post(f"{P}/products/{a.id}/view")).status_code == 204
    (row,) = await views(db)
    assert row.product_id == a.id and row.views == 3 * service.VIEW_AMOUNT


async def test_an_unsampled_view_touches_nothing(client, db, monkeypatch):
    monkeypatch.setattr(service, "_sampled", lambda: False)
    a = await make_product(db)
    assert (await client.post(f"{P}/products/{a.id}/view")).status_code == 204
    assert await views(db) == []


async def test_views_of_unknown_or_hidden_products_are_not_counted_and_say_nothing(
    client, db, monkeypatch
):
    monkeypatch.setattr(service, "_sampled", lambda: True)
    draft = await make_product(db, status=ProductStatus.DRAFT)
    for target in (draft.id, uuid.uuid4()):
        assert (await client.post(f"{P}/products/{target}/view")).status_code == 204
    assert await views(db) == []


async def test_roughly_one_view_in_five_is_recorded(monkeypatch):
    hits = sum(service._sampled() for _ in range(20_000))
    assert 3_400 < hits < 4_600
    assert service.VIEW_SAMPLE * service.VIEW_AMOUNT == pytest.approx(1.0)  # unbiased


async def test_views_reach_trending_after_the_next_refresh(client, db, monkeypatch):
    monkeypatch.setattr(service, "_sampled", lambda: True)
    quiet, watched = await make_products(db, 2)
    for _ in range(40):
        await client.post(f"{P}/products/{watched.id}/view")
    await counted(db)
    stats = (
        await db.execute(select(ProductStats).where(ProductStats.product_id == watched.id))
    ).scalar_one()
    assert stats.views_w > 100
    items = (await client.get(f"{P}/recommendations/trending")).json()["items"]
    assert ids(items)[0] == str(watched.id) and quiet is not None


# --- status and the serverless route ----------------------------------------------------


async def test_status_shows_how_current_things_are(client, db, admin_headers):
    me = await make_customer(db)
    a, b = await make_products(db, 2)
    await together(db, me, a, b, 2, paid_at=LONG_AGO)
    await paid_order(db, me, [a], paid_at=NOW)
    before = (await client.get(f"{P}/recommendations/status", headers=admin_headers)).json()
    assert before["counted_through"] is None and before["live_products"] == 2
    await counted(db, NOW + timedelta(hours=1))
    after = (await client.get(f"{P}/recommendations/status", headers=admin_headers)).json()
    assert after["counted_through"] is not None and after["pairs"] == 1
    assert after["products_with_sales_or_views"] == 2


async def test_status_is_admin_only(client, customer_headers):
    assert (await client.get(f"{P}/recommendations/status")).status_code == 401
    assert (
        await client.get(f"{P}/recommendations/status", headers=customer_headers)
    ).status_code == 403


async def test_the_serverless_route_needs_the_secret_and_runs_the_refresh(client, db, monkeypatch):
    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    assert (await client.post("/internal/sync/recommendations")).status_code == 401
    ok = await client.post(
        "/internal/sync/recommendations", headers={"X-Task-Secret": "pull-secret-for-tests"}
    )
    assert ok.status_code == 200 and "count" in ok.json()


async def test_the_refresh_is_on_the_schedule():
    import inspect

    from workers import scheduler

    assert "recommendations_refresh" in inspect.getsource(scheduler.main)


async def test_pairs_table_rejects_an_unordered_pair(db):
    from sqlalchemy.exc import IntegrityError

    a, b = await make_products(db, 2)
    high, low = sorted([a.id, b.id], reverse=True)
    db.add(ProductPair(product_a=high, product_b=low, together=1, weight=1.0, as_of=NOW.date()))
    with pytest.raises(IntegrityError):
        await db.flush()


# --- reordering pins --------------------------------------------------------------------


def order_url(product):
    return f"{overrides_url(product)}/order"


async def pin(client, headers, product, *others):
    for each in others:
        reply = await client.post(
            overrides_url(product),
            json={"related_id": str(each.id), "action": "pin"},
            headers=headers,
        )
        assert reply.status_code == 201, reply.text[:200]


async def test_pins_can_be_reordered_in_place(client, db, admin_headers):
    a, first, second, third = await make_products(db, 4)
    await pin(client, admin_headers, a, first, second, third)
    assert ids(await recs(client, a))[:3] == [str(first.id), str(second.id), str(third.id)]
    body = {"related_ids": [str(third.id), str(first.id), str(second.id)]}
    reply = await client.put(order_url(a), json=body, headers=admin_headers)
    assert reply.status_code == 200
    assert [p["related_id"] for p in reply.json()] == body["related_ids"]
    assert [p["position"] for p in reply.json()] == [0, 1, 2]
    assert ids(await recs(client, a))[:3] == body["related_ids"]
    listed = (await client.get(overrides_url(a), headers=admin_headers)).json()["items"]
    assert [o["related_id"] for o in listed] == body["related_ids"]
    (row,) = await audit_rows(db, "recommendation_pins_reordered")
    assert (row.target_type, row.target_id, row.meta["count"]) == ("product", str(a.id), 3)


async def test_a_new_pin_goes_to_the_end_of_the_reordered_list(client, db, admin_headers):
    a, first, second, late = await make_products(db, 4)
    await pin(client, admin_headers, a, first, second)
    await client.put(
        order_url(a), json={"related_ids": [str(second.id), str(first.id)]}, headers=admin_headers
    )
    await pin(client, admin_headers, a, late)
    assert ids(await recs(client, a))[:3] == [str(second.id), str(first.id), str(late.id)]


async def test_reordering_to_the_same_order_is_not_audited(client, db, admin_headers):
    a, first, second = await make_products(db, 3)
    await pin(client, admin_headers, a, first, second)
    same = {"related_ids": [str(first.id), str(second.id)]}
    assert (await client.put(order_url(a), json=same, headers=admin_headers)).status_code == 200
    assert await audit_rows(db, "recommendation_pins_reordered") == []


async def test_a_wrong_order_changes_nothing(client, db, admin_headers):
    a, first, second, other = await make_products(db, 4)
    await pin(client, admin_headers, a, first, second)
    await client.post(
        overrides_url(a),
        json={"related_id": str(other.id), "action": "exclude"},
        headers=admin_headers,
    )
    f, s_, o = str(first.id), str(second.id), str(other.id)
    for related in ([f], [f, s_, s_], [s_, f, str(uuid.uuid4())], [f, s_, o], [], [f, f]):
        reply = await client.put(order_url(a), json={"related_ids": related}, headers=admin_headers)
        assert reply.status_code == 422, related
        assert reply.json()["error"]["code"] == "pin_order_mismatch"
    assert ids(await recs(client, a))[:2] == [f, s_]
    assert await audit_rows(db, "recommendation_pins_reordered") == []


async def test_reorder_needs_a_product_and_an_admin(client, db, admin_headers, customer_headers):
    a = await make_product(db)
    url = order_url(a)
    nowhere = f"{P}/products/{uuid.uuid4()}/recommendation-overrides/order"
    assert (
        await client.put(nowhere, json={"related_ids": []}, headers=admin_headers)
    ).status_code == 404
    assert (await client.put(url, json={"related_ids": []})).status_code == 401
    assert (
        await client.put(url, json={"related_ids": []}, headers=customer_headers)
    ).status_code == 403
    assert (
        await client.put(url, json={"related_ids": []}, headers=admin_headers)
    ).status_code == 200


# --- forcing a refresh ------------------------------------------------------------------

REFRESH = f"{P}/recommendations/refresh"


async def refresh(client, headers, **body):
    return await client.post(REFRESH, json=body, headers=headers)


async def test_refresh_is_admin_only(client, customer_headers):
    body = {"scope": "all", "confirm": True}
    assert (await client.post(REFRESH, json=body)).status_code == 401
    assert (await client.post(REFRESH, json=body, headers=customer_headers)).status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"scope": "product"},
        {"scope": "product", "product_id": str(uuid.uuid4()), "tag": "x"},
        {"scope": "products", "product_ids": []},
        {"scope": "products", "product_ids": [str(uuid.uuid4())] * 101},
        {"scope": "collection"},
        {"scope": "tag", "tag": ""},
        {"scope": "rule", "rule": {"match": "all", "conditions": []}},
        {"scope": "all"},
        {"scope": "all", "confirm": False},
        {"scope": "all", "confirm": True, "tag": "x"},
        {"scope": "everything"},
    ],
)
async def test_a_refresh_must_name_exactly_what_it_covers(client, admin_headers, body):
    assert (await refresh(client, admin_headers, **body)).status_code == 422


async def test_unknown_targets_are_errors_not_empty_successes(client, db, admin_headers):
    real = await make_product(db)
    ghost = str(uuid.uuid4())
    one = await refresh(client, admin_headers, scope="product", product_id=ghost)
    assert one.status_code == 404 and one.json()["error"]["code"] == "product_not_found"
    many = await refresh(client, admin_headers, scope="products", product_ids=[str(real.id), ghost])
    assert many.status_code == 404
    coll = await refresh(client, admin_headers, scope="collection", collection_id=ghost)
    assert coll.status_code == 404 and coll.json()["error"]["code"] == "collection_not_found"


async def test_only_live_products_count_and_nothing_to_do_is_not_audited(client, db, admin_headers):
    draft = await make_product(db, status=ProductStatus.DRAFT)
    reply = await refresh(client, admin_headers, scope="product", product_id=str(draft.id))
    assert reply.status_code == 200
    assert reply.json() | {"x": 0} == {
        "scope": "product",
        "matched": 0,
        "mode": "none",
        "recomputed": 0,
        "pushed": 0,
        "slow": 0,
        "queued": 0,
        "orders": None,
        "trending": None,
        "x": 0,
    }
    assert await audit_rows(db, "recommendations_refreshed") == []


async def test_refresh_can_count_orders_and_rebuild_trending_now(
    client, db, admin_headers, monkeypatch
):
    me = await make_customer(db)
    a, b = await make_products(db, 2)
    await together(db, me, a, b, 2, paid_at=NOW - timedelta(days=3))
    # the orders are months old by the real clock the endpoint uses, so they have settled
    reply = await refresh(
        client,
        admin_headers,
        scope="products",
        product_ids=[str(a.id)],
        count_orders=True,
        trending=True,
    )
    body = reply.json()
    assert reply.status_code == 200
    assert body["orders"]["orders"] == 2 and body["trending"]["rebuilt"] is True
    (row,) = await audit_rows(db, "recommendations_refreshed")
    assert row.meta["counted_orders"] is True and row.meta["trending"] is True
    again = (
        await refresh(client, admin_headers, scope="all", confirm=True, count_orders=True)
    ).json()
    assert again["orders"] == {"orders": 0}  # counted once, however often it is asked


async def test_trending_can_be_rebuilt_again_inside_the_hour_when_asked(client, db, admin_headers):
    me = await make_customer(db)
    a, b = await make_products(db, 2)
    await paid_order(db, me, [a], paid_at=NOW - timedelta(days=3))
    from datetime import UTC, datetime

    await jobs.run_refresh(db, datetime.now(UTC) + timedelta(days=2))
    await paid_order(db, me, [b], paid_at=NOW - timedelta(days=3))
    held = await jobs.run_refresh(db, datetime.now(UTC) + timedelta(days=2, minutes=5))
    assert held["trending"] == {"rebuilt": False}
    forced = (await refresh(client, admin_headers, scope="all", confirm=True, trending=True)).json()
    assert forced["trending"]["rebuilt"] is True


def test_the_schema_declares_every_success_code_these_routes_return():
    """The status is set while the request runs, so FastAPI would otherwise declare only the
    default one and the generated client and docs would not know about the other."""
    paths = app.openapi()["paths"]
    refresh = paths[REFRESH]["post"]["responses"]
    assert {"200", "202"} <= refresh.keys()
    assert (
        refresh["202"]["content"]["application/json"]["schema"]
        == (refresh["200"]["content"]["application/json"]["schema"])
    )
    pin = paths[f"{P}/products/{{product_id}}/recommendation-overrides"]["post"]["responses"]
    assert {"200", "201"} <= pin.keys()
    assert (
        pin["200"]["content"]["application/json"]["schema"]
        == (pin["201"]["content"]["application/json"]["schema"])
    )
