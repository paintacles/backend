"""Wishlist: variant based saves, unavailable items stay visible, and a saved item reaches the
cart only after the customer has seen its exact spec."""

import uuid
from uuid import UUID

from sqlalchemy import select, update

from core.config import wishlist_max_items
from domains.catalog.models import Variant
from domains.wishlist.models import WishlistItem
from tests.rewards_support import C, customer
from tests.test_cart_quote_checkout import _product

W = "/api/v1/wishlist"
O = "/api/v1/orders"


async def saved(client, h, variant_id):
    r = await client.post(f"{W}/items", json={"variant_id": variant_id}, headers=h)
    assert r.status_code in (200, 201), r.text[:200]
    return r


async def set_attrs(db, variant_id, **attrs):
    variant = await db.get(Variant, UUID(variant_id))
    variant.attributes = {**(variant.attributes or {}), **attrs}
    await db.flush()
    db.expire_all()


async def shopper(client):
    headers, cid, _ = await customer(client, marketing=False)
    return headers, cid


# -- saving ---------------------------------------------------------------------------------------


async def test_a_variant_is_saved_once_and_the_second_save_is_not_an_error(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    assert (await saved(client, h, vid)).status_code == 201
    again = await saved(client, h, vid)
    assert again.status_code == 200 and again.json()["added"] is False
    listing = (await client.get(W, headers=h)).json()
    assert listing["total"] == 1


async def test_nothing_unknown_or_unpublished_can_be_saved(client, admin_headers):
    h, _ = await shopper(client)
    r = await client.post(f"{W}/items", json={"variant_id": str(uuid.uuid4())}, headers=h)
    assert r.status_code == 404 and r.json()["error"]["code"] == "variant_not_found"
    draft = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"d-{uuid.uuid4().hex[:6]}",
            "title": "Draft",
            "variants": [{"sku": f"D-{uuid.uuid4().hex[:6]}", "title": "M", "price_minor": 100}],
        },
        headers=admin_headers,
    )
    r = await client.post(
        f"{W}/items", json={"variant_id": draft.json()["variants"][0]["id"]}, headers=h
    )
    assert r.status_code == 404


async def test_the_wishlist_needs_a_customer_sign_in(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    assert (await client.get(W)).status_code == 401
    assert (await client.post(f"{W}/items", json={"variant_id": vid})).status_code == 401


async def test_the_cap_is_enforced(client, admin_headers, monkeypatch):
    monkeypatch.setenv("WISHLIST_MAX_ITEMS", "2")
    assert wishlist_max_items() == 2
    _, vids = await _product(client, admin_headers, variants=3)
    h, _ = await shopper(client)
    await saved(client, h, vids[0])
    await saved(client, h, vids[1])
    r = await client.post(f"{W}/items", json={"variant_id": vids[2]}, headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "wishlist_full"
    # an item already there is still a success at the cap
    assert (await saved(client, h, vids[0])).status_code == 200


async def test_removing_is_safe_to_repeat(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    await saved(client, h, vid)
    for _ in range(2):
        assert (await client.delete(f"{W}/items/{vid}", headers=h)).status_code == 204
    assert (await client.get(W, headers=h)).json()["total"] == 0


async def test_each_customer_sees_only_their_own_items(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    mine, _ = await shopper(client)
    theirs, _ = await shopper(client)
    await saved(client, mine, vid)
    assert (await client.get(W, headers=theirs)).json()["total"] == 0
    r = await client.get(f"{W}/items/{vid}/cart-preview", headers=theirs)
    assert r.status_code == 404 and r.json()["error"]["code"] == "wishlist_item_not_found"
    await client.delete(f"{W}/items/{vid}", headers=theirs)  # not theirs to remove
    assert (await client.get(W, headers=mine)).json()["total"] == 1


async def test_merge_reports_each_id_and_never_fails_the_rest(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    bad = str(uuid.uuid4())
    r = await client.post(f"{W}/merge", json={"variant_ids": [vid, bad, vid]}, headers=h)
    assert r.status_code == 200
    assert [(i["variant_id"], i["status"]) for i in r.json()["items"]] == [
        (vid, "added"),
        (bad, "not_found"),
    ]
    again = await client.post(f"{W}/merge", json={"variant_ids": [vid]}, headers=h)
    assert again.json()["items"][0]["status"] == "exists"
    too_many = await client.post(
        f"{W}/merge", json={"variant_ids": [str(uuid.uuid4()) for _ in range(21)]}, headers=h
    )
    assert too_many.status_code == 422


# -- what a saved item looks like ---------------------------------------------------------------


async def test_an_unavailable_variant_stays_on_the_list_and_says_why(client, admin_headers, db):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    await saved(client, h, vid)
    await set_attrs(db, vid, provider_available=False)
    (group,) = (await client.get(W, headers=h)).json()["items"]
    (view,) = group["variants"]
    assert view["availability"] == "unavailable" and view["unavailable_reason"] == "out_of_stock"
    assert group["title"] == "Tee" and view["price_minor"] == 2500


async def test_a_retired_variant_reads_as_removed_and_can_be_saved_no_more(
    client, admin_headers, db
):
    _, (vid, other) = await _product(client, admin_headers, variants=2)
    h, _ = await shopper(client)
    await saved(client, h, vid)
    await set_attrs(db, vid, provider_enabled=False)
    view = (await client.get(W, headers=h)).json()["items"][0]["variants"][0]
    assert view["availability"] == "removed"
    await set_attrs(db, other, provider_enabled=False)
    r = await client.post(f"{W}/items", json={"variant_id": other}, headers=h)
    assert r.status_code == 404


async def test_the_list_groups_variants_by_product_and_paginates(client, admin_headers):
    _, vids = await _product(client, admin_headers, variants=3)
    h, _ = await shopper(client)
    for vid in vids:
        await saved(client, h, vid)
    body = (await client.get(f"{W}?page_size=2", headers=h)).json()
    assert body["total"] == 3 and body["pages"] == 2
    assert sum(len(g["variants"]) for g in body["items"]) == 2
    rest = (await client.get(f"{W}?page=2&page_size=2", headers=h)).json()
    assert sum(len(g["variants"]) for g in rest["items"]) == 1


# -- moving to the cart ---------------------------------------------------------------------------


async def preview(client, h, vid):
    r = await client.get(f"{W}/items/{vid}/cart-preview", headers=h)
    assert r.status_code == 200, r.text[:200]
    return r.json()


async def move(client, h, vid, token, **extra):
    return await client.post(
        f"{W}/items/{vid}/move-to-cart", json={"spec_token": token, **extra}, headers=h
    )


async def test_the_preview_shows_the_spec_and_the_move_needs_its_token(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    await saved(client, h, vid)
    p = await preview(client, h, vid)
    assert p["availability"] == "available" and p["price_minor"] == 2500 and p["spec_token"]
    assert p["title"] == "V0" and p["product_title"] == "Tee"
    no_token = await client.post(f"{W}/items/{vid}/move-to-cart", json={}, headers=h)
    assert no_token.status_code == 422
    forged = await move(client, h, vid, "x" * 40)
    assert forged.status_code == 422 and forged.json()["error"]["code"] == "spec_token_invalid"
    assert (await client.get(W, headers=h)).json()["total"] == 1  # nothing moved


async def test_a_confirmed_move_fills_the_cart_and_empties_the_wishlist_row(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    await saved(client, h, vid)
    token = (await preview(client, h, vid))["spec_token"]
    r = await move(client, h, vid, token, quantity=2)
    assert r.status_code == 200 and r.json()["variant_id"] == vid and r.json()["quantity"] == 2
    cart = (await client.get(f"{O}/carts/{r.json()['cart_id']}", headers=h)).json()
    assert [(i["variant_id"], i["quantity"]) for i in cart["items"]] == [(vid, 2)]
    assert (await client.get(W, headers=h)).json()["total"] == 0


async def test_the_move_is_single_use(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    await saved(client, h, vid)
    token = (await preview(client, h, vid))["spec_token"]
    assert (await move(client, h, vid, token)).status_code == 200
    again = await move(client, h, vid, token)
    assert again.status_code == 404 and again.json()["error"]["code"] == "wishlist_item_not_found"
    cart_id = (await client.post(f"{O}/carts", headers=h)).json()["id"]
    cart = (await client.get(f"{O}/carts/{cart_id}", headers=h)).json()
    assert cart["items"][0]["quantity"] == 1  # not added twice


async def test_a_token_from_another_variant_or_customer_is_refused(client, admin_headers):
    _, (a, b) = await _product(client, admin_headers, variants=2)
    h, _ = await shopper(client)
    other, _ = await shopper(client)
    await saved(client, h, a)
    await saved(client, h, b)
    await saved(client, other, a)
    token_a = (await preview(client, h, a))["spec_token"]
    r = await move(client, h, b, token_a)
    assert r.status_code == 422 and r.json()["error"]["code"] == "spec_token_invalid"
    r = await move(client, other, a, token_a)
    assert r.status_code == 422


async def test_if_the_price_changed_the_move_returns_the_fresh_spec_and_moves_nothing(
    client, admin_headers, db
):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    await saved(client, h, vid)
    token = (await preview(client, h, vid))["spec_token"]
    await db.execute(update(Variant).where(Variant.id == UUID(vid)).values(price_minor=3100))
    await db.flush()
    db.expire_all()
    r = await move(client, h, vid, token)
    err = r.json()["error"]
    assert r.status_code == 409 and err["code"] == "wishlist_spec_changed"
    assert err["meta"]["preview"]["price_minor"] == 3100 and err["meta"]["preview"]["spec_token"]
    assert (await client.get(W, headers=h)).json()["total"] == 1
    fresh = err["meta"]["preview"]["spec_token"]
    assert (await move(client, h, vid, fresh)).status_code == 200


async def test_an_unavailable_variant_cannot_be_moved_and_gets_no_token(client, admin_headers, db):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    await saved(client, h, vid)
    token = (await preview(client, h, vid))["spec_token"]
    await set_attrs(db, vid, provider_available=False)
    p = await preview(client, h, vid)
    assert p["availability"] == "unavailable" and p["spec_token"] is None
    r = await move(client, h, vid, token)
    assert r.status_code == 409 and r.json()["error"]["code"] == "variant_unavailable"
    assert r.json()["error"]["meta"]["reason"] == "out_of_stock"
    assert (await client.get(W, headers=h)).json()["total"] == 1


async def test_an_expired_token_is_refused(client, admin_headers, monkeypatch):
    from domains.wishlist import spec_token

    _, (vid,) = await _product(client, admin_headers)
    h, cid = await shopper(client)
    await saved(client, h, vid)
    token = (await preview(client, h, vid))["spec_token"]
    assert spec_token.read(token, cid, UUID(vid)) is not None
    assert spec_token.read(token, cid, UUID(vid), now=10**11) is None


async def test_the_wishlist_row_is_gone_after_a_move_even_when_the_item_was_in_the_cart(
    client, admin_headers, db
):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    cart_id = (await client.post(f"{O}/carts", headers=h)).json()["id"]
    await client.post(
        f"{O}/carts/{cart_id}/items", json={"variant_id": vid, "quantity": 1}, headers=h
    )
    await saved(client, h, vid)
    token = (await preview(client, h, vid))["spec_token"]
    assert (await move(client, h, vid, token)).status_code == 200
    cart = (await client.get(f"{O}/carts/{cart_id}", headers=h)).json()
    assert cart["items"][0]["quantity"] == 2
    rows = (await db.execute(select(WishlistItem))).scalars().all()
    assert rows == []


# -- the account's own data -----------------------------------------------------------------------


async def test_the_export_lists_the_wishlist_and_deleting_the_account_clears_it(
    client, admin_headers, db
):
    _, (vid,) = await _product(client, admin_headers)
    h, cid = await shopper(client)
    await saved(client, h, vid)
    r = await client.post(f"{C}/me/export", json={"password": "correct-horse-12"}, headers=h)
    assert r.status_code == 200
    (row,) = r.json()["wishlist"]
    assert row["product"] == "Tee" and row["variant"] == "V0" and row["saved_at"]
    gone = await client.post(
        f"{C}/me/deletion", json={"password": "correct-horse-12", "confirm": True}, headers=h
    )
    assert gone.status_code in (200, 204), gone.text[:200]
    assert (
        await db.execute(select(WishlistItem).where(WishlistItem.customer_id == cid))
    ).first() is None
