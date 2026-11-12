"""Categories: the owner's CRUD, the fallback, where products land, what customers can see, the
pictures, and the bulk publish. Matching itself is in test_category_matching.py."""

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from domains.catalog import category_service, image_service, printify_sync
from domains.catalog.models import Category, CategoryImage, CategoryPageImage, Product
from tests.category_support import blueprint, make_category, place
from tests.search_support import product, titles
from tests.support import map_variant
from tests.test_catalog_collections import _product_api
from tests.test_image_renditions import HOST, _jpeg

P = "/api/v1/catalog"
RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)


def _url(name: str) -> str:
    return f"https://{HOST}/{name}"


async def _create(client, admin, name="Mugs", **body):
    r = await client.post(f"{P}/categories", json={"name": name, **body}, headers=admin)
    assert r.status_code == 201, r.text[:300]
    return r.json()


async def _tagged(db, title, blueprint_title, **extra):
    made = await product(db, title)
    made.metafields = blueprint(blueprint_title, **extra)
    await db.flush()
    return made


async def _others(db) -> Category:
    return await category_service.ensure_fallback(db)


# --- the fallback ---------------------------------------------------------------------------


async def test_others_exists_once_is_hidden_and_sorts_last(client, db, admin_headers):
    first = await _others(db)
    assert await _others(db) is first  # made once
    assert first.name == "Others" and first.is_fallback and not first.visible
    await _create(client, admin_headers, "Mugs", words=["mug"])
    listed = (await client.get(f"{P}/categories", headers=admin_headers)).json()["items"]
    assert [c["name"] for c in listed] == ["Mugs", "Others"]
    assert listed[-1]["is_fallback"] and listed[-1]["visible"] is False
    only = [c["id"] for c in listed if c["is_fallback"]]
    assert len(only) == 1


async def test_others_cannot_be_deleted_shown_or_given_words(client, db, admin_headers):
    others = await _others(db)
    gone = await client.delete(f"{P}/categories/{others.id}", headers=admin_headers)
    assert gone.status_code == 409 and gone.json()["error"]["code"] == "category_protected"
    shown = await client.patch(
        f"{P}/categories/{others.id}", json={"visible": True}, headers=admin_headers
    )
    assert shown.status_code == 409 and shown.json()["error"]["code"] == "category_protected"
    worded = await client.patch(
        f"{P}/categories/{others.id}", json={"words": ["mug"]}, headers=admin_headers
    )
    assert worded.status_code == 409
    renamed = await client.patch(
        f"{P}/categories/{others.id}", json={"name": "Everything else"}, headers=admin_headers
    )
    assert renamed.status_code == 200 and renamed.json()["is_fallback"] is True


async def test_a_product_nothing_claims_lands_in_others_and_is_still_for_sale(client, db):
    await make_category(db, "Mugs", ["mug"])
    made = await product(db, "Spiral Notebook")
    await category_service.assign_auto(db, made)
    assert made.category.is_fallback
    assert await titles(client) == ["Spiral Notebook"]  # a category never gates buying


async def test_customers_never_see_others(client, db):
    others = await _others(db)
    made = await product(db, "Spiral Notebook")
    await place(db, made, others)
    listed = (await client.get(f"{P}/categories")).json()
    assert listed["items"] == []
    handle = await client.get(f"{P}/categories/handle/{others.handle}")
    assert handle.status_code == 404
    view = (await client.get(f"{P}/products/handle/{made.handle}/storefront")).json()
    assert view["category"] is None  # not even as a field on its product
    facets = (await client.get(f"{P}/search", params={"facets": "true"})).json()["facets"]
    assert facets["categories"] == []


# --- creating and editing -------------------------------------------------------------------


async def test_create_normalizes_words_derives_the_slug_and_orders_last(client, admin_headers):
    mugs = await _create(client, admin_headers, "Mugs", words=["Mug", " mugs ", "T-Shirt"])
    assert mugs["words"] == ["mug", "mugs", "tshirt"]
    assert mugs["slug"] == "mugs" and mugs["handle"] == f"mugs-{mugs['uid']}"
    assert mugs["visible"] is True and mugs["size_label"] == "Size" and mugs["is_fallback"] is False
    tees = await _create(client, admin_headers, "Wall Art", slug="prints-and-more")
    assert tees["slug"] == "prints-and-more" and tees["position"] == mugs["position"] + 1


async def test_words_must_be_single_words(client, admin_headers):
    for bad in (["crew neck"], [""], ["™"], ["x" * 40]):
        r = await client.post(
            f"{P}/categories", json={"name": "X", "words": bad}, headers=admin_headers
        )
        assert r.status_code == 422, bad
        assert r.json()["error"]["code"] == "invalid_category_words"
    too_many = await client.post(
        f"{P}/categories",
        json={"name": "X", "words": [f"w{i}" for i in range(61)]},
        headers=admin_headers,
    )
    assert too_many.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"name": ""},
        {"name": "x" * 81},
        {"name": "ok", "slug": "Not A Slug"},
        {"name": "ok", "slug": "-lead"},
        {"name": "ok", "size_label": ""},
        {"name": "ok", "size_label": "x" * 33},
        {"name": "ok", "words": "mug"},
    ],
)
async def test_create_validates_its_input(client, admin_headers, body):
    r = await client.post(f"{P}/categories", json=body, headers=admin_headers)
    assert r.status_code == 422


async def test_patch_changes_only_what_is_sent_and_refuses_nothing_or_nulls(client, admin_headers):
    made = await _create(client, admin_headers, "Mugs", words=["mug"])
    r = await client.patch(
        f"{P}/categories/{made['id']}",
        json={"name": "Drinkware", "size_label": "Capacity"},
        headers=admin_headers,
    )
    body = r.json()
    assert body["name"] == "Drinkware" and body["size_label"] == "Capacity"
    assert body["words"] == ["mug"] and body["slug"] == "mugs" and body["uid"] == made["uid"]
    for bad in ({}, {"name": None}, {"visible": None}, {"words": None}):
        refused = await client.patch(
            f"{P}/categories/{made['id']}", json=bad, headers=admin_headers
        )
        assert refused.status_code == 422, bad


async def test_changing_the_words_places_products_again_but_not_hand_placed_ones(
    client, db, admin_headers
):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    cups = await _create(client, admin_headers, "Cups", words=["cup"])
    one = await _tagged(db, "One", "Ceramic Mug 11oz")
    two = await _tagged(db, "Two", "Ceramic Mug 11oz")
    for each in (one, two):
        await category_service.assign_auto(db, each)
    assert one.category_id == uuid.UUID(mugs["id"])
    # The owner pins `two` to Cups by hand.
    await place(db, two, await db.get(Category, uuid.UUID(cups["id"])), source="manual")

    r = await client.patch(
        f"{P}/categories/{mugs['id']}", json={"words": ["tumbler"]}, headers=admin_headers
    )
    assert r.status_code == 200
    await db.refresh(one)
    await db.refresh(two)
    assert one.category.is_fallback  # no longer a mug: nothing else claims it
    assert two.category_id == uuid.UUID(cups["id"]) and two.category_source == "manual"


async def test_a_new_category_claims_products_that_were_in_others(client, db, admin_headers):
    made = await _tagged(db, "Hoodie", "Heavy Hooded Sweatshirt")
    await category_service.assign_auto(db, made)
    assert made.category.is_fallback
    hoodies = await _create(client, admin_headers, "Hoodies", words=["hooded"])
    await db.refresh(made)
    assert made.category_id == uuid.UUID(hoodies["id"])


# --- order ----------------------------------------------------------------------------------


async def test_reorder_decides_which_category_wins_and_keeps_others_last(client, db, admin_headers):
    hoodies = await _create(client, admin_headers, "Hoodies", words=["hooded"])
    sweats = await _create(client, admin_headers, "Sweatshirts", words=["sweatshirt"])
    made = await _tagged(db, "Hooded Sweatshirt", "Unisex Hooded Sweatshirt")
    await category_service.assign_auto(db, made)
    assert made.category_id == uuid.UUID(hoodies["id"])

    r = await client.put(
        f"{P}/categories/order",
        json={"category_ids": [sweats["id"], hoodies["id"]]},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text[:300]
    assert [c["name"] for c in r.json()] == ["Sweatshirts", "Hoodies", "Others"]
    await db.refresh(made)
    assert made.category_id == uuid.UUID(sweats["id"])


async def test_reorder_needs_every_category_exactly_once(client, db, admin_headers):
    a = await _create(client, admin_headers, "A")
    b = await _create(client, admin_headers, "B")
    others = await _others(db)
    for ids in (
        [a["id"]],
        [a["id"], a["id"], b["id"]],
        [a["id"], b["id"], str(uuid.uuid4())],
        [a["id"], b["id"], str(others.id)],
    ):
        r = await client.put(
            f"{P}/categories/order", json={"category_ids": ids}, headers=admin_headers
        )
        assert r.status_code == 422, ids
        assert r.json()["error"]["code"] == "invalid_order"
    ok = await client.put(
        f"{P}/categories/order", json={"category_ids": [b["id"], a["id"]]}, headers=admin_headers
    )
    assert ok.status_code == 200


# --- deleting -------------------------------------------------------------------------------


async def test_deleting_a_category_with_products_needs_confirmation(client, db, admin_headers):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    for i in range(3):
        made = await _tagged(db, f"Mug {i}", "Ceramic Mug 11oz")
        await category_service.assign_auto(db, made)
    r = await client.delete(f"{P}/categories/{mugs['id']}", headers=admin_headers)
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "category_in_use" and err["meta"] == {"product_count": 3}
    assert (
        await client.get(f"{P}/categories/{mugs['id']}", headers=admin_headers)
    ).status_code == 200


async def test_confirmed_delete_matches_products_again_and_drops_the_pictures(
    client, db, admin_headers, source
):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    drinks = await _create(client, admin_headers, "Drinks", words=["ceramic"])
    plain = await _tagged(db, "Plain", "Ceramic Mug 11oz")
    other = await _tagged(db, "Other", "Ceramic Mug 11oz")
    pinned = await _tagged(db, "Pinned", "Ceramic Mug 11oz")
    for each in (plain, other):
        await category_service.assign_auto(db, each)
    await place(db, pinned, await db.get(Category, uuid.UUID(mugs["id"])), source="manual")
    other.metafields = blueprint("Spiral Notebook")
    await db.flush()
    put = await client.put(
        f"{P}/categories/{mugs['id']}/images/card",
        json={"url": _url("c.jpg"), "alt": "Mugs"},
        headers=admin_headers,
    )
    assert put.status_code == 200

    # `plain` and `pinned` are in Mugs (Mugs sits before Drinks in the order); `other` too, as
    # it was placed before its clues changed.
    r = await client.delete(
        f"{P}/categories/{mugs['id']}", params={"confirm": "true"}, headers=admin_headers
    )
    assert r.status_code == 204, r.text[:300]
    assert await db.get(Category, uuid.UUID(mugs["id"])) is None
    assert (await db.execute(select(CategoryImage))).scalars().all() == []
    for each in (plain, other, pinned):
        await db.refresh(each)
    assert plain.category_id == uuid.UUID(drinks["id"])
    assert pinned.category_id == uuid.UUID(
        drinks["id"]
    )  # a chosen place that is gone no longer holds
    assert pinned.category_source == "auto"
    assert other.category.is_fallback  # matches nothing now


async def test_delete_can_move_the_products_to_another_category(client, db, admin_headers):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    gifts = await _create(client, admin_headers, "Gifts")
    made = await _tagged(db, "Mug", "Ceramic Mug 11oz")
    await category_service.assign_auto(db, made)
    r = await client.delete(
        f"{P}/categories/{mugs['id']}",
        params={"confirm": "true", "move_to": gifts["id"]},
        headers=admin_headers,
    )
    assert r.status_code == 204
    await db.refresh(made)
    assert made.category_id == uuid.UUID(gifts["id"])
    missing = await client.delete(
        f"{P}/categories/{gifts['id']}",
        params={"confirm": "true", "move_to": str(uuid.uuid4())},
        headers=admin_headers,
    )
    assert missing.status_code == 404


async def test_an_empty_category_deletes_without_confirmation(client, admin_headers):
    made = await _create(client, admin_headers, "Empty")
    assert (
        await client.delete(f"{P}/categories/{made['id']}", headers=admin_headers)
    ).status_code == 204
    again = await client.delete(f"{P}/categories/{made['id']}", headers=admin_headers)
    assert again.status_code == 404 and again.json()["error"]["code"] == "category_not_found"


# --- what customers see ---------------------------------------------------------------------


async def test_the_public_list_has_visible_categories_with_live_products_in_order(
    client, db, admin_headers
):
    shown = await _create(client, admin_headers, "Shown", words=["mug"])
    await _create(client, admin_headers, "Empty", words=["blanket"])
    hidden = await _create(client, admin_headers, "Hidden", words=["tumbler"])
    await client.patch(
        f"{P}/categories/{hidden['id']}", json={"visible": False}, headers=admin_headers
    )
    for title, blueprint_title in (("A", "Ceramic Mug"), ("B", "Steel Tumbler")):
        made = await _tagged(db, title, blueprint_title)
        await category_service.assign_auto(db, made)
    public = (await client.get(f"{P}/categories")).json()
    assert [c["name"] for c in public["items"]] == ["Shown"]
    item = public["items"][0]
    assert item["available"] is True and item["product_count"] == 1
    # Nothing owner-only leaks into the customer view.
    assert not {"words", "position", "visible", "is_fallback"} & set(item)
    assert item["handle"] == shown["handle"]
    owner = (await client.get(f"{P}/categories", headers=admin_headers)).json()["items"]
    assert [c["name"] for c in owner] == ["Shown", "Empty", "Hidden", "Others"]


async def test_a_hidden_category_is_unavailable_but_its_products_are_not(client, db, admin_headers):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    made = await _tagged(db, "Cocoa Mug", "Ceramic Mug 11oz")
    await category_service.assign_auto(db, made)
    await client.patch(
        f"{P}/categories/{mugs['id']}", json={"visible": False}, headers=admin_headers
    )

    page = await client.get(f"{P}/categories/handle/{mugs['handle']}")
    assert page.status_code == 200
    body = page.json()
    assert body["available"] is False and body["product_count"] == 0 and body["name"] == "Mugs"
    # Categorizing is not gating: the product is still found, opened and filtered by.
    assert await titles(client) == ["Cocoa Mug"]
    assert await titles(client, type=mugs["handle"]) == ["Cocoa Mug"]
    opened = await client.get(f"{P}/products/handle/{made.handle}/storefront")
    assert opened.status_code == 200 and opened.json()["category"] is None
    # But a hidden category is not offered as a filter.
    facets = (await client.get(f"{P}/search", params={"facets": "true"})).json()["facets"]
    assert facets["categories"] == []
    # The owner still sees it as it is.
    seen = (
        await client.get(f"{P}/categories/handle/{mugs['handle']}", headers=admin_headers)
    ).json()
    assert seen["visible"] is False and seen["product_count"] == 1


async def test_a_visible_category_with_no_live_product_is_unavailable(client, db, admin_headers):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    page = (await client.get(f"{P}/categories/handle/{mugs['handle']}")).json()
    assert page["available"] is False and page["product_count"] == 0


async def test_a_live_category_page_and_its_product_view(client, db, admin_headers):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    made = await _tagged(db, "Cocoa Mug", "Ceramic Mug 11oz")
    await category_service.assign_auto(db, made)
    page = (await client.get(f"{P}/categories/handle/{mugs['handle']}")).json()
    assert page["available"] is True and page["product_count"] == 1
    view = (await client.get(f"{P}/products/handle/{made.handle}/storefront")).json()
    assert view["category"]["handle"] == mugs["handle"] and view["category"]["name"] == "Mugs"
    owner = (await client.get(f"{P}/products/{made.id}", headers=admin_headers)).json()
    assert owner["category"]["name"] == "Mugs" and owner["category_source"] == "auto"


async def test_an_old_slug_still_opens_the_category_and_names_the_new_one(
    client, db, admin_headers
):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    made = await _tagged(db, "Cocoa Mug", "Ceramic Mug 11oz")
    await category_service.assign_auto(db, made)
    changed = await client.patch(
        f"{P}/categories/{mugs['id']}", json={"slug": "drinkware"}, headers=admin_headers
    )
    assert changed.json()["handle"] == f"drinkware-{mugs['uid']}"
    for old in (mugs["handle"], f"anything-at-all-{mugs['uid']}", mugs["uid"]):
        r = await client.get(f"{P}/categories/handle/{old}")
        assert r.status_code == 200, old
        assert r.json()["handle"] == f"drinkware-{mugs['uid']}"
    unknown = await client.get(f"{P}/categories/handle/mugs-zzzzzzz9")
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "category_not_found"


async def test_the_type_filter_takes_a_handle_a_slug_or_an_old_underscored_slug(
    client, db, admin_headers
):
    tees = await _create(client, admin_headers, "T-Shirts", words=["tee"])
    made = await _tagged(db, "A Tee", "Kids Tee")
    await category_service.assign_auto(db, made)
    await _tagged(db, "A Mug", "Ceramic Mug")
    for ref in (tees["handle"], "t-shirts", "t_shirts", f"stale-{tees['uid']}"):
        assert await titles(client, type=ref) == ["A Tee"], ref
    nothing = await client.get(f"{P}/search", params={"type": "other"})
    assert nothing.status_code == 200 and nothing.json()["items"] == []


async def test_filter_facets_offer_only_visible_categories_with_their_counts(
    client, db, admin_headers
):
    await _create(client, admin_headers, "Mugs", words=["mug"])
    await _create(client, admin_headers, "Tees", words=["tee"])
    for title, blueprint_title in (("A", "Mug"), ("B", "Mug"), ("C", "Tee"), ("D", "Notebook")):
        made = await _tagged(db, title, blueprint_title)
        await category_service.assign_auto(db, made)
    facets = (await client.get(f"{P}/search", params={"facets": "true"})).json()["facets"]
    assert [(f["name"], f["count"], f["size_label"]) for f in facets["categories"]] == [
        ("Mugs", 2, "Size"),
        ("Tees", 1, "Size"),
    ]
    assert facets["categories"][0]["handle"].startswith("mugs-")


# --- pictures -------------------------------------------------------------------------------


async def _put_image(client, admin, path, slot, name=None, alt="A calm sea"):
    return await client.put(
        f"{P}/{path}/images/{slot}",
        json={"url": _url(name or f"{slot}.jpg"), "alt": alt},
        headers=admin,
    )


async def test_a_category_has_a_banner_and_a_card_with_fallbacks(client, db, admin_headers, source):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    assert mugs["banner"] is None and mugs["card"] is None

    card = await _put_image(client, admin_headers, f"categories/{mugs['id']}", "card", alt="Tile")
    assert card.status_code == 200, card.text[:300]
    body = card.json()
    assert body["card"]["source"] == "own" and body["card"]["alt"] == "Tile"
    assert body["banner"]["source"] == "card"  # a banner falls back to the card
    banner = await _put_image(client, admin_headers, f"categories/{mugs['id']}", "banner")
    assert banner.json()["banner"]["source"] == "own"
    assert banner.json()["card"]["source"] == "own"

    gone = await client.delete(f"{P}/categories/{mugs['id']}/images/banner", headers=admin_headers)
    assert gone.status_code == 204
    assert (await client.get(f"{P}/categories/{mugs['id']}", headers=admin_headers)).json()[
        "banner"
    ]["source"] == "card"
    again = await client.delete(f"{P}/categories/{mugs['id']}/images/banner", headers=admin_headers)
    assert again.status_code == 204  # clearing an empty slot is fine


async def test_the_card_falls_back_to_a_live_products_picture(client, db, admin_headers, source):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    live = await _product_api(client, admin_headers, title="Cocoa Mug")
    added = await client.post(
        f"{P}/products/{live['id']}/images",
        json={"url": _url("p.jpg"), "alt": "A mug"},
        headers=admin_headers,
    )
    assert added.status_code == 201
    row = await db.get(Product, uuid.UUID(live["id"]))
    row.metafields = blueprint("Ceramic Mug 11oz")
    await category_service.assign_auto(db, row)
    await db.flush()
    page = (await client.get(f"{P}/categories/handle/{mugs['handle']}")).json()
    assert page["card"]["source"] == "product" and page["card"]["url"] == _url("p.jpg")
    assert page["banner"]["source"] == "product"


async def test_pictures_are_alt_checked_and_work_the_same_on_a_hidden_category(
    client, admin_headers, source
):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"], visible=False)
    for bad in (
        {"url": _url("a.jpg")},
        {"url": _url("a.jpg"), "alt": "  "},
        {"alt": "ok"},
        {"url": "http://" + HOST + "/a.jpg", "alt": "ok"},
    ):
        r = await client.put(
            f"{P}/categories/{mugs['id']}/images/card", json=bad, headers=admin_headers
        )
        assert r.status_code == 422, bad
    ok = await _put_image(client, admin_headers, f"categories/{mugs['id']}", "card")
    assert ok.status_code == 200 and ok.json()["visible"] is False
    wrong = await client.put(
        f"{P}/categories/{mugs['id']}/images/hero",
        json={"url": _url("a.jpg"), "alt": "x"},
        headers=admin_headers,
    )
    assert wrong.status_code == 422


async def test_hiding_and_showing_never_touches_the_pictures(
    client, db, admin_headers, source, stored
):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    source.put("card.jpg", _jpeg(1200, 600))
    await _put_image(client, admin_headers, f"categories/{mugs['id']}", "card")
    assert (await image_service.process_pending(db))["ready"] == 1
    for visible in (False, True):
        r = await client.patch(
            f"{P}/categories/{mugs['id']}", json={"visible": visible}, headers=admin_headers
        )
        assert r.status_code == 200
        card = r.json()["card"]
        assert card["source"] == "own" and card["width"] == 1200 and card["thumbhash"]
        assert len(card["renditions"]) >= 1


async def test_the_sweep_resizes_category_and_page_pictures(
    client, db, admin_headers, source, stored
):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    source.put("a.jpg", _jpeg(2000, 1000))
    source.put("b.jpg", _jpeg(1600, 800))
    await _put_image(client, admin_headers, f"categories/{mugs['id']}", "banner", "a.jpg")
    await _put_image(client, admin_headers, "categories/page", "banner", "b.jpg")
    assert (await image_service.process_pending(db))["ready"] == 2
    own = (await client.get(f"{P}/categories/{mugs['id']}", headers=admin_headers)).json()["banner"]
    assert own["width"] == 2000 and own["thumbhash"] and len(own["renditions"]) == 4
    page = (await client.get(f"{P}/categories/page")).json()["banner"]
    assert page["width"] == 1600 and page["thumbhash"]


async def test_the_all_categories_page_has_its_own_banner_and_card(client, admin_headers, source):
    empty = (await client.get(f"{P}/categories/page")).json()
    assert empty == {"banner": None, "card": None}
    await _put_image(client, admin_headers, "categories/page", "card", alt="Shop by category")
    page = (await client.get(f"{P}/categories/page")).json()
    assert page["card"]["source"] == "own" and page["banner"]["source"] == "card"
    await _put_image(client, admin_headers, "categories/page", "card", "c2.jpg", alt="New")
    rows = (await client.get(f"{P}/categories/page")).json()
    assert rows["card"]["alt"] == "New"  # replaced, one row per slot
    assert (
        await client.delete(f"{P}/categories/page/images/card", headers=admin_headers)
    ).status_code == 204
    assert (await client.get(f"{P}/categories/page")).json() == {"banner": None, "card": None}


async def test_page_pictures_are_one_row_per_slot(client, db, admin_headers, source):
    await _put_image(client, admin_headers, "categories/page", "banner", "x.jpg")
    await _put_image(client, admin_headers, "categories/page", "banner", "y.jpg")
    rows = (await db.execute(select(CategoryPageImage))).scalars().all()
    assert len(rows) == 1 and rows[0].url == _url("y.jpg")


# --- the owner's tools ----------------------------------------------------------------------


async def test_the_word_picker_lists_words_with_who_holds_them(client, db, admin_headers):
    await _create(client, admin_headers, "Mugs", words=["mug"])
    for title, blueprint_title in (
        ("A", "Ceramic Mug 11oz"),
        ("B", "Ceramic Mug 15oz"),
        ("C", "Spiral Notebook"),
    ):
        await _tagged(db, title, blueprint_title)
    rows = (await client.get(f"{P}/categories/words", headers=admin_headers)).json()
    by_word = {r["word"]: r for r in rows}
    assert by_word["ceramic"]["product_count"] == 2 and by_word["ceramic"]["category_name"] is None
    assert by_word["mug"]["category_name"] == "Mugs"
    assert "11oz" in by_word and "spiral" in by_word
    assert rows[0]["product_count"] >= rows[-1]["product_count"]


async def test_explain_names_the_winner_and_every_match(client, db, admin_headers):
    hoodies = await _create(client, admin_headers, "Hoodies", words=["hooded"])
    await _create(client, admin_headers, "Sweatshirts", words=["sweatshirt"])
    r = await client.get(
        f"{P}/categories/explain", params={"title": "Hooded Sweatshirt"}, headers=admin_headers
    )
    body = r.json()
    assert body["category"]["id"] == hoodies["id"] and body["is_fallback"] is False
    assert [(m["category"]["name"], m["words"]) for m in body["matches"]] == [
        ("Hoodies", ["hooded"]),
        ("Sweatshirts", ["sweatshirt"]),
    ]
    nothing = (
        await client.get(
            f"{P}/categories/explain", params={"title": "Notebook"}, headers=admin_headers
        )
    ).json()
    assert nothing["is_fallback"] is True and nothing["category"]["name"] == "Others"
    tagged = (
        await client.get(
            f"{P}/categories/explain",
            params={"title": "Notebook", "tag": ["Hooded"]},
            headers=admin_headers,
        )
    ).json()
    assert tagged["category"]["id"] == hoodies["id"]


# --- excluded words -------------------------------------------------------------------------


async def test_exclude_words_are_stored_normalized_and_default_to_none(client, admin_headers):
    plain = await _create(client, admin_headers, "Mugs", words=["mug"])
    assert plain["exclude_words"] == []
    wall = await _create(
        client,
        admin_headers,
        "Wall Art",
        words=["canvas"],
        exclude_words=["Tote", " bags ", "tote"],
    )
    assert wall["exclude_words"] == ["tote", "bags"]
    again = (await client.get(f"{P}/categories/{wall['id']}", headers=admin_headers)).json()
    assert again["exclude_words"] == ["tote", "bags"]


async def test_exclude_words_must_be_single_words_and_are_named_in_the_error(client, admin_headers):
    for bad in (["canvas bag"], [""], ["x" * 40]):
        r = await client.post(
            f"{P}/categories", json={"name": "X", "exclude_words": bad}, headers=admin_headers
        )
        assert r.status_code == 422, bad
        assert r.json()["error"]["code"] == "invalid_category_words"
        assert r.json()["error"]["field"] == "exclude_words"
    too_many = await client.post(
        f"{P}/categories",
        json={"name": "X", "exclude_words": [f"w{i}" for i in range(61)]},
        headers=admin_headers,
    )
    assert too_many.status_code == 422


async def test_a_word_cannot_also_be_excluded(client, admin_headers):
    refused = await client.post(
        f"{P}/categories",
        json={"name": "Wall Art", "words": ["canvas", "poster"], "exclude_words": ["Posters"]},
        headers=admin_headers,
    )
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "invalid_category_words"
    assert refused.json()["error"]["field"] == "exclude_words"
    wall = await _create(client, admin_headers, "Wall Art", words=["canvas"])
    # Each list is checked against the other as it will be stored, whichever one is sent.
    same = await client.patch(
        f"{P}/categories/{wall['id']}", json={"exclude_words": ["canvas"]}, headers=admin_headers
    )
    assert same.status_code == 422
    kept = (await client.get(f"{P}/categories/{wall['id']}", headers=admin_headers)).json()
    assert kept["exclude_words"] == []
    await client.patch(
        f"{P}/categories/{wall['id']}", json={"exclude_words": ["tote"]}, headers=admin_headers
    )
    back = await client.patch(
        f"{P}/categories/{wall['id']}", json={"words": ["canvas", "tote"]}, headers=admin_headers
    )
    assert back.status_code == 422


async def test_sending_only_exclude_words_is_a_real_update(client, admin_headers):
    wall = await _create(client, admin_headers, "Wall Art", words=["canvas"])
    r = await client.patch(
        f"{P}/categories/{wall['id']}", json={"exclude_words": ["tote"]}, headers=admin_headers
    )
    assert r.status_code == 200 and r.json()["exclude_words"] == ["tote"]
    assert r.json()["words"] == ["canvas"]
    cleared = await client.patch(
        f"{P}/categories/{wall['id']}", json={"exclude_words": []}, headers=admin_headers
    )
    assert cleared.status_code == 200 and cleared.json()["exclude_words"] == []
    null = await client.patch(
        f"{P}/categories/{wall['id']}", json={"exclude_words": None}, headers=admin_headers
    )
    assert null.status_code == 422


async def test_excluding_a_word_moves_automatic_products_and_leaves_hand_placed_ones(
    client, db, admin_headers
):
    wall = await make_category(db, "Wall Art", ["canvas", "poster"])
    bags = await make_category(db, "Bags", ["tote"])
    auto = await _tagged(db, "Auto", "Canvas Tote Bag")
    pinned = await _tagged(db, "Pinned", "Canvas Tote Bag")
    poster = await _tagged(db, "Poster", "Canvas Poster")
    for made in (auto, poster):
        await category_service.assign_auto(db, made)
    await place(db, pinned, wall, source="manual")
    assert auto.category_id == wall.id

    r = await client.patch(
        f"{P}/categories/{wall.id}", json={"exclude_words": ["tote"]}, headers=admin_headers
    )
    assert r.status_code == 200
    for made in (auto, pinned, poster):
        await db.refresh(made)
    assert auto.category_id == bags.id  # turned away, found the next category
    assert pinned.category_id == wall.id  # the owner's choice stands
    assert poster.category_id == wall.id

    # Taking the exclusion off puts the automatic one back.
    await client.patch(
        f"{P}/categories/{wall.id}", json={"exclude_words": []}, headers=admin_headers
    )
    await db.refresh(auto)
    assert auto.category_id == wall.id


async def test_a_product_nothing_else_claims_falls_to_others_when_excluded(
    client, db, admin_headers
):
    others = await _others(db)
    wall = await make_category(db, "Wall Art", ["canvas"])
    made = await _tagged(db, "Tote", "Canvas Tote Bag")
    await category_service.assign_auto(db, made)
    assert made.category_id == wall.id
    await client.patch(
        f"{P}/categories/{wall.id}", json={"exclude_words": ["tote"]}, headers=admin_headers
    )
    await db.refresh(made)
    assert made.category_id == others.id


async def test_the_fallback_takes_no_excluded_words(client, db, admin_headers):
    others = await _others(db)
    r = await client.patch(
        f"{P}/categories/{others.id}", json={"exclude_words": ["mug"]}, headers=admin_headers
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "category_protected"
    harmless = await client.patch(
        f"{P}/categories/{others.id}", json={"exclude_words": []}, headers=admin_headers
    )
    assert harmless.status_code == 200


async def test_explain_reports_categories_an_excluded_word_turned_away(client, db, admin_headers):
    wall = await _create(
        client, admin_headers, "Wall Art", words=["canvas"], exclude_words=["tote"]
    )
    bags = await _create(client, admin_headers, "Bags", words=["tote"])
    body = (
        await client.get(
            f"{P}/categories/explain", params={"title": "Canvas Tote Bag"}, headers=admin_headers
        )
    ).json()
    assert body["category"]["id"] == bags["id"]
    assert [m["category"]["name"] for m in body["matches"]] == ["Bags"]
    assert [(e["category"]["id"], e["words"], e["excluded_by"]) for e in body["excluded"]] == [
        (wall["id"], ["canvas"], ["tote"])
    ]
    plain = (
        await client.get(
            f"{P}/categories/explain", params={"title": "Canvas Poster"}, headers=admin_headers
        )
    ).json()
    assert plain["category"]["id"] == wall["id"] and plain["excluded"] == []


async def test_deleting_a_category_matches_its_products_with_the_exclusions_in_force(
    client, db, admin_headers
):
    gone = await make_category(db, "Old", ["canvas"])
    wall = await make_category(
        db,
        "Wall Art",
        ["canvas"],
    )
    wall.exclude_words = ["tote"]
    await db.flush()
    others = await _others(db)
    made = await _tagged(db, "Tote", "Canvas Tote Bag")
    await place(db, made, gone)
    r = await client.delete(
        f"{P}/categories/{gone.id}", params={"confirm": "true"}, headers=admin_headers
    )
    assert r.status_code == 204
    await db.refresh(made)
    assert made.category_id == others.id


async def test_reclassify_previews_then_applies(client, db, admin_headers):
    mugs = await make_category(db, "Mugs", [])
    made = await _tagged(db, "Mug", "Ceramic Mug 11oz")
    await category_service.assign_auto(db, made)
    assert made.category.is_fallback
    mugs.words = ["mug"]
    await db.flush()
    dry = (
        await client.post(
            f"{P}/categories/reclassify", params={"dry_run": "true"}, headers=admin_headers
        )
    ).json()
    assert dry == {
        "dry_run": True,
        "moved": 1,
        "unchanged": 0,
        "to_fallback": 0,
        "from_fallback": 1,
    }
    await db.refresh(made)
    assert made.category.is_fallback  # a preview writes nothing
    real = (await client.post(f"{P}/categories/reclassify", headers=admin_headers)).json()
    assert real["moved"] == 1 and real["dry_run"] is False
    await db.refresh(made)
    assert made.category_id == mugs.id


# --- tags -----------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def raw():
    return json.loads(RAW.read_text())


async def test_owner_tags_match_words_and_survive_a_supplier_resync(client, db, admin_headers, raw):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    made, _ = await printify_sync.import_printify_product(
        db, {**raw, "tags": ["supplier tag"]}, None, blueprint_title="Plain Blank"
    )
    assert made.category.is_fallback
    r = await client.patch(
        f"{P}/products/{made.id}",
        json={"owner_tags": ["Mug", " mug ", "gift"]},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text[:300]
    assert r.json()["metafields"]["owner_tags"] == ["Mug", "gift"]  # trimmed, deduplicated
    assert r.json()["category"]["id"] == mugs["id"]

    # The supplier's tags are rewritten on a sync (here the payload changed); the owner's are not.
    resynced = await printify_sync.apply_content_sync(
        db,
        made,
        {**raw, "tags": ["something else"], "title": "Changed Title"},
        None,
        blueprint_title="Plain Blank",
    )
    assert resynced["unchanged"] is False
    assert made.metafields["tags"] == ["something else"]
    assert made.metafields["owner_tags"] == ["Mug", "gift"]
    assert made.category_id == uuid.UUID(mugs["id"])


async def test_tags_never_create_a_category(client, db, admin_headers):
    await _create(client, admin_headers, "Mugs", words=["mug"])
    made = await _tagged(db, "Thing", "Plain Blank", tags=["zebra", "unicorn"])
    await category_service.assign_auto(db, made)
    await client.patch(
        f"{P}/products/{made.id}", json={"owner_tags": ["yak"]}, headers=admin_headers
    )
    names = [
        c["name"]
        for c in (await client.get(f"{P}/categories", headers=admin_headers)).json()["items"]
    ]
    assert names == ["Mugs", "Others"]


async def test_owner_tags_cannot_be_written_through_the_open_metafields(client, db, admin_headers):
    made = await product(db, "Thing")
    r = await client.patch(
        f"{P}/products/{made.id}",
        json={"metafields": {"owner_tags": ["mug"]}},
        headers=admin_headers,
    )
    assert r.status_code == 422
    for bad in ([""], ["x" * 41], [f"t{i}" for i in range(21)]):
        refused = await client.patch(
            f"{P}/products/{made.id}", json={"owner_tags": bad}, headers=admin_headers
        )
        assert refused.status_code == 422, bad


async def test_a_product_made_by_hand_lands_in_others(client, admin_headers):
    made = await _product_api(client, admin_headers, live=False)
    assert made["category"]["name"] == "Others"


# --- the bulk publish -----------------------------------------------------------------------


async def test_publishing_a_categorys_drafts_goes_through_the_publish_checks(
    client, db, admin_headers
):
    mugs = await _create(client, admin_headers, "Mugs", words=["mug"])
    ready = await _product_api(client, admin_headers, title="Ready Mug", live=False)
    await map_variant(client, admin_headers, ready["variants"][0]["id"])
    unmapped = await _product_api(client, admin_headers, title="Unmapped Mug", live=False)
    live = await _product_api(client, admin_headers, title="Live Mug")
    for body in (ready, unmapped, live):
        row = await db.get(Product, uuid.UUID(body["id"]))
        await place(db, row, await db.get(Category, uuid.UUID(mugs["id"])))

    dry = await client.post(
        f"{P}/categories/{mugs['id']}/products/publish",
        json={"dry_run": True},
        headers=admin_headers,
    )
    assert dry.status_code == 200, dry.text[:300]
    assert dry.json()["published"] == 1
    assert [s["title"] for s in dry.json()["skipped"]] == ["Unmapped Mug"]
    assert dry.json()["skipped"][0]["reasons"]
    assert (await db.get(Product, uuid.UUID(ready["id"]))).status.value == "draft"  # a preview

    done = await client.post(
        f"{P}/categories/{mugs['id']}/products/publish", json={}, headers=admin_headers
    )
    assert done.json()["published"] == 1 and len(done.json()["skipped"]) == 1
    await db.refresh(await db.get(Product, uuid.UUID(ready["id"])))
    assert (await db.get(Product, uuid.UUID(ready["id"]))).status.value == "active"
    assert (await db.get(Product, uuid.UUID(unmapped["id"]))).status.value == "draft"
    # The category's own visibility is a separate thing.
    assert (await client.get(f"{P}/categories/{mugs['id']}", headers=admin_headers)).json()[
        "visible"
    ]
    gone = await client.post(
        f"{P}/categories/{uuid.uuid4()}/products/publish", json={}, headers=admin_headers
    )
    assert gone.status_code == 404


# --- who may write --------------------------------------------------------------------------


async def test_only_an_admin_may_manage_categories(client, db, customer_headers, admin_headers):
    made = await _create(client, admin_headers, "Mugs")
    cid = made["id"]
    calls = [
        ("post", f"{P}/categories", {"name": "X"}),
        ("get", f"{P}/categories/{cid}", None),
        ("patch", f"{P}/categories/{cid}", {"name": "X"}),
        ("delete", f"{P}/categories/{cid}", None),
        ("put", f"{P}/categories/order", {"category_ids": []}),
        ("put", f"{P}/categories/{cid}/images/card", {"url": _url("a.jpg"), "alt": "x"}),
        ("delete", f"{P}/categories/{cid}/images/card", None),
        ("put", f"{P}/categories/page/images/card", {"url": _url("a.jpg"), "alt": "x"}),
        ("delete", f"{P}/categories/page/images/card", None),
        ("get", f"{P}/categories/words", None),
        ("get", f"{P}/categories/explain?title=mug", None),
        ("post", f"{P}/categories/reclassify", None),
        ("post", f"{P}/categories/{cid}/products/publish", {}),
    ]
    for method, path, body in calls:
        kwargs = {} if body is None else {"json": body}
        anonymous = await getattr(client, method)(path, **kwargs)
        assert anonymous.status_code == 401, (method, path, anonymous.status_code)
        customer = await getattr(client, method)(path, headers=customer_headers, **kwargs)
        assert customer.status_code in (401, 403), (method, path, customer.status_code)
    assert (await client.get(f"{P}/categories/{cid}", headers=admin_headers)).status_code == 200
