"""Exclusions: a rule-driven collection can be told never to show a product.

With pins this completes the model: a collection shows its pinned products, plus what its
rule matches, less its exclusions. A product is pinned, excluded or neither, never both.
"""

import uuid

from sqlalchemy import select

from domains.catalog.models import CollectionExclusion
from tests.test_catalog_audit import one, rows
from tests.test_catalog_collections import _add, _c, _collection, _product_api, _rule

P = "/api/v1/catalog"
SUMMER = _rule(_c("tag", "equals", "summer"))


async def _ids(client, collection_id, headers=None):
    r = await client.get(f"{P}/collections/{collection_id}/products", headers=headers)
    if r.status_code == 404 and headers is None:
        # To the public a collection with nothing to show does not exist (see test_empty_collections).
        assert r.json()["error"]["code"] == "collection_not_found"
        return []
    assert r.status_code == 200, r.text[:300]
    return [item["id"] for item in r.json()["items"]]


async def _exclude(client, admin, collection_id, product_id):
    return await client.post(
        f"{P}/collections/{collection_id}/exclusions",
        json={"product_id": product_id},
        headers=admin,
    )


async def _unexclude(client, admin, collection_id, product_id):
    return await client.delete(
        f"{P}/collections/{collection_id}/exclusions/{product_id}", headers=admin
    )


async def _patch(client, admin, collection_id, **body):
    return await client.patch(f"{P}/collections/{collection_id}", json=body, headers=admin)


# --- the basic effect -------------------------------------------------------------------------


async def test_an_excluded_product_disappears_even_though_the_rule_matches_it(
    client, admin_headers
):
    coll = await _collection(client, admin_headers, SUMMER)
    keep = await _product_api(client, admin_headers, "Keep", tags=["summer"])
    drop = await _product_api(client, admin_headers, "Drop", tags=["summer"])
    assert set(await _ids(client, coll["id"])) == {keep["id"], drop["id"]}

    r = await _exclude(client, admin_headers, coll["id"], drop["id"])
    assert r.status_code == 201
    assert r.json() == {
        "collection_id": coll["id"],
        "product_id": drop["id"],
        "slug": drop["slug"],
        "title": "Drop",
    }
    assert await _ids(client, coll["id"]) == [keep["id"]]
    listing = (await client.get(f"{P}/collections/{coll['id']}/products")).json()
    assert listing["total"] == 1  # the total agrees with the page
    # Admins see every status, but not a product the collection excludes.
    assert await _ids(client, coll["id"], admin_headers) == [keep["id"]]


async def test_excluding_is_idempotent_and_removing_brings_the_product_back(client, admin_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    product = await _product_api(client, admin_headers, "P", tags=["summer"])
    assert (await _exclude(client, admin_headers, coll["id"], product["id"])).status_code == 201
    assert (await _exclude(client, admin_headers, coll["id"], product["id"])).status_code == 200
    assert await _ids(client, coll["id"]) == []

    assert (await _unexclude(client, admin_headers, coll["id"], product["id"])).status_code == 204
    assert await _ids(client, coll["id"]) == [product["id"]]
    gone = await _unexclude(client, admin_headers, coll["id"], product["id"])
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "exclusion_not_found"


async def test_an_exclusion_holds_when_the_product_is_published_later(client, admin_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    draft = await _product_api(client, admin_headers, "Later", tags=["summer"], live=False)
    assert (await _exclude(client, admin_headers, coll["id"], draft["id"])).status_code == 201
    from tests.support import map_variant

    await map_variant(client, admin_headers, draft["variants"][0]["id"])
    published = await client.post(f"{P}/products/{draft['id']}/publish", headers=admin_headers)
    assert published.status_code == 200
    assert await _ids(client, coll["id"]) == []


# --- the rules of the road ---------------------------------------------------------------------


async def test_a_collection_without_a_rule_has_nothing_to_exclude_from(client, admin_headers):
    coll = await _collection(client, admin_headers)
    product = await _product_api(client, admin_headers)
    r = await _exclude(client, admin_headers, coll["id"], product["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "collection_has_no_rule"


async def test_pinning_and_excluding_a_product_are_mutually_exclusive(client, admin_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    pinned = await _product_api(client, admin_headers, "Pinned", tags=["summer"])
    excluded = await _product_api(client, admin_headers, "Excluded", tags=["summer"])
    await _add(client, admin_headers, coll["id"], pinned["id"])
    await _exclude(client, admin_headers, coll["id"], excluded["id"])

    r = await _exclude(client, admin_headers, coll["id"], pinned["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "product_is_pinned"
    r = await _add(client, admin_headers, coll["id"], excluded["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "product_is_excluded"

    # Either way out is explicit: undo one, then do the other.
    await _unexclude(client, admin_headers, coll["id"], excluded["id"])
    assert (await _add(client, admin_headers, coll["id"], excluded["id"])).status_code == 201
    await client.delete(
        f"{P}/collections/{coll['id']}/products/{pinned['id']}", headers=admin_headers
    )
    assert (await _exclude(client, admin_headers, coll["id"], pinned["id"])).status_code == 201


async def test_exclusion_errors_and_auth(client, admin_headers, customer_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    product = await _product_api(client, admin_headers, tags=["summer"])
    url = f"{P}/collections/{coll['id']}/exclusions"
    body = {"product_id": product["id"]}
    assert (await client.post(url, json=body)).status_code == 401
    assert (await client.post(url, json=body, headers=customer_headers)).status_code == 403
    assert (await client.delete(f"{url}/{product['id']}")).status_code == 401
    assert (
        await client.delete(f"{url}/{product['id']}", headers=customer_headers)
    ).status_code == 403
    ghost = await _exclude(client, admin_headers, coll["id"], str(uuid.uuid4()))
    assert ghost.status_code == 404 and ghost.json()["error"]["code"] == "product_not_found"
    nowhere = await _exclude(client, admin_headers, str(uuid.uuid4()), product["id"])
    assert nowhere.status_code == 404 and nowhere.json()["error"]["code"] == "collection_not_found"
    gone = await _unexclude(client, admin_headers, str(uuid.uuid4()), product["id"])
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "collection_not_found"


async def test_listing_exclusions_is_admin_only_and_paginated(
    client, admin_headers, customer_headers
):
    coll = await _collection(client, admin_headers, SUMMER)
    made = []
    for title in ("Beta", "Alpha", "Gamma"):
        product = await _product_api(client, admin_headers, title, tags=["summer"])
        await _exclude(client, admin_headers, coll["id"], product["id"])
        made.append(product)
    url = f"{P}/collections/{coll['id']}/exclusions"
    assert (await client.get(url)).status_code == 401
    assert (await client.get(url, headers=customer_headers)).status_code == 403

    page = (await client.get(f"{url}?page_size=2", headers=admin_headers)).json()
    assert page["total"] == 3 and page["pages"] == 2
    assert [i["title"] for i in page["items"]] == ["Alpha", "Beta"]  # by title
    last = (await client.get(f"{url}?page=2&page_size=2", headers=admin_headers)).json()
    assert [i["title"] for i in last["items"]] == ["Gamma"]
    ghost = await client.get(f"{P}/collections/{uuid.uuid4()}/exclusions", headers=admin_headers)
    assert ghost.status_code == 404


async def test_collections_report_how_many_products_they_exclude(client, admin_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    assert coll["exclusion_count"] == 0
    product = await _product_api(client, admin_headers, tags=["summer"])
    await _exclude(client, admin_headers, coll["id"], product["id"])
    got = (await client.get(f"{P}/collections/{coll['id']}", headers=admin_headers)).json()
    assert got["exclusion_count"] == 1 and got["kind"] == "smart"  # exclusions do not change kind
    listed = (await client.get(f"{P}/collections?page_size=100", headers=admin_headers)).json()[
        "items"
    ]
    assert {c["id"]: c["exclusion_count"] for c in listed}[coll["id"]] == 1


async def test_a_hybrid_keeps_its_pins_while_the_rule_loses_exclusions(client, admin_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    pinned = await _product_api(client, admin_headers, "Pinned")
    shown = await _product_api(client, admin_headers, "Shown", tags=["summer"])
    hidden = await _product_api(client, admin_headers, "Hidden", tags=["summer"])
    await _add(client, admin_headers, coll["id"], pinned["id"])
    await _exclude(client, admin_headers, coll["id"], hidden["id"])
    assert await _ids(client, coll["id"]) == [pinned["id"], shown["id"]]
    assert (await client.get(f"{P}/collections/{coll['id']}")).json()["kind"] == "hybrid"


# --- exclusions and rule changes ---------------------------------------------------------------


async def test_changing_the_rule_keeps_the_exclusions(client, admin_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    hidden = await _product_api(client, admin_headers, "Hidden", tags=["summer", "sale"])
    shown = await _product_api(client, admin_headers, "Shown", tags=["sale"])
    await _exclude(client, admin_headers, coll["id"], hidden["id"])
    new_rule = _rule(_c("tag", "equals", "sale"))

    warned = await _patch(client, admin_headers, coll["id"], rule=new_rule)
    # Only Shown would appear, and nothing visible goes: the excluded product is not counted.
    assert warned.json()["error"]["meta"]["products_added"] == 1
    assert warned.json()["error"]["meta"]["products_removed"] == 0
    await _patch(client, admin_headers, coll["id"], rule=new_rule, confirm=True)
    assert await _ids(client, coll["id"]) == [shown["id"]]  # still excluded under the new rule


async def test_removing_and_restoring_a_rule_is_reversible_for_exclusions(client, admin_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    kept = await _product_api(client, admin_headers, "Kept", tags=["summer"])
    hidden = await _product_api(client, admin_headers, "Hidden", tags=["summer"])
    await _exclude(client, admin_headers, coll["id"], hidden["id"])

    # Pinning today's matches does not pin the excluded product: it was not showing.
    done = await _patch(client, admin_headers, coll["id"], rule=None, pin_current_matches=True)
    assert done.status_code == 200 and done.json()["member_count"] == 1
    assert done.json()["exclusion_count"] == 1  # kept, inert while there is no rule
    assert await _ids(client, coll["id"]) == [kept["id"]]

    back = await _patch(client, admin_headers, coll["id"], rule=SUMMER, confirm=True)
    assert back.status_code == 200
    assert await _ids(client, coll["id"]) == [kept["id"]]  # Hidden is still hidden


async def test_removing_a_rule_does_not_count_excluded_products_as_lost(client, admin_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    await _product_api(client, admin_headers, "Shown", tags=["summer"])
    hidden = await _product_api(client, admin_headers, "Hidden", tags=["summer"])
    await _exclude(client, admin_headers, coll["id"], hidden["id"])
    warned = await _patch(client, admin_headers, coll["id"], rule=None)
    assert warned.json()["error"]["meta"]["products_removed"] == 1  # only what shoppers see


# --- housekeeping -------------------------------------------------------------------------------


async def test_deleting_a_collection_removes_its_exclusions(client, admin_headers, db):
    coll = await _collection(client, admin_headers, SUMMER)
    product = await _product_api(client, admin_headers, tags=["summer"])
    await _exclude(client, admin_headers, coll["id"], product["id"])
    assert (
        await client.delete(f"{P}/collections/{coll['id']}", headers=admin_headers)
    ).status_code == 204
    left = await db.execute(
        select(CollectionExclusion).where(
            CollectionExclusion.collection_id == uuid.UUID(coll["id"])
        )
    )
    assert left.first() is None
    assert (await client.get(f"{P}/products/{product['id']}")).status_code == 200  # product stays


async def test_exclusions_are_audited(client, db, admin_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    product = await _product_api(client, admin_headers, tags=["summer"])
    await _exclude(client, admin_headers, coll["id"], product["id"])
    await _exclude(client, admin_headers, coll["id"], product["id"])  # a repeat changed nothing
    row = await one(db, "collection_product_excluded", "collection", coll["id"])
    assert row.meta == {"product_id": product["id"]}
    await _unexclude(client, admin_headers, coll["id"], product["id"])
    await one(db, "collection_exclusion_removed", "collection", coll["id"])
    refused = await _exclude(client, admin_headers, str(uuid.uuid4()), product["id"])
    assert refused.status_code == 404
    assert len(await rows(db, "collection_product_excluded")) == 1
