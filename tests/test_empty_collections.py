"""Empty collections are hidden from customers, and every collection reports a real count.

A collection is empty to the public when it shows no active product: nothing pinned or matched,
or everything it holds is a draft or archived. Staff always see every collection.
"""

from sqlalchemy import event

from tests.test_catalog_collections import _add, _c, _collection, _product_api, _rule

P = "/api/v1/catalog"
SUMMER = _rule(_c("tag", "equals", "summer"))


async def _listed(client, headers=None, **params):
    query = "&".join(f"{k}={v}" for k, v in {"page_size": 100, **params}.items())
    r = await client.get(f"{P}/collections?{query}", headers=headers)
    assert r.status_code == 200, r.text[:300]
    return r.json()


async def test_an_empty_collection_is_hidden_from_the_public_but_not_from_staff(
    client, admin_headers
):
    empty = await _collection(client, admin_headers)
    full = await _collection(client, admin_headers)
    product = await _product_api(client, admin_headers)
    await _add(client, admin_headers, full["id"], product["id"])

    public = {c["id"] for c in (await _listed(client))["items"]}
    assert full["id"] in public and empty["id"] not in public
    staff = {c["id"] for c in (await _listed(client, admin_headers))["items"]}
    assert {full["id"], empty["id"]} <= staff

    assert (await client.get(f"{P}/collections/{empty['id']}")).status_code == 404
    gone = await client.get(f"{P}/collections/handle/{empty['handle']}")
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "collection_not_found"
    assert (await client.get(f"{P}/collections/{full['id']}")).status_code == 200
    assert (
        await client.get(f"{P}/collections/{empty['id']}", headers=admin_headers)
    ).status_code == 200


async def test_the_products_route_hides_an_empty_collection_like_the_other_reads(
    client, admin_headers
):
    empty = await _collection(client, admin_headers)
    r = await client.get(f"{P}/collections/{empty['id']}/products")
    assert r.status_code == 404 and r.json()["error"]["code"] == "collection_not_found"
    staff = await client.get(f"{P}/collections/{empty['id']}/products", headers=admin_headers)
    assert staff.status_code == 200 and staff.json()["items"] == [] and staff.json()["total"] == 0

    full = await _collection(client, admin_headers)
    product = await _product_api(client, admin_headers)
    await _add(client, admin_headers, full["id"], product["id"])
    assert (await client.get(f"{P}/collections/{full['id']}/products")).status_code == 200
    # Past the last page the collection still has products: an empty page, not a 404.
    past = await client.get(f"{P}/collections/{full['id']}/products?page=5")
    assert past.status_code == 200 and past.json()["items"] == [] and past.json()["total"] == 1

    # Unknown ids read the same as empty ones.
    unknown = await client.get(f"{P}/collections/00000000-0000-4000-8000-000000000000/products")
    assert unknown.status_code == 404


async def test_a_rule_driven_collection_counts_what_its_rule_matches(client, admin_headers):
    smart = await _collection(client, admin_headers, SUMMER)
    assert (await client.get(f"{P}/collections/{smart['id']}")).status_code == 404  # no match yet

    for title in ("One", "Two"):
        await _product_api(client, admin_headers, title, tags=["summer"])
    await _product_api(client, admin_headers, "Other", tags=["winter"])

    got = (await client.get(f"{P}/collections/{smart['id']}")).json()
    assert got["product_count"] == 2 and got["member_count"] == 0  # matches are not pins
    listed = {c["id"]: c for c in (await _listed(client))["items"]}
    assert listed[smart["id"]]["product_count"] == 2


async def test_pins_matches_and_exclusions_all_count_once(client, admin_headers):
    coll = await _collection(client, admin_headers, SUMMER)
    both = await _product_api(client, admin_headers, "Both", tags=["summer"])
    await _product_api(client, admin_headers, "Matched", tags=["summer"])
    dropped = await _product_api(client, admin_headers, "Dropped", tags=["summer"])
    pinned = await _product_api(client, admin_headers, "Pinned")
    await _add(client, admin_headers, coll["id"], both["id"])  # also matched: counted once
    await _add(client, admin_headers, coll["id"], pinned["id"])
    await client.post(
        f"{P}/collections/{coll['id']}/exclusions",
        json={"product_id": dropped["id"]},
        headers=admin_headers,
    )
    got = (await client.get(f"{P}/collections/{coll['id']}")).json()
    assert got["product_count"] == 3  # both, matched, pinned; the excluded one is gone


async def test_a_collection_of_drafts_is_empty_to_the_public_and_full_to_staff(
    client, admin_headers
):
    coll = await _collection(client, admin_headers)
    draft = await _product_api(client, admin_headers, live=False)
    await _add(client, admin_headers, coll["id"], draft["id"])

    assert (await client.get(f"{P}/collections/{coll['id']}")).status_code == 404
    assert coll["id"] not in {c["id"] for c in (await _listed(client))["items"]}
    staff = (await client.get(f"{P}/collections/{coll['id']}", headers=admin_headers)).json()
    assert staff["product_count"] == 1  # staff count every status


async def test_total_and_pages_count_only_the_collections_the_public_can_see(client, admin_headers):
    product = await _product_api(client, admin_headers)
    shown = []
    for _ in range(3):
        await _collection(client, admin_headers)  # empty, interleaved with the shown ones
        coll = await _collection(client, admin_headers)
        await _add(client, admin_headers, coll["id"], product["id"])
        shown.append(coll["id"])

    page1 = await _listed(client, page_size=2, page=1)
    page2 = await _listed(client, page_size=2, page=2)
    assert page1["total"] == 3 and page1["pages"] == 2
    assert len(page1["items"]) == 2 and len(page2["items"]) == 1
    assert {c["id"] for c in page1["items"] + page2["items"]} == set(shown)
    assert (await _listed(client, admin_headers, page_size=100))["total"] == 6


async def test_the_counts_cost_one_query_however_many_collections_there_are(
    client, admin_headers, db
):
    product = await _product_api(client, admin_headers, tags=["summer"])
    for _ in range(10):
        coll = await _collection(client, admin_headers, SUMMER)
        await _add(client, admin_headers, coll["id"], product["id"])

    statements: list[str] = []
    sync_engine = getattr(db.get_bind(), "sync_engine", db.get_bind())

    def record(conn, cursor, statement, *a):
        if "SUM(CASE" in statement.upper():
            statements.append(statement)

    event.listen(sync_engine, "before_cursor_execute", record)
    try:
        r = await client.get(f"{P}/collections?page_size=50")
    finally:
        event.remove(sync_engine, "before_cursor_execute", record)
    assert r.status_code == 200 and len(r.json()["items"]) == 10
    assert len(statements) == 1


async def test_only_the_page_is_counted_and_emptiness_is_one_existence_query(
    client, admin_headers, db
):
    product = await _product_api(client, admin_headers, tags=["summer"])
    for _ in range(6):
        coll = await _collection(client, admin_headers, SUMMER)
        await _add(client, admin_headers, coll["id"], product["id"])

    sums: list[str] = []
    exists: list[str] = []
    sync_engine = getattr(db.get_bind(), "sync_engine", db.get_bind())

    def record(conn, cursor, statement, *a):
        upper = statement.upper()
        if "SUM(CASE" in upper:
            sums.append(upper)
        elif upper.lstrip().startswith("SELECT EXISTS"):
            exists.append(upper)

    event.listen(sync_engine, "before_cursor_execute", record)
    try:
        r = await client.get(f"{P}/collections?page_size=2")
    finally:
        event.remove(sync_engine, "before_cursor_execute", record)
    assert r.status_code == 200 and r.json()["total"] == 6 and len(r.json()["items"]) == 2
    assert len(sums) == 1 and sums[0].count("SUM(CASE") == 2  # the page's two, not all six
    assert len(exists) == 1
