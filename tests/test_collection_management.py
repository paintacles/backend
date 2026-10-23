"""Collections beyond create: editing, deleting, reordering, hybrid membership and rule changes.

Kinds: manual (pinned members only), smart (a rule only) and hybrid (a rule plus pinned
members, which show first). Changing a rule can add or drop live products, so it must be
confirmed; the refusal says how many.
"""

import uuid

from domains.catalog.models import Collection
from tests.test_catalog_audit import one, rows
from tests.test_catalog_collections import _add, _c, _collection, _product_api, _rule

P = "/api/v1/catalog"


async def _ids(client, collection_id, headers=None, query=""):
    r = await client.get(f"{P}/collections/{collection_id}/products{query}", headers=headers)
    if r.status_code == 404 and headers is None:
        # To the public a collection with nothing to show does not exist (see test_empty_collections).
        assert r.json()["error"]["code"] == "collection_not_found"
        return []
    assert r.status_code == 200, r.text[:300]
    return [item["id"] for item in r.json()["items"]]


async def _patch(client, admin, collection_id, **body):
    return await client.patch(f"{P}/collections/{collection_id}", json=body, headers=admin)


# --- editing -------------------------------------------------------------------------------


async def test_title_and_slug_can_change_and_the_uid_stays(client, admin_headers):
    coll = await _collection(client, admin_headers, slug="old-name")
    r = await _patch(client, admin_headers, coll["id"], title="Fresh", slug="new-name")
    assert r.status_code == 200
    assert r.json()["title"] == "Fresh" and r.json()["slug"] == "new-name"
    assert r.json()["uid"] == coll["uid"]  # the uid never changes
    assert r.json()["handle"] == f"new-name-{coll['uid']}"
    for handle in (r.json()["handle"], coll["handle"]):  # the link shared before still works
        got = await client.get(f"{P}/collections/handle/{handle}", headers=admin_headers)
        assert got.status_code == 200 and got.json()["id"] == coll["id"]
        assert got.json()["handle"] == f"new-name-{coll['uid']}"  # the canonical form
    gone = await client.get(f"{P}/collections/handle/old-name")
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "collection_not_found"


async def test_slugs_do_not_have_to_be_unique(client, admin_headers):
    first = await _collection(client, admin_headers, slug="taken-slug")
    second = await _collection(client, admin_headers, slug="other-slug")
    shared = await _patch(client, admin_headers, second["id"], slug="taken-slug")
    assert shared.status_code == 200 and shared.json()["slug"] == "taken-slug"
    assert shared.json()["handle"] != first["handle"]  # the uids still tell them apart
    same = await _patch(client, admin_headers, first["id"], slug="taken-slug", title="Same slug")
    assert same.status_code == 200


async def test_update_validation_auth_and_unknown_collection(
    client, admin_headers, customer_headers
):
    coll = await _collection(client, admin_headers)
    url = f"{P}/collections/{coll['id']}"
    assert (await client.patch(url, json={"title": "x"})).status_code == 401
    assert (
        await client.patch(url, json={"title": "x"}, headers=customer_headers)
    ).status_code == 403
    for bad in ({}, {"confirm": True}, {"title": None}, {"slug": None}, {"slug": "Not A Slug"}):
        r = await client.patch(url, json=bad, headers=admin_headers)
        assert r.status_code == 422, bad
    ghost = await client.patch(
        f"{P}/collections/{uuid.uuid4()}", json={"title": "x"}, headers=admin_headers
    )
    assert ghost.status_code == 404 and ghost.json()["error"]["code"] == "collection_not_found"


async def test_pin_current_matches_only_goes_with_removing_a_rule(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "a")))
    url = f"{P}/collections/{coll['id']}"
    for body in (
        {"pin_current_matches": True, "title": "x"},
        {"pin_current_matches": True, "rule": _rule(_c("tag", "equals", "b"))},
    ):
        assert (await client.patch(url, json=body, headers=admin_headers)).status_code == 422


async def test_a_bad_rule_is_rejected_on_update(client, admin_headers):
    coll = await _collection(client, admin_headers)
    r = await _patch(client, admin_headers, coll["id"], rule=_rule(_c("title", "gte", "x")))
    assert r.status_code == 422


# --- rule changes need confirmation when they change what shoppers see -------------------------


async def test_adding_a_rule_to_a_manual_collection_warns_then_makes_it_a_hybrid(
    client, admin_headers
):
    coll = await _collection(client, admin_headers)
    pinned = await _product_api(client, admin_headers, "Pinned")
    await _add(client, admin_headers, coll["id"], pinned["id"])
    match = await _product_api(client, admin_headers, "Beach", tags=["summer"])
    await _product_api(client, admin_headers, "Draft Beach", tags=["summer"], live=False)

    rule = _rule(_c("tag", "equals", "summer"))
    warned = await _patch(client, admin_headers, coll["id"], rule=rule)
    assert warned.status_code == 409
    error = warned.json()["error"]
    assert error["code"] == "collection_change_unconfirmed"
    assert error["meta"] == {
        "kind_from": "manual",
        "kind_to": "hybrid",
        "products_added": 1,  # the live match; the draft does not count
        "products_removed": 0,
    }
    untouched = (await client.get(f"{P}/collections/{coll['id']}")).json()
    assert untouched["kind"] == "manual" and untouched["rule"] is None  # a refusal changes nothing

    done = await _patch(client, admin_headers, coll["id"], rule=rule, confirm=True)
    assert done.status_code == 200
    assert done.json()["kind"] == "hybrid" and done.json()["member_count"] == 1
    assert await _ids(client, coll["id"]) == [pinned["id"], match["id"]]  # pinned first


async def test_a_rule_change_that_alters_nothing_live_needs_no_confirmation(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    await _product_api(client, admin_headers, "Draft Only", tags=["summer"], live=False)
    r = await _patch(client, admin_headers, coll["id"], rule=_rule(_c("tag", "equals", "winter")))
    assert r.status_code == 200  # the only product affected is a draft nobody can see
    assert r.json()["rule"]["conditions"][0]["value"] == "winter"


async def test_replacing_a_rule_reports_what_appears_and_what_goes(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    keeps = await _product_api(client, admin_headers, "Keeps", tags=["summer", "sale"])
    await _product_api(client, admin_headers, "Leaves", tags=["summer"])
    arrives = await _product_api(client, admin_headers, "Arrives", tags=["sale"])

    new_rule = _rule(_c("tag", "equals", "sale"))
    warned = await _patch(client, admin_headers, coll["id"], rule=new_rule)
    meta = warned.json()["error"]["meta"]
    assert (meta["products_added"], meta["products_removed"]) == (1, 1)
    assert (meta["kind_from"], meta["kind_to"]) == ("smart", "smart")

    await _patch(client, admin_headers, coll["id"], rule=new_rule, confirm=True)
    assert set(await _ids(client, coll["id"])) == {keeps["id"], arrives["id"]}


async def test_repeating_the_same_rule_is_a_no_op(client, admin_headers):
    rule = _rule(_c("tag", "equals", "summer"))
    coll = await _collection(client, admin_headers, rule)
    await _product_api(client, admin_headers, "Beach", tags=["summer"])
    r = await _patch(client, admin_headers, coll["id"], rule=rule)
    assert r.status_code == 200 and r.json()["kind"] == "smart"


async def test_removing_a_rule_warns_about_what_would_disappear(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    await _product_api(client, admin_headers, "A", tags=["summer"])
    await _product_api(client, admin_headers, "B", tags=["summer"])

    warned = await _patch(client, admin_headers, coll["id"], rule=None)
    assert warned.status_code == 409
    assert warned.json()["error"]["meta"] == {
        "kind_from": "smart",
        "kind_to": "manual",
        "products_added": 0,
        "products_removed": 2,
    }
    assert len(await _ids(client, coll["id"])) == 2  # still all there

    done = await _patch(client, admin_headers, coll["id"], rule=None, confirm=True)
    assert done.json()["kind"] == "manual" and done.json()["smart"] is False
    assert await _ids(client, coll["id"]) == []  # they went, as warned


async def test_removing_a_rule_can_keep_every_product_by_pinning_them(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    for title in ("A", "B", "C"):
        await _product_api(client, admin_headers, title, tags=["summer"])
    draft = await _product_api(client, admin_headers, "D", tags=["summer"], live=False)
    before_public = await _ids(client, coll["id"])
    before_admin = await _ids(client, coll["id"], admin_headers)

    # No confirm needed: nothing visible changes, the matches just stop being computed.
    done = await _patch(client, admin_headers, coll["id"], rule=None, pin_current_matches=True)
    assert done.status_code == 200
    assert done.json()["kind"] == "manual" and done.json()["member_count"] == 4

    assert await _ids(client, coll["id"]) == before_public
    assert await _ids(client, coll["id"], admin_headers) == before_admin
    assert draft["id"] in before_admin  # drafts were pinned too, so publishing one keeps it in

    later = await _product_api(client, admin_headers, "Late", tags=["summer"])
    assert later["id"] not in await _ids(client, coll["id"])  # now it is a manual collection


async def test_the_switch_is_reversible(client, admin_headers):
    rule = _rule(_c("tag", "equals", "summer"))
    coll = await _collection(client, admin_headers, rule)
    inside = await _product_api(client, admin_headers, "Beach", tags=["summer"])
    await _patch(client, admin_headers, coll["id"], rule=None, pin_current_matches=True)
    back = await _patch(client, admin_headers, coll["id"], rule=rule, confirm=True)
    assert back.status_code == 200 and back.json()["kind"] == "hybrid"  # its match is pinned
    assert await _ids(client, coll["id"]) == [inside["id"]]  # shown once, not twice


# --- hybrid collections ----------------------------------------------------------------------


async def test_a_hybrid_shows_pinned_members_first_then_the_rule_matches(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    assert coll["kind"] == "smart"
    matches = [
        (await _product_api(client, admin_headers, f"M{n}", tags=["summer"]))["id"]
        for n in range(3)
    ]
    extra = await _product_api(client, admin_headers, "Hand Picked", tags=["other"])
    also = await _product_api(client, admin_headers, "Also Picked", tags=["other"])
    await _add(client, admin_headers, coll["id"], extra["id"])
    await _add(client, admin_headers, coll["id"], also["id"])

    got = (await client.get(f"{P}/collections/{coll['id']}")).json()
    assert got["kind"] == "hybrid" and got["member_count"] == 2 and got["smart"] is True
    ids = await _ids(client, coll["id"])
    assert ids[:2] == [extra["id"], also["id"]]  # pinned, in the order they were added
    assert set(ids[2:]) == set(matches)
    page = (await client.get(f"{P}/collections/{coll['id']}/products?page_size=2&page=2")).json()
    assert page["total"] == 5 and [i["id"] for i in page["items"]] == ids[2:4]


async def test_a_pinned_product_that_the_rule_also_matches_shows_once(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    both = await _product_api(client, admin_headers, "Both", tags=["summer"])
    await _add(client, admin_headers, coll["id"], both["id"])
    listing = (await client.get(f"{P}/collections/{coll['id']}/products")).json()
    assert listing["total"] == 1 and [i["id"] for i in listing["items"]] == [both["id"]]


async def test_unpinning_returns_a_hybrid_to_smart(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    extra = await _product_api(client, admin_headers, "Extra")
    await _add(client, admin_headers, coll["id"], extra["id"])
    await client.delete(
        f"{P}/collections/{coll['id']}/products/{extra['id']}", headers=admin_headers
    )
    got = await client.get(f"{P}/collections/{coll['id']}", headers=admin_headers)
    assert got.json()["kind"] == "smart"
    assert await _ids(client, coll["id"]) == []


async def test_pinned_drafts_stay_hidden_from_the_public_in_a_hybrid(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    draft = await _product_api(client, admin_headers, "Draft", live=False)
    await _add(client, admin_headers, coll["id"], draft["id"])
    public = await client.get(f"{P}/collections/{coll['id']}/products")
    assert public.status_code == 404  # only a draft: nothing for the public to see
    assert await _ids(client, coll["id"], admin_headers) == [draft["id"]]


async def test_a_collection_reports_its_kind_and_pinned_count_in_listings(client, admin_headers):
    manual = await _collection(client, admin_headers)
    hybrid = await _collection(client, admin_headers, _rule(_c("tag", "equals", "a")))
    product = await _product_api(client, admin_headers)
    await _add(client, admin_headers, manual["id"], product["id"])
    await _add(client, admin_headers, hybrid["id"], product["id"])
    listing = (await client.get(f"{P}/collections?page_size=100")).json()["items"]
    seen = {c["id"]: (c["kind"], c["member_count"]) for c in listing}
    assert seen[manual["id"]] == ("manual", 1)
    assert seen[hybrid["id"]] == ("hybrid", 1)


# --- ordering ----------------------------------------------------------------------------------


async def test_members_added_without_a_position_append_in_order(client, admin_headers):
    coll = await _collection(client, admin_headers)
    ids = []
    for title in ("One", "Two", "Three"):
        product = await _product_api(client, admin_headers, title)
        assert (await _add(client, admin_headers, coll["id"], product["id"])).status_code == 201
        ids.append(product["id"])
    assert await _ids(client, coll["id"]) == ids


async def test_reordering_sets_the_complete_order(client, admin_headers):
    coll = await _collection(client, admin_headers)
    ids = []
    for title in ("One", "Two", "Three"):
        product = await _product_api(client, admin_headers, title)
        await _add(client, admin_headers, coll["id"], product["id"])
        ids.append(product["id"])
    url = f"{P}/collections/{coll['id']}/products/order"
    want = [ids[2], ids[0], ids[1]]
    r = await client.put(url, json={"product_ids": want}, headers=admin_headers)
    assert r.status_code == 200
    assert [m["product_id"] for m in r.json()] == want
    assert [m["position"] for m in r.json()] == [0, 1, 2]
    assert await _ids(client, coll["id"]) == want


async def test_reordering_must_list_every_member_exactly_once(client, admin_headers):
    coll = await _collection(client, admin_headers)
    a = await _product_api(client, admin_headers, "A")
    b = await _product_api(client, admin_headers, "B")
    outsider = await _product_api(client, admin_headers, "Outsider")
    for product in (a, b):
        await _add(client, admin_headers, coll["id"], product["id"])
    url = f"{P}/collections/{coll['id']}/products/order"
    for ids in (
        [a["id"]],  # missing one
        [a["id"], b["id"], outsider["id"]],  # not a member
        [a["id"], a["id"]],  # repeated
        [a["id"], b["id"], b["id"]],
    ):
        r = await client.put(url, json={"product_ids": ids}, headers=admin_headers)
        assert r.status_code == 422 and r.json()["error"]["code"] == "member_order_mismatch"
    assert await _ids(client, coll["id"]) == [a["id"], b["id"]]  # unchanged


async def test_reorder_auth_and_unknown_collection(client, admin_headers, customer_headers):
    coll = await _collection(client, admin_headers)
    product = await _product_api(client, admin_headers)
    await _add(client, admin_headers, coll["id"], product["id"])
    url = f"{P}/collections/{coll['id']}/products/order"
    body = {"product_ids": [product["id"]]}
    assert (await client.put(url, json=body)).status_code == 401
    assert (await client.put(url, json=body, headers=customer_headers)).status_code == 403
    ghost = await client.put(
        f"{P}/collections/{uuid.uuid4()}/products/order", json=body, headers=admin_headers
    )
    assert ghost.status_code == 404 and ghost.json()["error"]["code"] == "collection_not_found"
    assert (
        await client.put(url, json={"product_ids": []}, headers=admin_headers)
    ).status_code == 422


async def test_reordering_a_hybrid_orders_only_the_pinned_members(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    match = await _product_api(client, admin_headers, "Match", tags=["summer"])
    a = await _product_api(client, admin_headers, "A")
    b = await _product_api(client, admin_headers, "B")
    for product in (a, b):
        await _add(client, admin_headers, coll["id"], product["id"])
    url = f"{P}/collections/{coll['id']}/products/order"
    await client.put(url, json={"product_ids": [b["id"], a["id"]]}, headers=admin_headers)
    assert await _ids(client, coll["id"]) == [b["id"], a["id"], match["id"]]
    refused = await client.put(
        url, json={"product_ids": [b["id"], a["id"], match["id"]]}, headers=admin_headers
    )
    assert refused.status_code == 422  # a rule match is not a pinned member


# --- deleting ----------------------------------------------------------------------------------


async def test_deleting_a_collection_removes_it_and_its_pins_but_not_the_products(
    client, admin_headers, customer_headers
):
    coll = await _collection(client, admin_headers)
    product = await _product_api(client, admin_headers)
    await _add(client, admin_headers, coll["id"], product["id"])
    url = f"{P}/collections/{coll['id']}"
    assert (await client.delete(url)).status_code == 401
    assert (await client.delete(url, headers=customer_headers)).status_code == 403

    assert (await client.delete(url, headers=admin_headers)).status_code == 204
    gone = await client.get(url)
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "collection_not_found"
    assert (await client.get(f"{P}/products/{product['id']}")).status_code == 200
    again = await client.delete(url, headers=admin_headers)
    assert again.status_code == 404


async def test_a_deleted_slug_can_be_used_again(client, admin_headers):
    coll = await _collection(client, admin_headers, slug="reusable")
    await client.delete(f"{P}/collections/{coll['id']}", headers=admin_headers)
    again = await client.post(
        f"{P}/collections", json={"slug": "reusable", "title": "Back"}, headers=admin_headers
    )
    assert again.status_code == 201


# --- rules on the API ------------------------------------------------------------------------------


async def test_option_conditions_need_a_name_and_only_they_may_have_one(client, admin_headers):
    for condition in (
        _c("option", "equals", "Large"),  # which option?
        _c("tag", "equals", "x") | {"name": "Size"},  # a name means nothing here
    ):
        r = await client.post(
            f"{P}/collections",
            json={"slug": "bad-option", "title": "x", "rule": _rule(condition)},
            headers=admin_headers,
        )
        assert r.status_code == 422, condition
    ok = await _collection(
        client, admin_headers, _rule(_c("option", "equals", "Large") | {"name": "Size"})
    )
    assert ok["rule"]["conditions"][0]["name"] == "Size"


async def test_new_rule_fields_work_end_to_end(client, admin_headers):
    coll = await _collection(
        client,
        admin_headers,
        _rule(
            _c("tag", "not_equals", "retired"),
            _c("available", "is", True),
            _c("age_days", "lte", 1),
        ),
    )
    shown = await _product_api(client, admin_headers, "Shown", tags=["new"])
    await _product_api(client, admin_headers, "Retired", tags=["retired"])
    await _product_api(client, admin_headers, "Unavailable", live=False)  # no sellable variant yet
    assert await _ids(client, coll["id"]) == [shown["id"]]


async def test_a_stored_rule_that_no_longer_parses_selects_nothing(client, admin_headers, db):
    await _product_api(client, admin_headers, "Anything")
    broken = Collection(slug="broken-rule", title="Broken", rule={"junk": True})
    db.add(broken)
    await db.flush()
    assert (await client.get(f"{P}/collections/{broken.id}/products")).status_code == 404
    staff = await client.get(f"{P}/collections/{broken.id}/products", headers=admin_headers)
    assert staff.json()["total"] == 0 and staff.json()["items"] == []
    fixed = await _patch(client, admin_headers, str(broken.id), rule=None)
    assert fixed.status_code == 200  # nothing was showing, so nothing is lost by clearing it
    assert fixed.json()["kind"] == "manual"


# --- audit trail -------------------------------------------------------------------------------


async def test_collection_edits_reorders_and_deletes_are_audited(client, db, admin_headers):
    coll = await _collection(client, admin_headers, slug="audited")
    a = await _product_api(client, admin_headers, "A")
    b = await _product_api(client, admin_headers, "B")
    for product in (a, b):
        await _add(client, admin_headers, coll["id"], product["id"])

    await _patch(client, admin_headers, coll["id"], title="Renamed", slug="audited-2")
    row = await one(db, "collection_updated", "collection", coll["id"])
    assert row.meta == {"changed": ["slug", "title"], "kind": "manual", "slug": "audited-2"}

    await client.put(
        f"{P}/collections/{coll['id']}/products/order",
        json={"product_ids": [b["id"], a["id"]]},
        headers=admin_headers,
    )
    row = await one(db, "collection_products_reordered", "collection", coll["id"])
    assert row.meta == {"count": 2}

    await client.delete(f"{P}/collections/{coll['id']}", headers=admin_headers)
    row = await one(db, "collection_deleted", "collection", coll["id"])
    assert row.meta == {"slug": "audited-2"}


async def test_a_refused_or_failed_collection_write_leaves_no_audit_row(client, db, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "a")))
    await _product_api(client, admin_headers, "Match", tags=["a"])
    refused = await _patch(client, admin_headers, coll["id"], rule=None)
    assert refused.status_code == 409
    missing = await client.delete(f"{P}/collections/{uuid.uuid4()}", headers=admin_headers)
    assert missing.status_code == 404
    assert await rows(db, "collection_updated") == []
    assert await rows(db, "collection_deleted") == []
