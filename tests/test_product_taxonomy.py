"""Product types, canonical option names and colour families: how they are derived, synced and
used by search, suggestions and the owner's override."""

import json
import uuid
from datetime import timedelta
from pathlib import Path

import pytest

from domains.catalog import printify_sync, search_repository
from domains.catalog.models import SearchTerm
from domains.catalog.product_types import ProductType, canonical_option_name, classify_blueprint
from shared.colour_family import colour_family
from tests.search_support import P, product, titles, variant

RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)


@pytest.fixture(scope="module")
def raw():
    return json.loads(RAW.read_text())


# --- derivation ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Unisex Heavy Blend™ Hooded Sweatshirt", ProductType.HOODIES),
        ("Unisex Heavy Blend™ Crewneck Sweatshirt", ProductType.SWEATSHIRTS),
        ("Unisex Garment-Dyed T-shirt", ProductType.T_SHIRTS),
        ("Kids Heavy Cotton™ Tee", ProductType.T_SHIRTS),
        ("Ceramic Mug 11oz", ProductType.MUGS),
        ("Stainless Steel Tumbler", ProductType.MUGS),
        ("Velveteen Plush Blanket", ProductType.BLANKETS),
        ("Matte Vertical Posters", ProductType.WALL_ART),
        ("Canvas Gallery Wraps", ProductType.WALL_ART),
        ("Ceramic Ornaments", ProductType.ORNAMENTS),
        ("Spiral Notebook", ProductType.OTHER),
    ],
)
def test_blueprint_titles_classify(title, expected):
    assert classify_blueprint(title) is expected


def test_no_blueprint_title_has_no_type():
    assert classify_blueprint(None) is None
    assert classify_blueprint("  ") is None


@pytest.mark.parametrize(
    ("name", "kind", "expected"),
    [
        ("Comfort Colors® Colors", "color", "Color"),
        ("Clothing sizes", "size", "Size"),
        ("Colours", None, "Color"),
        ("Sizes", None, "Size"),
        ("Shade", "color", "Color"),
        ("Material", None, "Material"),
        ("  Finish ", "", "Finish"),
    ],
)
def test_option_names_are_canonical(name, kind, expected):
    assert canonical_option_name(name, kind) == expected


@pytest.mark.parametrize(
    ("hex_code", "family"),
    [
        ("#000000", "black"),
        ("#ffffff", "white"),
        ("#fff", "white"),
        ("#a0a0a0", "grey"),
        ("#36454f", "grey"),  # charcoal
        ("#1f2a44", "navy"),
        ("#1d4f91", "blue"),
        ("#b22234", "red"),
        ("#f7c6d0", "pink"),
        ("#4b2a6b", "purple"),
        ("#22432c", "green"),
        ("#4e3629", "brown"),
        ("#c8a27a", "brown"),  # tan
        ("#f3e5c0", "natural"),
        ("#dcd2be", "natural"),  # sand
        ("#FF9A5F", "orange"),
        ("#f2d13a", "yellow"),
    ],
)
def test_colour_families(hex_code, family):
    assert colour_family(hex_code) == family


@pytest.mark.parametrize("bad", [None, "", "red", "#12", "#gggggg"])
def test_unusable_hex_has_no_family(bad):
    assert colour_family(bad) is None


# --- sync ---------------------------------------------------------------------------------


async def test_import_reads_type_and_colour_families(db, raw):
    product, _ = await printify_sync.import_printify_product(
        db, raw, None, blueprint_title="Unisex Garment-Dyed T-shirt"
    )
    assert product.product_type == "t_shirts"
    assert product.metafields["provider"]["blueprint_title"] == "Unisex Garment-Dyed T-shirt"
    assert {o["name"] for o in product.metafields["options"]} == {"Color", "Size"}
    families = {(v.attributes or {}).get("colour_family") for v in product.variants}
    assert None not in families and "white" in families


async def test_a_refresh_backfills_what_an_older_sync_did_not_store(db, raw):
    """The archive's sync-unchanged-hash-skips-backfill: an older stored hash must not make the
    refresh skip writing the type and the canonical names."""
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    assert product.product_type is None
    meta = dict(product.metafields)
    meta["sync"] = {**meta["sync"], "last_content_hash": "from-an-older-sync"}
    product.metafields = meta
    for v in product.variants:
        v.attributes = {**v.attributes, "colour_family": None}
    await db.flush()

    first = await printify_sync.apply_content_sync(
        db, product, raw, None, blueprint_title="Unisex Garment-Dyed T-shirt"
    )
    assert first["unchanged"] is False
    assert product.product_type == "t_shirts"
    assert all((v.attributes or {}).get("colour_family") for v in product.variants)

    second = await printify_sync.apply_content_sync(
        db, product, raw, None, blueprint_title="Unisex Garment-Dyed T-shirt"
    )
    assert second["unchanged"] is True


async def test_a_failed_blueprint_lookup_keeps_the_type(db, raw):
    product, _ = await printify_sync.import_printify_product(
        db, raw, None, blueprint_title="Unisex Garment-Dyed T-shirt"
    )
    report = await printify_sync.apply_content_sync(db, product, raw, None, blueprint_title=None)
    assert report["unchanged"] is True
    assert product.product_type == "t_shirts"


async def test_a_manual_type_survives_a_resync(db, raw):
    product, _ = await printify_sync.import_printify_product(
        db, raw, None, blueprint_title="Unisex Garment-Dyed T-shirt"
    )
    product.product_type, product.product_type_source = "sweatshirts", "manual"
    meta = dict(product.metafields)
    meta["sync"] = {**meta["sync"], "last_content_hash": "stale"}
    product.metafields = meta
    await db.flush()
    report = await printify_sync.apply_content_sync(
        db, product, raw, None, blueprint_title="Unisex Garment-Dyed T-shirt"
    )
    assert report["unchanged"] is False
    assert product.product_type == "sweatshirts"


# --- the owner's override -----------------------------------------------------------------


async def test_patch_sets_and_clears_the_type(client, db, admin_headers):
    made = await product(db, "Premium Print Mug")
    made.metafields = {"provider": {"blueprint_title": "Ceramic Mug 11oz"}}
    made.product_type = "wall_art"
    await db.flush()

    r = await client.patch(
        f"{P}/products/{made.id}", json={"product_type": "mugs"}, headers=admin_headers
    )
    assert r.status_code == 200, r.text[:300]
    assert r.json()["product_type"] == "mugs" and r.json()["product_type_source"] == "manual"

    r = await client.patch(
        f"{P}/products/{made.id}", json={"product_type": None}, headers=admin_headers
    )
    assert r.json()["product_type"] == "mugs" and r.json()["product_type_source"] == "auto"

    refused = await client.patch(
        f"{P}/products/{made.id}", json={"product_type": "socks"}, headers=admin_headers
    )
    assert refused.status_code == 422


async def test_an_unrelated_patch_leaves_the_type_alone(client, db, admin_headers):
    made = await product(db, "Mug")
    made.product_type, made.product_type_source = "mugs", "manual"
    await db.flush()
    r = await client.patch(
        f"{P}/products/{made.id}", json={"title": "Big Mug"}, headers=admin_headers
    )
    assert r.json()["product_type"] == "mugs" and r.json()["product_type_source"] == "manual"


# --- search -------------------------------------------------------------------------------


def _coloured(family, *, sellable=True, size="M"):
    flags = {} if sellable else {"provider_available": False}
    return variant(options={"Color": family.title(), "Size": size}, colour_family=family, **flags)


async def _typed(db, title, product_type, *variants):
    made = await product(db, title, variants=list(variants) or None)
    made.product_type = product_type
    await db.flush()
    return made


async def test_search_by_type(client, db):
    await _typed(db, "Snow Hoodie", "hoodies")
    await _typed(db, "Snow Mug", "mugs")
    assert await titles(client, type="hoodies") == ["Snow Hoodie"]
    refused = await client.get(f"{P}/search", params={"type": "socks"})
    assert refused.status_code == 422


async def test_colour_families_match_any_and_only_buyable_variants(client, db):
    await _typed(db, "Red Hoodie", "hoodies", _coloured("red"))
    await _typed(db, "Navy Hoodie", "hoodies", _coloured("navy"))
    await _typed(db, "Green Hoodie", "hoodies", _coloured("green"))
    await _typed(
        db, "Sold Out Red", "hoodies", _coloured("red", sellable=False), _coloured("green")
    )
    found = await titles(client, type="hoodies", colour=["red", "navy"])
    assert sorted(found) == ["Navy Hoodie", "Red Hoodie"]


async def test_colour_filters_are_checked(client, db):
    unknown = await client.get(f"{P}/search", params={"colour": "teal-ish"})
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "invalid_search_filter"
    many = await client.get(
        f"{P}/search", params={"colour": ["red", "navy", "green", "blue", "pink"]}
    )
    assert many.status_code == 422


async def test_old_option_names_still_filter(client, db):
    await _typed(db, "Red Tee", "t_shirts", _coloured("red"))
    await _typed(db, "Navy Tee", "t_shirts", _coloured("navy"))
    assert await titles(client, option="Colors:Red") == ["Red Tee"]


async def test_type_and_colour_facets_ignore_their_own_filter(client, db):
    await _typed(db, "Red Hoodie", "hoodies", _coloured("red"))
    await _typed(db, "Navy Hoodie", "hoodies", _coloured("navy"))
    await _typed(db, "Red Tee", "t_shirts", _coloured("red"))
    reply = await client.get(
        f"{P}/search", params={"type": "hoodies", "colour": "red", "facets": "true"}
    )
    assert reply.status_code == 200, reply.text[:300]
    body = reply.json()
    assert [i["title"] for i in body["items"]] == ["Red Hoodie"]
    facets = body["facets"]
    # Types: red things of every type. Colours: hoodies of every colour.
    assert {f["value"]: f["count"] for f in facets["types"]} == {"hoodies": 1, "t_shirts": 1}
    assert {f["value"]: f["count"] for f in facets["colour_families"]} == {"red": 1, "navy": 1}
    assert body["items"][0]["product_type"] == "hoodies"


async def _collection(client, admin, rule=None):
    body = {"slug": f"c-{uuid.uuid4().hex[:8]}", "title": "Christmas"}
    if rule is not None:
        body["rule"] = rule
    r = await client.post(f"{P}/collections", json=body, headers=admin)
    assert r.status_code == 201, r.text[:300]
    return r.json()["id"]


async def test_search_within_a_collection(client, db, admin_headers):
    pinned = await _typed(db, "Pinned Mug", "mugs")
    await _typed(db, "Tagged Hoodie", "hoodies")
    tagged = await product(db, "Xmas Hoodie", tags=["christmas"])
    tagged.product_type = "hoodies"
    await _typed(db, "Elsewhere Mug", "mugs")
    await db.flush()
    cid = await _collection(
        client,
        admin_headers,
        {"match": "all", "conditions": [{"field": "tag", "op": "equals", "value": "christmas"}]},
    )
    r = await client.post(
        f"{P}/collections/{cid}/products",
        json={"product_id": str(pinned.id)},
        headers=admin_headers,
    )
    assert r.status_code in (200, 201), r.text[:300]

    # No words: the collection's order, pinned first.
    assert await titles(client, collection=cid) == ["Pinned Mug", "Xmas Hoodie"]
    assert await titles(client, collection=cid, type="hoodies") == ["Xmas Hoodie"]
    missing = await client.get(f"{P}/search", params={"collection": str(uuid.uuid4())})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "collection_not_found"


# --- suggestions --------------------------------------------------------------------------


async def test_suggestions_carry_type_picture_and_price(client, db):
    await _typed(db, "Christmas Cocoa Mug", "mugs", variant(price=1800))
    reply = await client.get(f"{P}/suggest", params={"q": "chr"})
    assert reply.status_code == 200, reply.text[:300]
    body = reply.json()
    assert body["currency"] == "USD"
    item = body["products"][0]
    assert item["title"] == "Christmas Cocoa Mug"
    assert item["product_type"] == "mugs" and item["price_from_minor"] == 1800
    assert "image" in item  # null here: the seeded product has no picture


async def test_an_empty_box_suggests_popular_searches_only(client, db):
    today = search_repository.today()
    db.add_all(
        [
            SearchTerm(day=today, term="christmas hoodie", searches=40, zero_results=0),
            SearchTerm(day=today, term="mug for mom", searches=12, zero_results=0),
            SearchTerm(day=today, term="my own name", searches=1, zero_results=0),
            SearchTerm(day=today, term="nothing found", searches=30, zero_results=30),
            SearchTerm(day=today - timedelta(days=60), term="old", searches=99, zero_results=0),
        ]
    )
    await db.flush()
    await product(db, "Christmas Hoodie")
    empty = (await client.get(f"{P}/suggest", params={"q": ""})).json()
    assert empty["queries"] == ["christmas hoodie", "mug for mom"]
    assert empty["products"] == []
    one = (await client.get(f"{P}/suggest", params={"q": "c"})).json()
    assert one["queries"] == [] and one["products"] == []
