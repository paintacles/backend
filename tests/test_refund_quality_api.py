"""What a high refund rate does at the storefront (the product leaves recommendations, stays
on sale, and an admin pin still shows it) and what admins can see about it."""

from datetime import timedelta

import pytest

from domains.catalog import recommendation_jobs as jobs
from domains.catalog import recommendation_service as service
from tests.recommendation_support import (
    NOW,
    P,
    make_customer,
    make_product,
    paid_order,
    refund,
    together,
)

SOLD = NOW - timedelta(days=3)
DECIDED = NOW - timedelta(days=1)


@pytest.fixture(autouse=True)
def _today_is_the_day_the_orders_were_placed(monkeypatch):
    monkeypatch.setattr(service, "_today", lambda: NOW.date())


async def sell(db, customer, product, count):
    return [await paid_order(db, customer, [product], paid_at=SOLD) for _ in range(count)]


async def shop(db):
    """`seed` is bought with a `bad` product (refunded half the time) and a `good` one; a
    best seller `filler` sets the catalog average."""
    me = await make_customer(db)
    seed, bad, good, filler = [await make_product(db) for _ in range(4)]
    await together(db, me, seed, bad, 3, paid_at=SOLD)
    await together(db, me, seed, good, 3, paid_at=SOLD)
    alone = await sell(db, me, bad, 10)
    await sell(db, me, filler, 60)
    for order in alone[:5]:
        await refund(db, order, 1000, "defect", decided_at=DECIDED)
    return seed, bad, good, filler


async def listed(client, product, headers=None):
    reply = await client.get(f"{P}/products/{product.id}/recommendations", headers=headers)
    assert reply.status_code == 200, reply.text[:300]
    return {i["product"]["id"]: i["reason"]["source"] for i in reply.json()["items"]}


async def test_a_high_refund_rate_takes_a_product_out_of_recommendations(client, db):
    me = await make_customer(db)
    seed, bad, good, filler = [await make_product(db) for _ in range(4)]
    await together(db, me, seed, bad, 3, paid_at=SOLD)
    await together(db, me, seed, good, 3, paid_at=SOLD)
    alone = await sell(db, me, bad, 10)
    await sell(db, me, filler, 60)
    await jobs.run_refresh(db, NOW)
    first = await listed(client, seed)
    assert first[str(bad.id)] == "bought_together" and str(good.id) in first

    for order in alone[:5]:
        await refund(db, order, 1000, "defect", decided_at=DECIDED)
    await jobs.run_refresh(db, NOW)
    after = await listed(client, seed)
    assert str(bad.id) not in after  # not recommended any more...
    assert str(good.id) in after  # ...while the healthy partner still is
    trending = await client.get(f"{P}/recommendations/trending")
    assert str(bad.id) not in [i["product"]["id"] for i in trending.json()["items"]]
    assert str(filler.id) in [i["product"]["id"] for i in trending.json()["items"]]


async def test_a_held_back_product_stays_on_sale(client, db):
    _, bad, _, _ = await shop(db)
    await jobs.run_refresh(db, NOW)
    page = await client.get(f"{P}/products/{bad.id}")
    assert page.status_code == 200 and page.json()["status"] == "active"
    found = await client.get(f"{P}/search", params={"q": bad.title})
    assert str(bad.id) in [i["id"] for i in found.json()["items"]]


async def test_an_admin_pin_beats_the_guard(client, db, admin_headers):
    seed, bad, _, _ = await shop(db)
    await jobs.run_refresh(db, NOW)
    assert str(bad.id) not in await listed(client, seed)
    pin = await client.post(
        f"{P}/products/{seed.id}/recommendation-overrides",
        json={"related_id": str(bad.id), "action": "pin"},
        headers=admin_headers,
    )
    assert pin.status_code == 201
    assert (await listed(client, seed))[str(bad.id)] == "pinned"


# --- admin views ---------------------------------------------------------------------------


async def test_the_quality_list_ranks_products_and_says_why(client, db, admin_headers):
    _, bad, _, _ = await shop(db)
    await jobs.run_refresh(db, NOW)
    reply = await client.get(f"{P}/recommendations/quality", headers=admin_headers)
    assert reply.status_code == 200
    body = reply.json()
    assert body["thresholds"] == {"min_units": 10, "min_rate": 0.15, "multiple_of_average": 3}
    assert 0 < body["average_rate"] < 0.2
    # Only products with refunds are listed; good and filler have none.
    assert [i["product_id"] for i in body["items"]] == [str(bad.id)]
    item = body["items"][0]
    assert item["held_back"] is True and item["handle"] == bad.handle
    assert item["units"] > item["refunded"] > 0
    assert item["raw_rate"] > item["rate"] > body["average_rate"]  # smoothed toward the average


async def test_the_quality_list_filters_and_pages(client, db, admin_headers):
    me = await make_customer(db)
    filler = await make_product(db)
    await sell(db, me, filler, 60)
    flagged = await make_product(db)
    mild = await make_product(db)
    for item, refunded in ((flagged, 6), (mild, 1)):
        orders = await sell(db, me, item, 12)
        for order in orders[:refunded]:
            await refund(db, order, 1000, "defect", decided_at=DECIDED)
    await jobs.run_refresh(db, NOW)
    url = f"{P}/recommendations/quality"
    everything = (await client.get(url, headers=admin_headers)).json()
    assert [i["product_id"] for i in everything["items"]] == [str(flagged.id), str(mild.id)]
    only = (await client.get(url, params={"held_back": True}, headers=admin_headers)).json()
    assert [i["product_id"] for i in only["items"]] == [str(flagged.id)]
    ok = (await client.get(url, params={"held_back": False}, headers=admin_headers)).json()
    assert [i["product_id"] for i in ok["items"]] == [str(mild.id)]
    page = (await client.get(url, params={"page_size": 1, "page": 2}, headers=admin_headers)).json()
    assert page["total"] == 2 and [i["product_id"] for i in page["items"]] == [str(mild.id)]


async def test_the_product_view_breaks_refunds_down_by_reason_and_variant(
    client, db, admin_headers
):
    me = await make_customer(db)
    item = await make_product(db)
    orders = await sell(db, me, item, 4)
    await refund(db, orders[0], 1000, "defect", decided_at=DECIDED)
    await refund(db, orders[1], 500, "preference", decided_at=DECIDED)
    await refund(db, orders[2], 1000, "cancel_pre_production", decided_at=DECIDED)
    await jobs.run_refresh(db, NOW)

    reply = await client.get(f"{P}/products/{item.id}/quality", headers=admin_headers)
    assert reply.status_code == 200
    body = reply.json()
    assert body["handle"] == item.handle and body["held_back"] is False
    assert {b["key"]: (b["refunds"], b["units"]) for b in body["by_reason"]} == {
        "cancel_pre_production": (1, 1.0),
        "defect": (1, 1.0),
        "preference": (1, 0.5),
    }
    (variant,) = body["by_variant"]
    assert variant["variant_id"] == str(item.variants[0].id)
    assert variant["sold"] == 4 and variant["refunded"] == 2.5
    # Only the reasons that say something about the product count toward the rate.
    assert body["refunded"] == pytest.approx(
        1.25 * 0.5 ** (3 / 90), abs=0.01
    )  # 1 + 0.5 * 0.5, faded


async def test_a_product_with_no_sales_has_an_empty_picture(client, db, admin_headers):
    item = await make_product(db)
    body = (await client.get(f"{P}/products/{item.id}/quality", headers=admin_headers)).json()
    assert body["units"] == 0 and body["refunded"] == 0 and body["by_reason"] == []
    assert body["held_back"] is False


async def test_the_view_window_is_bounded_and_unknown_products_404(client, db, admin_headers):
    item = await make_product(db)
    url = f"{P}/products/{item.id}/quality"
    for days in (0, 6, 366):
        assert (
            await client.get(url, params={"days": days}, headers=admin_headers)
        ).status_code == 422
    import uuid

    missing = await client.get(f"{P}/products/{uuid.uuid4()}/quality", headers=admin_headers)
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "product_not_found"


async def test_quality_views_are_admin_only(client, db, customer_headers):
    item = await make_product(db)
    for path in ("/recommendations/quality", f"/products/{item.id}/quality"):
        assert (await client.get(f"{P}{path}")).status_code == 401
        assert (await client.get(f"{P}{path}", headers=customer_headers)).status_code == 403


async def test_status_reports_the_guard(client, db, admin_headers):
    await shop(db)
    before = (await client.get(f"{P}/recommendations/status", headers=admin_headers)).json()
    assert before["held_back_products"] == 0 and before["refunds_counted_through"] is None
    await jobs.run_refresh(db, NOW)
    after = (await client.get(f"{P}/recommendations/status", headers=admin_headers)).json()
    assert after["held_back_products"] == 1
    assert after["refund_rate_average"] > 0 and after["refunds_counted_through"] is not None
