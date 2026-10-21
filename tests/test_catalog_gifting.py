"""Which products can take a gift message: the provider list, the admin override, the hidden
tag the `gift` collection rule matches, and what the admin and storefront views show."""

import json
from pathlib import Path

import pytest

from domains.catalog import collection_rules, gifting, printify_sync, repository, search_repository
from domains.catalog.models import Product

RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)
P = "/api/v1/catalog"
GIFT_RULE = {"match": "all", "conditions": [{"field": "gift", "op": "is", "value": True}]}


@pytest.fixture(scope="module")
def raw():
    return json.loads(RAW.read_text())


def _meta(provider_id=None, **extra):
    meta = dict(extra)
    if provider_id is not None:
        meta["provider"] = {"print_provider_id": provider_id}
    return meta


# --- the rule ---------------------------------------------------------------------------------


def test_a_listed_provider_can_take_a_gift_message():
    (listed,) = list(gifting.GIFT_PROVIDER_IDS)[:1]
    assert gifting.is_available(_meta(listed))
    assert not gifting.is_available(_meta(listed + 1000))
    assert not gifting.is_available(_meta())  # a product made by hand has no provider


def test_the_override_beats_the_provider_both_ways():
    (listed,) = list(gifting.GIFT_PROVIDER_IDS)[:1]
    assert not gifting.is_available(_meta(listed, gift_override=False))
    assert gifting.is_available(_meta(listed + 1000, gift_override=True))
    assert gifting.is_available(_meta(gift_override=True))
    assert gifting.override(_meta(gift_override="yes")) is None  # only a real boolean counts


def test_apply_tag_adds_removes_and_never_duplicates():
    (listed,) = list(gifting.GIFT_PROVIDER_IDS)[:1]
    on = gifting.apply_tag(_meta(listed, tags=["Summer"]))
    assert on["tags"] == ["Summer", gifting.GIFT_TAG]
    assert gifting.apply_tag(on)["tags"] == on["tags"]
    off = gifting.apply_tag({**on, "gift_override": False})
    assert off["tags"] == ["Summer"]


def test_apply_tag_drops_a_copy_on_the_wrong_product():
    stray = gifting.apply_tag(_meta(tags=["a", f" {gifting.GIFT_TAG} "]))
    assert stray["tags"] == ["a"]


def test_apply_tag_leaves_a_tagless_product_without_a_tags_key():
    assert "tags" not in gifting.apply_tag(_meta())
    assert gifting.apply_tag(_meta(gift_override=True))["tags"] == [gifting.GIFT_TAG]


# --- the sync ---------------------------------------------------------------------------------


async def test_a_listed_provider_product_is_tagged_when_imported(db, raw):
    assert raw["print_provider_id"] in gifting.GIFT_PROVIDER_IDS
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    assert gifting.GIFT_TAG in product.metafields["tags"]
    assert printify_sync.present_public(product)["gift_available"] is True


async def test_an_unlisted_provider_product_is_not_tagged(db, raw):
    other = {**raw, "print_provider_id": max(gifting.GIFT_PROVIDER_IDS) + 1}
    product, _ = await printify_sync.import_printify_product(db, other, None)
    assert gifting.GIFT_TAG not in product.metafields["tags"]
    assert printify_sync.present_public(product)["gift_available"] is False


async def test_a_refresh_with_nothing_new_still_applies_a_changed_provider_list(
    db, raw, monkeypatch
):
    """Adding a provider to the list in code must reach products Printify has not touched."""
    other_id = max(gifting.GIFT_PROVIDER_IDS) + 1
    product, _ = await printify_sync.import_printify_product(
        db, {**raw, "print_provider_id": other_id}, None
    )
    assert gifting.GIFT_TAG not in product.metafields["tags"]
    monkeypatch.setattr(gifting, "GIFT_PROVIDER_IDS", gifting.GIFT_PROVIDER_IDS | {other_id})
    await printify_sync.apply_content_sync(
        db, product, {**raw, "print_provider_id": other_id}, None
    )
    assert gifting.GIFT_TAG in product.metafields["tags"]


async def test_the_sync_never_erases_the_admins_override(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    product.metafields = {**product.metafields, "gift_override": False}
    product.metafields = gifting.apply_tag(product.metafields)
    changed = {**raw, "title": raw["title"] + " v2"}
    await printify_sync.apply_content_sync(db, product, changed, None)
    assert product.metafields["gift_override"] is False
    assert gifting.GIFT_TAG not in product.metafields["tags"]


# --- the admin routes ---------------------------------------------------------------------------


async def _imported(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    await db.flush()
    return product


async def test_the_admin_view_shows_the_provider_and_the_gift_state(client, admin_headers, db, raw):
    product = await _imported(db, raw)
    r = await client.get(f"{P}/products/{product.id}", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["print_provider_id"] == raw["print_provider_id"]
    assert body["gift_available"] is True
    assert body["gift_override"] is None


async def test_the_override_can_force_a_gift_off_and_back(client, admin_headers, db, raw):
    product = await _imported(db, raw)
    url = f"{P}/products/{product.id}"

    off = await client.patch(url, json={"gift_override": False}, headers=admin_headers)
    assert off.status_code == 200
    assert off.json()["gift_available"] is False and off.json()["gift_override"] is False
    assert gifting.GIFT_TAG not in off.json()["metafields"]["tags"]

    unrelated = await client.patch(url, json={"title": "Renamed"}, headers=admin_headers)
    assert unrelated.json()["gift_override"] is False  # an absent key leaves it alone

    back = await client.patch(url, json={"gift_override": None}, headers=admin_headers)
    assert back.json()["gift_available"] is True and back.json()["gift_override"] is None
    assert gifting.GIFT_TAG in back.json()["metafields"]["tags"]


async def test_the_override_can_force_a_gift_on(client, admin_headers, db, raw):
    other = {**raw, "print_provider_id": max(gifting.GIFT_PROVIDER_IDS) + 1}
    product = await _imported(db, other)
    r = await client.patch(
        f"{P}/products/{product.id}", json={"gift_override": True}, headers=admin_headers
    )
    assert r.json()["gift_available"] is True
    assert gifting.GIFT_TAG in r.json()["metafields"]["tags"]


async def test_the_override_is_a_real_boolean_and_not_a_free_metafield(
    client, admin_headers, db, raw
):
    product = await _imported(db, raw)
    url = f"{P}/products/{product.id}"
    assert (
        await client.patch(url, json={"gift_override": "yes"}, headers=admin_headers)
    ).status_code == 422
    assert (
        await client.patch(url, json={"metafields": {"gift_override": True}}, headers=admin_headers)
    ).status_code == 422


async def test_editing_tags_by_hand_cannot_leave_the_hidden_tag_wrong(
    client, admin_headers, db, raw
):
    other = {**raw, "print_provider_id": max(gifting.GIFT_PROVIDER_IDS) + 1}
    product = await _imported(db, other)
    r = await client.patch(
        f"{P}/products/{product.id}",
        json={"metafields": {"tags": ["sale", gifting.GIFT_TAG]}},
        headers=admin_headers,
    )
    assert r.json()["metafields"]["tags"] == ["sale"]


# --- collections and search -----------------------------------------------------------------------


async def test_the_gift_rule_matches_exactly_the_giftable_products(db, raw):
    yes = await _imported(db, raw)
    plain = Product(slug="plain-mug", title="Plain Mug", metafields={})
    db.add(plain)
    await db.flush()
    match = collection_rules.matcher(GIFT_RULE)
    assert match(await repository.get_product(db, yes.id))
    assert not match(await repository.get_product(db, plain.id))


async def test_shoppers_never_see_the_hidden_tag_in_facets(db, raw):
    product = await _imported(db, raw)
    dialect = db.get_bind().dialect.name
    facets = await search_repository._tag_counts(db, dialect, [product.id])
    assert gifting.GIFT_TAG in product.metafields["tags"]
    assert gifting.GIFT_TAG not in {f["value"] for f in facets}
