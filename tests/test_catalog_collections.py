"""Collections: manual members, rule-driven (smart) membership, and who may see what.

Before this the collection API could create an empty shell: there was no way to
add a product, and `rule` was stored but never evaluated.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from domains.catalog import collection_rules
from domains.catalog.models import Product, ProductStatus, Variant
from domains.catalog.schemas import CollectionRule
from tests.support import map_variant

P = "/api/v1/catalog"


# --- rule grammar --------------------------------------------------------------------------


def _rule(*conditions, match="all"):
    return {"match": match, "conditions": list(conditions)}


def _c(field, op, value):
    return {"field": field, "op": op, "value": value}


@pytest.mark.parametrize(
    "condition",
    [
        _c("title", "gte", "x"),  # numeric operator on text
        _c("title", "contains", 5),  # number where text belongs
        _c("title", "contains", ""),
        _c("title", "contains", "x" * 101),
        _c("tag", "contains", "summer"),  # tags match exactly
        _c("price_minor", "contains", 5),
        _c("price_minor", "gte", "5"),
        _c("price_minor", "gte", True),
        _c("price_minor", "gte", -1),
        _c("price_minor", "gte", 2_147_483_648),
        _c("secret", "equals", "x"),  # unknown field
        _c("title", "regex", ".*"),  # unknown operator
    ],
)
def test_invalid_conditions_are_rejected(condition):
    with pytest.raises(ValidationError):
        CollectionRule.model_validate(_rule(condition))


def test_rule_shape_limits():
    with pytest.raises(ValidationError):
        CollectionRule.model_validate(_rule())  # no conditions
    with pytest.raises(ValidationError):
        CollectionRule.model_validate(_rule(*[_c("tag", "equals", "t")] * 11))
    with pytest.raises(ValidationError):
        CollectionRule.model_validate(_rule(_c("tag", "equals", "t"), match="most"))
    assert CollectionRule.model_validate(_rule(_c("tag", "equals", "t"))).match == "all"


# --- evaluation ------------------------------------------------------------------------------


def _product(title="Summer Tee", tags=None, prices=(2500,), **attrs) -> Product:
    product = Product(
        id=uuid.uuid4(),
        slug=f"p-{uuid.uuid4().hex[:8]}",
        title=title,
        status=ProductStatus.ACTIVE,
        metafields={"tags": tags} if tags is not None else {},
    )
    product.variants = [
        Variant(
            id=uuid.uuid4(), sku=f"S-{uuid.uuid4().hex[:6]}", title="M", price_minor=p,
            attributes=dict(attrs), position=i,
        )
        for i, p in enumerate(prices)
    ]  # fmt: skip
    return product


@pytest.mark.parametrize(
    ("op", "value", "expected"),
    [
        ("contains", "summer", True),
        ("contains", "TEE", True),
        ("contains", "winter", False),
        ("equals", "summer tee", True),
        ("equals", "summer", False),
        ("starts_with", "SUMMER", True),
        ("starts_with", "tee", False),
    ],
)
def test_title_operators_ignore_case(op, value, expected):
    match = collection_rules.matcher(_rule(_c("title", op, value)))
    assert match(_product("Summer Tee")) is expected


def test_tag_matches_exactly_and_ignores_case():
    match = collection_rules.matcher(_rule(_c("tag", "equals", "Beach")))
    assert match(_product(tags=["beach", "sun"])) is True
    assert match(_product(tags=["beachwear"])) is False
    assert match(_product(tags=None)) is False
    assert match(_product(tags="beach")) is False  # malformed tags never match


def test_price_uses_the_lowest_sellable_variant():
    cheap = collection_rules.matcher(_rule(_c("price_minor", "lte", 2000)))
    assert cheap(_product(prices=(3000, 1500))) is True
    assert cheap(_product(prices=(3000, 2500))) is False
    pricey = collection_rules.matcher(_rule(_c("price_minor", "gte", 4000)))
    assert pricey(_product(prices=(4500, 4000))) is True


def test_price_ignores_variants_nobody_can_buy():
    below = collection_rules.matcher(_rule(_c("price_minor", "lte", 2000)))
    unavailable = _product(prices=(1500,), provider_available=False)
    assert below(unavailable) is False  # the only cheap variant cannot be bought
    nothing = _product(prices=())
    assert below(nothing) is False


def test_all_versus_any():
    both = _rule(_c("title", "contains", "tee"), _c("tag", "equals", "beach"))
    product = _product("Summer Tee", tags=["sun"])
    assert collection_rules.matcher({**both, "match": "all"})(product) is False
    assert collection_rules.matcher({**both, "match": "any"})(product) is True


@pytest.mark.parametrize("stored", [{}, {"match": "all"}, {"conditions": "x"}, {"junk": 1}])
def test_a_stored_rule_that_no_longer_parses_matches_nothing(stored):
    assert collection_rules.matcher(stored)(_product()) is False


# --- API: manual collections ------------------------------------------------------------------


async def _collection(client, admin, rule=None, slug=None):
    body = {"slug": slug or f"c-{uuid.uuid4().hex[:8]}", "title": "Collection"}
    if rule is not None:
        body["rule"] = rule
    r = await client.post(f"{P}/collections", json=body, headers=admin)
    assert r.status_code == 201, r.text[:300]
    return r.json()


async def _product_api(client, admin, title="Tee", tags=None, price=2500, live=True):
    slug = f"cp-{uuid.uuid4().hex[:8]}"
    r = await client.post(
        f"{P}/products",
        json={
            "slug": slug,
            "title": title,
            "metafields": {"tags": tags} if tags else {},
            "variants": [{"sku": f"S-{slug}", "title": "M", "price_minor": price}],
        },
        headers=admin,
    )
    assert r.status_code == 201, r.text[:300]
    product = r.json()
    if live:
        await map_variant(client, admin, product["variants"][0]["id"])
        assert (
            await client.post(f"{P}/products/{product['id']}/publish", headers=admin)
        ).status_code == 200
    return product


async def _add(client, admin, cid, pid, **body):
    return await client.post(
        f"{P}/collections/{cid}/products", json={"product_id": pid, **body}, headers=admin
    )


async def test_collection_reports_whether_it_is_smart(client, admin_headers):
    manual = await _collection(client, admin_headers)
    smart = await _collection(client, admin_headers, _rule(_c("tag", "equals", "a")))
    assert manual["smart"] is False and manual["rule"] is None and manual["kind"] == "manual"
    assert smart["smart"] is True and smart["rule"]["conditions"][0]["field"] == "tag"
    assert smart["kind"] == "smart" and smart["member_count"] == 0
    got = await client.get(f"{P}/collections/{smart['id']}", headers=admin_headers)
    assert got.status_code == 200 and got.json()["smart"] is True
    by_slug = await client.get(f"{P}/collections/handle/{manual['handle']}", headers=admin_headers)
    assert by_slug.status_code == 200 and by_slug.json()["id"] == manual["id"]


async def test_bad_rule_is_rejected_when_the_collection_is_created(client, admin_headers):
    r = await client.post(
        f"{P}/collections",
        json={"slug": "bad-rule", "title": "x", "rule": _rule(_c("title", "gte", "x"))},
        headers=admin_headers,
    )
    assert r.status_code == 422


async def test_unknown_collections_are_404(client):
    for url in (f"{P}/collections/{uuid.uuid4()}", f"{P}/collections/handle/nope"):
        r = await client.get(url)
        assert r.status_code == 404 and r.json()["error"]["code"] == "collection_not_found"
    r = await client.get(f"{P}/collections/{uuid.uuid4()}/products")
    assert r.status_code == 404


async def test_adding_members_is_idempotent_and_ordered(client, admin_headers):
    coll = await _collection(client, admin_headers)
    a = await _product_api(client, admin_headers, "Alpha")
    b = await _product_api(client, admin_headers, "Beta")
    first = await _add(client, admin_headers, coll["id"], a["id"], position=5)
    again = await _add(client, admin_headers, coll["id"], a["id"], position=9)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["position"] == 5  # re-adding changes nothing
    await _add(client, admin_headers, coll["id"], b["id"], position=1)
    listing = (await client.get(f"{P}/collections/{coll['id']}/products")).json()
    assert [i["title"] for i in listing["items"]] == ["Beta", "Alpha"]  # by position


async def test_membership_errors_and_auth(client, admin_headers, customer_headers):
    coll = await _collection(client, admin_headers)
    product = await _product_api(client, admin_headers)
    url = f"{P}/collections/{coll['id']}/products"
    body = {"product_id": product["id"]}
    assert (await client.post(url, json=body)).status_code == 401
    assert (await client.post(url, json=body, headers=customer_headers)).status_code == 403
    ghost = await _add(client, admin_headers, coll["id"], str(uuid.uuid4()))
    assert ghost.status_code == 404 and ghost.json()["error"]["code"] == "product_not_found"
    nowhere = await _add(client, admin_headers, str(uuid.uuid4()), product["id"])
    assert nowhere.status_code == 404 and nowhere.json()["error"]["code"] == "collection_not_found"
    far = await _add(client, admin_headers, coll["id"], product["id"], position=10_001)
    assert far.status_code == 422


async def test_removing_members(client, admin_headers, customer_headers):
    coll = await _collection(client, admin_headers)
    product = await _product_api(client, admin_headers)
    await _add(client, admin_headers, coll["id"], product["id"])
    url = f"{P}/collections/{coll['id']}/products/{product['id']}"
    assert (await client.delete(url)).status_code == 401
    assert (await client.delete(url, headers=customer_headers)).status_code == 403
    assert (await client.delete(url, headers=admin_headers)).status_code == 204
    again = await client.delete(url, headers=admin_headers)
    assert again.status_code == 404 and again.json()["error"]["code"] == "member_not_found"
    listing = f"{P}/collections/{coll['id']}/products"
    assert (await client.get(listing)).status_code == 404  # nothing left to show the public
    assert (await client.get(listing, headers=admin_headers)).json()["total"] == 0


async def test_the_public_sees_only_live_members_admins_see_all(client, admin_headers):
    coll = await _collection(client, admin_headers)
    live = await _product_api(client, admin_headers, "Live")
    draft = await _product_api(client, admin_headers, "Draft", live=False)
    for p in (live, draft):
        await _add(client, admin_headers, coll["id"], p["id"])
    url = f"{P}/collections/{coll['id']}/products"
    public = (await client.get(url)).json()
    assert [i["title"] for i in public["items"]] == ["Live"] and public["total"] == 1
    assert "metafields" not in public["items"][0]  # storefront view
    admin = (await client.get(url, headers=admin_headers)).json()
    assert admin["total"] == 2 and "metafields" in admin["items"][0]


async def test_collection_product_pages_validate_pagination(client, admin_headers):
    coll = await _collection(client, admin_headers)
    for query in ("page=0", "page_size=1000"):
        r = await client.get(f"{P}/collections/{coll['id']}/products?{query}")
        assert r.status_code == 422


# --- API: smart collections ---------------------------------------------------------------------


async def test_smart_collection_membership_is_computed(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    inside = await _product_api(client, admin_headers, "Beach Tee", tags=["Summer"])
    await _product_api(client, admin_headers, "Parka", tags=["winter"])
    hidden = await _product_api(client, admin_headers, "Draft Tee", tags=["summer"], live=False)

    url = f"{P}/collections/{coll['id']}/products"
    public = (await client.get(url)).json()
    assert [i["id"] for i in public["items"]] == [inside["id"]]
    admin = (await client.get(url, headers=admin_headers)).json()
    assert {i["id"] for i in admin["items"]} == {inside["id"], hidden["id"]}

    later = await _product_api(client, admin_headers, "Late Tee", tags=["summer"])
    refreshed = (await client.get(url)).json()  # nothing to rebuild: always current
    assert {i["id"] for i in refreshed["items"]} == {inside["id"], later["id"]}


async def test_smart_collection_price_rule(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("price_minor", "lte", 2000)))
    cheap = await _product_api(client, admin_headers, "Cheap", price=1500)
    await _product_api(client, admin_headers, "Dear", price=4000)
    listing = (await client.get(f"{P}/collections/{coll['id']}/products")).json()
    assert [i["id"] for i in listing["items"]] == [cheap["id"]]


async def test_a_rule_driven_collection_accepts_pinned_members(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "a")))
    product = await _product_api(client, admin_headers)
    added = await _add(client, admin_headers, coll["id"], product["id"])
    assert added.status_code == 201  # pinning makes it a hybrid; it is no longer refused
    removed = await client.delete(
        f"{P}/collections/{coll['id']}/products/{product['id']}", headers=admin_headers
    )
    assert removed.status_code == 204


async def test_smart_collection_pages_across_the_whole_catalog(client, admin_headers, db):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "bulk")))
    base = datetime(2026, 1, 1, tzinfo=UTC)
    db.add_all(
        Product(
            slug=f"bulk-{i}-{uuid.uuid4().hex[:6]}",
            title=f"Bulk {i}",
            status=ProductStatus.ACTIVE,
            metafields={"tags": ["bulk"]},
            created_at=base + timedelta(seconds=i),
            variants=[Variant(sku=f"BK-{i}-{uuid.uuid4().hex[:6]}", title="M", price_minor=100)],
        )
        for i in range(230)
    )
    await db.flush()
    url = f"{P}/collections/{coll['id']}/products"
    first = (await client.get(f"{url}?page=1&page_size=100")).json()
    last = (await client.get(f"{url}?page=3&page_size=100")).json()
    assert first["total"] == 230 and first["pages"] == 3
    assert len(first["items"]) == 100 and len(last["items"]) == 30
    assert first["items"][0]["title"] == "Bulk 229"  # newest first
    assert last["items"][-1]["title"] == "Bulk 0"  # reaches past the first catalog page
