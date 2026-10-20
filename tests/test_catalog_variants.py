"""Variant management: add, edit, withdraw, reorder, delete, price audit trail.

Before this, a wrong price or a variant to withdraw could only be fixed in the
database. Money edits on live products are deliberate (reason + confirmation),
cannot silently go below cost, respect what provider sync owns, and are logged.
"""

import uuid
from uuid import UUID

import pytest
from sqlalchemy import select

from domains.catalog.models import Product, Variant, VariantPriceChange
from tests.support import ADMIN_ACTOR, map_variant

P = "/api/v1/catalog"
REASON = "customer-approved price correction"


async def _product(client, admin, n=2, publish=False, price=2500):
    slug = f"vp-{uuid.uuid4().hex[:8]}"
    variants = [
        {"sku": f"{slug}-{i}", "title": f"V{i}", "price_minor": price, "position": i}
        for i in range(n)
    ]
    r = await client.post(
        f"{P}/products", json={"slug": slug, "title": "T", "variants": variants}, headers=admin
    )
    assert r.status_code == 201, r.text[:200]
    product = r.json()
    if publish:
        for v in product["variants"]:
            await map_variant(client, admin, v["id"])
        assert (
            await client.post(f"{P}/products/{product['id']}/publish", headers=admin)
        ).status_code == 200
    return product


def _body(**kw):
    return {"sku": f"NEW-{uuid.uuid4().hex[:6]}", "title": "Added", "price_minor": 1800, **kw}


async def _get(client, admin, pid):
    return (await client.get(f"{P}/products/{pid}", headers=admin)).json()


# --- add -----------------------------------------------------------------------------------


async def test_add_appends_at_the_end_or_at_an_explicit_slot(client, admin_headers):
    p = await _product(client, admin_headers, n=2)
    r = await client.post(f"{P}/products/{p['id']}/variants", json=_body(), headers=admin_headers)
    assert r.status_code == 201 and r.json()["position"] == 2
    r = await client.post(
        f"{P}/products/{p['id']}/variants", json=_body(position=9), headers=admin_headers
    )
    assert r.status_code == 201 and r.json()["position"] == 9
    assert [v["position"] for v in (await _get(client, admin_headers, p["id"]))["variants"]] == [
        0, 1, 2, 9,
    ]  # fmt: skip


async def test_add_conflicts_and_bad_input(client, admin_headers):
    p = await _product(client, admin_headers, n=2)
    url = f"{P}/products/{p['id']}/variants"
    taken = await client.post(url, json=_body(sku=p["variants"][0]["sku"]), headers=admin_headers)
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "variant_conflict"
    slot = await client.post(url, json=_body(position=1), headers=admin_headers)
    assert slot.status_code == 409 and slot.json()["error"]["code"] == "variant_conflict"
    for bad in (
        _body(price_minor=0),
        _body(price_minor=2_147_483_648),
        _body(price_minor=100, compare_at_minor=50),
        _body(attributes={"cost_minor": 1}),
        _body(sku=""),
    ):
        assert (await client.post(url, json=bad, headers=admin_headers)).status_code == 422
    missing = await client.post(
        f"{P}/products/{uuid.uuid4()}/variants", json=_body(), headers=admin_headers
    )
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "product_not_found"


async def test_add_needs_admin(client, admin_headers, customer_headers):
    p = await _product(client, admin_headers)
    url = f"{P}/products/{p['id']}/variants"
    assert (await client.post(url, json=_body())).status_code == 401
    assert (await client.post(url, json=_body(), headers=customer_headers)).status_code == 403


async def test_add_to_an_archived_product_is_refused(client, admin_headers):
    p = await _product(client, admin_headers, publish=True)
    await client.post(f"{P}/products/{p['id']}/archive", headers=admin_headers)
    r = await client.post(f"{P}/products/{p['id']}/variants", json=_body(), headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "product_archived"


async def test_a_variant_added_to_a_live_product_starts_unlisted_until_it_is_ready(
    client, admin_headers
):
    p = await _product(client, admin_headers, n=1, publish=True)
    handle = p["handle"]
    r = await client.post(f"{P}/products/{p['id']}/variants", json=_body(), headers=admin_headers)
    new = r.json()
    assert r.status_code == 201 and new["attributes"]["listed"] is False

    shown = (await client.get(f"{P}/products/handle/{handle}/storefront")).json()["variants"]
    assert len(shown) == 1  # customers cannot see or buy it yet

    # Listing it without a mapping is refused with the reasons ...
    list_it = {"attributes": {"listed": True}}
    refused = await client.patch(f"{P}/variants/{new['id']}", json=list_it, headers=admin_headers)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "product_not_sellable"
    assert "no provider mapping" in refused.json()["error"]["meta"]["reasons"][0]

    # ... and works once it can be fulfilled.
    await map_variant(client, admin_headers, new["id"])
    ok = await client.patch(f"{P}/variants/{new['id']}", json=list_it, headers=admin_headers)
    assert ok.status_code == 200 and ok.json()["attributes"]["listed"] is True
    assert (
        len((await client.get(f"{P}/products/handle/{handle}/storefront")).json()["variants"]) == 2
    )


# --- edit ---------------------------------------------------------------------------------------


async def test_edit_title_and_attributes_merge(client, admin_headers):
    p = await _product(client, admin_headers, n=1)
    vid = p["variants"][0]["id"]
    await client.patch(
        f"{P}/variants/{vid}", json={"attributes": {"note": "a", "x": 1}}, headers=admin_headers
    )
    r = await client.patch(
        f"{P}/variants/{vid}",
        json={"title": "Renamed", "attributes": {"x": None, "y": 2}},
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert r.json()["title"] == "Renamed"
    assert r.json()["attributes"] == {"note": "a", "y": 2}


async def test_empty_patch_changes_nothing_and_nulls_are_rejected(client, admin_headers):
    p = await _product(client, admin_headers, n=1)
    vid = p["variants"][0]["id"]
    same = await client.patch(f"{P}/variants/{vid}", json={}, headers=admin_headers)
    assert same.status_code == 200 and same.json()["title"] == "V0"
    for field in ("title", "price_minor", "attributes", "position"):
        r = await client.patch(f"{P}/variants/{vid}", json={field: None}, headers=admin_headers)
        assert r.status_code == 422, field


async def test_sync_owned_attributes_and_sku_cannot_be_edited(client, admin_headers):
    p = await _product(client, admin_headers, n=1)
    vid = p["variants"][0]["id"]
    forged = {"attributes": {"provider_enabled": True}}
    assert (
        await client.patch(f"{P}/variants/{vid}", json=forged, headers=admin_headers)
    ).status_code == 422
    sku = await client.patch(f"{P}/variants/{vid}", json={"sku": "other"}, headers=admin_headers)
    assert sku.status_code == 200 and sku.json()["sku"] == p["variants"][0]["sku"]  # ignored


async def test_provider_linked_variant_title_is_owned_by_sync(client, admin_headers, db):
    p = await _product(client, admin_headers, n=1)
    vid = UUID(p["variants"][0]["id"])
    variant = await db.get(Variant, vid)
    variant.attributes = {"provider": "printify", "provider_variant_id": "123"}
    await db.flush()
    r = await client.patch(f"{P}/variants/{vid}", json={"title": "Mine"}, headers=admin_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "provider_owned_field"
    assert r.json()["error"]["field"] == "title"


async def test_price_on_a_draft_needs_no_ceremony_but_is_recorded(client, admin_headers, db):
    p = await _product(client, admin_headers, n=1)
    vid = UUID(p["variants"][0]["id"])
    r = await client.patch(f"{P}/variants/{vid}", json={"price_minor": 3100}, headers=admin_headers)
    assert r.status_code == 200 and r.json()["price_minor"] == 3100
    row = (
        await db.execute(select(VariantPriceChange).where(VariantPriceChange.variant_id == vid))
    ).scalar_one()
    assert (row.old_price_minor, row.new_price_minor) == (2500, 3100)
    assert row.actor == ADMIN_ACTOR and row.reason is None


async def test_price_on_a_live_product_needs_a_reason_and_confirmation(client, admin_headers):
    p = await _product(client, admin_headers, n=1, publish=True)
    vid = p["variants"][0]["id"]
    url = f"{P}/variants/{vid}"
    for body in (
        {"price_minor": 2900},
        {"price_minor": 2900, "reason": REASON},
        {"price_minor": 2900, "confirmed": True},
        {"price_minor": 2900, "confirmed": True, "reason": "short"},
    ):
        r = await client.patch(url, json=body, headers=admin_headers)
        assert r.status_code == 422, body
    assert (await _get(client, admin_headers, p["id"]))["variants"][0]["price_minor"] == 2500

    ok = await client.patch(
        url, json={"price_minor": 2900, "confirmed": True, "reason": REASON}, headers=admin_headers
    )
    assert ok.status_code == 200 and ok.json()["price_minor"] == 2900
    r = await client.patch(
        url, json={"price_minor": 2900, "confirmed": False}, headers=admin_headers
    )
    assert r.status_code == 200  # unchanged price: no ceremony, no audit row


async def test_unconfirmed_attempt_is_distinguishable_from_a_validation_error(
    client, admin_headers
):
    p = await _product(client, admin_headers, n=1, publish=True)
    r = await client.patch(
        f"{P}/variants/{p['variants'][0]['id']}", json={"price_minor": 2900}, headers=admin_headers
    )
    assert r.json()["error"]["code"] == "unconfirmed"


async def test_price_history_records_who_why_and_what(client, admin_headers):
    p = await _product(client, admin_headers, n=1, publish=True)
    vid = p["variants"][0]["id"]
    for price in (2700, 2900):
        await client.patch(
            f"{P}/variants/{vid}",
            json={"price_minor": price, "confirmed": True, "reason": REASON},
            headers=admin_headers,
        )
    r = await client.get(f"{P}/variants/{vid}/price-history", headers=admin_headers)
    body = r.json()
    assert r.status_code == 200 and body["total"] == 2
    newest = body["items"][0]
    assert (newest["old_price_minor"], newest["new_price_minor"]) == (2700, 2900)
    assert newest["actor"] == ADMIN_ACTOR and newest["reason"] == REASON
    assert newest["sku"] == p["variants"][0]["sku"]


async def test_price_history_is_admin_only_and_404s_unknown_variants(
    client, admin_headers, customer_headers
):
    p = await _product(client, admin_headers, n=1)
    url = f"{P}/variants/{p['variants'][0]['id']}/price-history"
    assert (await client.get(url)).status_code == 401
    assert (await client.get(url, headers=customer_headers)).status_code == 403
    missing = await client.get(f"{P}/variants/{uuid.uuid4()}/price-history", headers=admin_headers)
    assert missing.status_code == 404
    bad_page = await client.get(url + "?page=0", headers=admin_headers)
    assert bad_page.status_code == 422


async def test_pricing_at_or_below_known_cost_needs_an_explicit_override(client, admin_headers, db):
    p = await _product(client, admin_headers, n=1)
    vid = UUID(p["variants"][0]["id"])
    variant = await db.get(Variant, vid)
    variant.attributes = {"cost_minor": 2000}
    await db.flush()
    url = f"{P}/variants/{vid}"
    for price in (1500, 2000):
        r = await client.patch(url, json={"price_minor": price}, headers=admin_headers)
        assert r.status_code == 422 and r.json()["error"]["code"] == "below_cost", price
    assert "allow_below_cost" in r.json()["error"]["message"]
    ok = await client.patch(
        url, json={"price_minor": 1500, "allow_below_cost": True}, headers=admin_headers
    )
    assert ok.status_code == 200 and ok.json()["price_minor"] == 1500
    assert (
        await client.patch(url, json={"price_minor": 2001}, headers=admin_headers)
    ).status_code == 200


async def test_compare_at_rules(client, admin_headers):
    p = await _product(client, admin_headers, n=1)
    url = f"{P}/variants/{p['variants'][0]['id']}"
    low = await client.patch(url, json={"compare_at_minor": 100}, headers=admin_headers)
    assert low.status_code == 422 and low.json()["error"]["code"] == "invalid_variant"
    ok = await client.patch(url, json={"compare_at_minor": 4000}, headers=admin_headers)
    assert ok.json()["compare_at_minor"] == 4000
    both = await client.patch(
        url, json={"price_minor": 4500, "compare_at_minor": 4000}, headers=admin_headers
    )
    assert both.status_code == 422  # the pair is judged together
    cleared = await client.patch(url, json={"compare_at_minor": None}, headers=admin_headers)
    assert cleared.status_code == 200 and cleared.json()["compare_at_minor"] is None
    raising = await client.patch(url, json={"price_minor": 5000}, headers=admin_headers)
    assert raising.status_code == 200


async def test_sync_managed_price_cannot_be_edited_by_hand(client, admin_headers, db):
    p = await _product(client, admin_headers, n=1)
    vid = UUID(p["variants"][0]["id"])
    variant = await db.get(Variant, vid)
    variant.attributes = {"provider": "printify", "provider_variant_id": "9"}
    product = await db.get(Product, UUID(p["id"]))
    product.metafields = {"sync": {"manage_price": True}}
    await db.flush()
    r = await client.patch(f"{P}/variants/{vid}", json={"price_minor": 3000}, headers=admin_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "provider_owned_field"
    assert r.json()["error"]["field"] == "price_minor"


async def test_withdrawing_a_variant_hides_it_and_blocks_new_purchases(
    client, admin_headers, customer_headers
):
    p = await _product(client, admin_headers, n=2, publish=True)
    keep, drop = p["variants"]
    r = await client.patch(
        f"{P}/variants/{drop['id']}", json={"attributes": {"listed": False}}, headers=admin_headers
    )
    assert r.status_code == 200
    shown = (await client.get(f"{P}/products/handle/{p['handle']}/storefront")).json()["variants"]
    assert [v["id"] for v in shown] == [keep["id"]]
    cart = (await client.post("/api/v1/orders/carts", headers=customer_headers)).json()["id"]
    refused = await client.post(
        f"/api/v1/orders/carts/{cart}/items",
        json={"variant_id": drop["id"], "quantity": 1},
        headers=customer_headers,
    )
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "variant_unavailable"


async def test_position_changes_and_conflicts(client, admin_headers):
    p = await _product(client, admin_headers, n=2)
    a, b = p["variants"]
    taken = await client.patch(
        f"{P}/variants/{a['id']}", json={"position": b["position"]}, headers=admin_headers
    )
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "variant_conflict"
    moved = await client.patch(
        f"{P}/variants/{a['id']}", json={"position": 7}, headers=admin_headers
    )
    assert moved.status_code == 200 and moved.json()["position"] == 7


async def test_edit_needs_admin_and_a_real_variant_on_an_editable_product(
    client, admin_headers, customer_headers
):
    p = await _product(client, admin_headers, n=1, publish=True)
    vid = p["variants"][0]["id"]
    assert (await client.patch(f"{P}/variants/{vid}", json={"title": "x"})).status_code == 401
    assert (
        await client.patch(f"{P}/variants/{vid}", json={"title": "x"}, headers=customer_headers)
    ).status_code == 403
    ghost = await client.patch(
        f"{P}/variants/{uuid.uuid4()}", json={"title": "x"}, headers=admin_headers
    )
    assert ghost.status_code == 404 and ghost.json()["error"]["code"] == "variant_not_found"
    await client.post(f"{P}/products/{p['id']}/archive", headers=admin_headers)
    frozen = await client.patch(f"{P}/variants/{vid}", json={"title": "x"}, headers=admin_headers)
    assert frozen.status_code == 409 and frozen.json()["error"]["code"] == "product_archived"


# --- delete and reorder ------------------------------------------------------------------------


async def test_delete_only_on_drafts(client, admin_headers):
    draft = await _product(client, admin_headers, n=2)
    gone = draft["variants"][0]["id"]
    assert (await client.delete(f"{P}/variants/{gone}", headers=admin_headers)).status_code == 204
    assert len((await _get(client, admin_headers, draft["id"]))["variants"]) == 1
    assert (await client.delete(f"{P}/variants/{gone}", headers=admin_headers)).status_code == 404

    live = await _product(client, admin_headers, n=1, publish=True)
    r = await client.delete(f"{P}/variants/{live['variants'][0]['id']}", headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "variant_not_deletable"
    assert "listed" in r.json()["error"]["message"]  # says how to withdraw a live variant


async def test_delete_needs_admin(client, admin_headers, customer_headers):
    p = await _product(client, admin_headers, n=1)
    url = f"{P}/variants/{p['variants'][0]['id']}"
    assert (await client.delete(url)).status_code == 401
    assert (await client.delete(url, headers=customer_headers)).status_code == 403


async def test_reorder_swaps_without_tripping_the_unique_position(client, admin_headers):
    p = await _product(client, admin_headers, n=3)
    ids = [v["id"] for v in p["variants"]]
    order = [ids[2], ids[0], ids[1]]
    r = await client.put(
        f"{P}/products/{p['id']}/variants/order", json={"variant_ids": order}, headers=admin_headers
    )
    assert r.status_code == 200
    assert [v["id"] for v in r.json()] == order
    assert [v["position"] for v in r.json()] == [0, 1, 2]
    assert [v["id"] for v in (await _get(client, admin_headers, p["id"]))["variants"]] == order


@pytest.mark.parametrize("mutate", ["missing", "extra", "duplicate", "foreign", "empty"])
async def test_reorder_must_name_every_variant_exactly_once(client, admin_headers, mutate):
    p = await _product(client, admin_headers, n=3)
    ids = [v["id"] for v in p["variants"]]
    other = await _product(client, admin_headers, n=1)
    bad = {
        "missing": ids[:2],
        "extra": [*ids, str(uuid.uuid4())],
        "duplicate": [ids[0], ids[0], ids[1]],
        "foreign": [ids[0], ids[1], other["variants"][0]["id"]],
        "empty": [],
    }[mutate]
    r = await client.put(
        f"{P}/products/{p['id']}/variants/order", json={"variant_ids": bad}, headers=admin_headers
    )
    assert r.status_code == 422
    assert [v["id"] for v in (await _get(client, admin_headers, p["id"]))["variants"]] == ids


async def test_reorder_auth_and_archived(client, admin_headers, customer_headers):
    p = await _product(client, admin_headers, n=2, publish=True)
    ids = [v["id"] for v in p["variants"]]
    url = f"{P}/products/{p['id']}/variants/order"
    assert (await client.put(url, json={"variant_ids": ids})).status_code == 401
    assert (
        await client.put(url, json={"variant_ids": ids}, headers=customer_headers)
    ).status_code == 403
    missing = await client.put(
        f"{P}/products/{uuid.uuid4()}/variants/order",
        json={"variant_ids": ids},
        headers=admin_headers,
    )
    assert missing.status_code == 404
    await client.post(f"{P}/products/{p['id']}/archive", headers=admin_headers)
    frozen = await client.put(url, json={"variant_ids": ids}, headers=admin_headers)
    assert frozen.status_code == 409 and frozen.json()["error"]["code"] == "product_archived"
