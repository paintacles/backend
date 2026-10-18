"""Store highlights: up to 8 products an admin picked for the storefront.

The list is replaced whole, holds only active products, is rechecked for buyability on every
public read (a dead pick is skipped and trending fills in), blocks archiving a highlighted
product unless asked to remove it, and is cleaned up by the provider sync with a warning.
"""

import copy
import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from domains.catalog import printify_sync
from domains.catalog.models import Product, ProductStatus, StoreHighlight, Variant
from tests.test_catalog_audit import one, rows
from tests.test_catalog_collections import _product_api
from tests.test_printify_sync import RAW

P = "/api/v1/catalog"


async def _put(client, admin, ids):
    return await client.put(f"{P}/highlights", json={"product_ids": ids}, headers=admin)


async def _live(client, admin, n):
    return [(await _product_api(client, admin, title=f"Tee {i}"))["id"] for i in range(n)]


async def _public(client, **kw):
    r = await client.get(f"{P}/highlights", **kw)
    assert r.status_code == 200, r.text[:300]
    return r.json()


async def _stored(db) -> list[tuple[int, str]]:
    found = (await db.execute(select(StoreHighlight).order_by(StoreHighlight.position))).scalars()
    return [(h.position, str(h.product_id)) for h in found]


# --- replacing the list ---------------------------------------------------------------------


async def test_eight_products_can_be_highlighted_in_order(client, admin_headers, db):
    ids = await _live(client, admin_headers, 8)
    r = await _put(client, admin_headers, ids)
    assert r.status_code == 200, r.text[:300]
    assert [(i["position"], i["product_id"], i["live"]) for i in r.json()] == [
        (n, pid, True) for n, pid in enumerate(ids)
    ]
    assert await _stored(db) == list(enumerate(ids))


async def test_replacing_reorders_and_an_empty_list_clears(client, admin_headers, db):
    ids = await _live(client, admin_headers, 3)
    await _put(client, admin_headers, ids)
    await _put(client, admin_headers, [ids[2], ids[0]])
    assert await _stored(db) == [(0, ids[2]), (1, ids[0])]
    assert (await _put(client, admin_headers, [])).json() == []
    assert await _stored(db) == []


async def test_nine_duplicates_unknown_and_inactive_products_are_refused(client, admin_headers, db):
    ids = await _live(client, admin_headers, 9)
    assert (await _put(client, admin_headers, ids)).status_code == 422  # one too many
    assert (await _put(client, admin_headers, [ids[0], ids[0]])).status_code == 422  # repeat
    ghost = str(uuid.uuid4())
    unknown = await _put(client, admin_headers, [ids[0], ghost])
    body = unknown.json()["error"]
    assert unknown.status_code == 422 and body["code"] == "highlight_unknown_product"
    assert body["meta"] == {"product_ids": [ghost]}
    draft = await _product_api(client, admin_headers, live=False)
    refused = await _put(client, admin_headers, [ids[0], draft["id"]])
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "highlight_not_active"
    assert refused.json()["error"]["meta"] == {"product_ids": [draft["id"]]}
    assert await _stored(db) == []  # a refusal changes nothing


async def test_a_refused_replacement_keeps_the_old_list(client, admin_headers, db):
    ids = await _live(client, admin_headers, 2)
    await _put(client, admin_headers, ids)
    assert (await _put(client, admin_headers, [ids[0], str(uuid.uuid4())])).status_code == 422
    assert await _stored(db) == list(enumerate(ids))


async def test_the_database_itself_caps_the_list_at_eight_spots(client, admin_headers, db):
    ids = await _live(client, admin_headers, 2)
    for position, pid in ((8, ids[0]), (-1, ids[0])):
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(StoreHighlight(position=position, product_id=uuid.UUID(pid)))
                await db.flush()
    await _put(client, admin_headers, ids)
    for position, pid in ((0, ids[0]), (5, ids[0])):  # a taken spot, a product already on it
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(StoreHighlight(position=position, product_id=uuid.UUID(pid)))
                await db.flush()


async def test_only_admins_may_read_the_raw_list_or_replace_it(
    client, admin_headers, customer_headers
):
    for headers, expected in ((None, 401), (customer_headers, 403)):
        assert (
            await client.put(f"{P}/highlights", json={"product_ids": []}, headers=headers)
        ).status_code == expected
        assert (
            await client.get(f"{P}/highlights/curated", headers=headers)
        ).status_code == expected


async def test_the_replacement_is_audited_with_before_and_after(client, admin_headers, db):
    ids = await _live(client, admin_headers, 3)
    await _put(client, admin_headers, ids[:2])
    await _put(client, admin_headers, [ids[2]])
    entries = sorted(
        (e.meta for e in await rows(db, "highlights_replaced")),
        key=lambda meta: len(meta["before"]),
    )
    assert entries == [
        {"before": [], "after": ids[:2]},
        {"before": ids[:2], "after": [ids[2]]},
    ]


# --- what the public sees ---------------------------------------------------------------------


async def test_the_public_list_is_the_picks_in_order_then_filled_from_what_is_new(
    client, admin_headers
):
    ids = await _live(client, admin_headers, 3)
    others = await _live(client, admin_headers, 2)
    await _put(client, admin_headers, [ids[2], ids[0]])
    got = await _public(client)
    assert [i["product"]["id"] for i in got["items"][:2]] == [ids[2], ids[0]]
    assert [i["curated"] for i in got["items"]] == [True, True] + [False] * (len(got["items"]) - 2)
    assert got["curated_count"] == 2 and len(got["items"]) <= 8
    filler = [i["product"]["id"] for i in got["items"][2:]]
    assert set(filler) <= {ids[1], *others} and ids[2] not in filler  # never twice
    assert [i["position"] for i in got["items"]] == list(range(len(got["items"])))


async def test_a_pick_that_cannot_be_bought_is_skipped_and_never_shows_as_a_dead_tile(
    client, admin_headers, db
):
    ids = await _live(client, admin_headers, 3)
    await _put(client, admin_headers, ids)
    variant = (
        await db.execute(select(Variant).where(Variant.product_id == uuid.UUID(ids[1])))
    ).scalar_one()
    variant.attributes = {**variant.attributes, "provider_available": False}  # sold out
    await db.flush()
    got = await _public(client)
    shown = [i["product"]["id"] for i in got["items"]]
    assert ids[1] not in shown and shown[:2] == [ids[0], ids[2]]
    assert got["curated_count"] == 2
    raw = (await client.get(f"{P}/highlights/curated", headers=admin_headers)).json()
    assert [(i["product_id"], i["live"]) for i in raw] == [
        (ids[0], True),
        (ids[1], False),  # the admin still sees the pick, marked not live
        (ids[2], True),
    ]


async def test_the_public_view_is_the_storefront_view_and_cacheable(client, admin_headers):
    ids = await _live(client, admin_headers, 1)
    await _put(client, admin_headers, ids)
    anonymous = await client.get(f"{P}/highlights")
    assert anonymous.headers["cache-control"] == "public, max-age=300"
    item = anonymous.json()["items"][0]["product"]
    assert "metafields" not in item or "provider" not in json.dumps(item)
    admin = await client.get(f"{P}/highlights", headers=admin_headers)
    assert admin.headers["cache-control"] == "private, no-store"
    bad = await client.get(f"{P}/highlights?currency=XXX")
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "unsupported_currency"


async def test_with_no_picks_the_list_is_whatever_is_new(client, admin_headers):
    await _live(client, admin_headers, 2)
    got = await _public(client)
    assert got["curated_count"] == 0 and len(got["items"]) == 2
    assert all(i["curated"] is False for i in got["items"])


# --- the archive lock -----------------------------------------------------------------------------


async def test_archiving_a_highlighted_product_is_refused_with_its_position(
    client, admin_headers, db
):
    ids = await _live(client, admin_headers, 3)
    await _put(client, admin_headers, ids)
    r = await client.post(f"{P}/products/{ids[1]}/archive", headers=admin_headers)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "product_in_highlights"
    assert r.json()["error"]["meta"] == {"position": 1}
    assert (await db.get(Product, uuid.UUID(ids[1]))).status == ProductStatus.ACTIVE
    assert await _stored(db) == list(enumerate(ids))  # nothing changed
    assert await rows(db, "product_archived") == []


async def test_archive_can_remove_the_product_from_the_highlights_in_one_step(
    client, admin_headers, db
):
    ids = await _live(client, admin_headers, 3)
    await _put(client, admin_headers, ids)
    r = await client.post(
        f"{P}/products/{ids[1]}/archive",
        json={"remove_from_highlights": True},
        headers=admin_headers,
    )
    assert r.status_code == 200 and r.json()["status"] == "archived"
    assert await _stored(db) == [(0, ids[0]), (2, ids[2])]  # the others keep their spots
    row = await one(db, "product_archived", "product", ids[1])
    assert row.meta == {"removed_from_highlights": True, "highlight_position": 1}
    # the list can still be replaced, and the archived product can not be put back
    assert (await _put(client, admin_headers, [ids[0], ids[2]])).status_code == 200
    again = await _put(client, admin_headers, [ids[1]])
    assert again.json()["error"]["code"] == "highlight_not_active"


async def test_a_plain_archive_works_once_the_product_is_off_the_list_and_for_others(
    client, admin_headers, db
):
    ids = await _live(client, admin_headers, 2)
    await _put(client, admin_headers, [ids[0]])
    other = await client.post(f"{P}/products/{ids[1]}/archive", headers=admin_headers)
    assert other.status_code == 200  # not highlighted: no body, no lock
    flag_off = await client.post(
        f"{P}/products/{ids[0]}/archive",
        json={"remove_from_highlights": False},
        headers=admin_headers,
    )
    assert flag_off.status_code == 409
    await _put(client, admin_headers, [])
    done = await client.post(f"{P}/products/{ids[0]}/archive", headers=admin_headers)
    assert done.status_code == 200
    (row,) = [r for r in await rows(db, "product_archived") if r.target_id == ids[0]]
    assert row.meta == {}  # nothing was removed, so nothing is claimed


# --- our own on/off toggle: unlisting variants -----------------------------------------------------


async def _variant_ids(db, product_id: str) -> list[str]:
    found = await db.execute(
        select(Variant.id)
        .where(Variant.product_id == uuid.UUID(product_id))
        .order_by(Variant.position)
    )
    return [str(v) for v in found.scalars()]


async def _unlist(client, admin, variant_id, **extra):
    return await client.patch(
        f"{P}/variants/{variant_id}",
        json={"attributes": {"listed": False}, **extra},
        headers=admin,
    )


async def test_unlisting_a_variant_of_a_highlight_is_refused(client, admin_headers, db):
    ids = await _live(client, admin_headers, 2)
    await _put(client, admin_headers, ids)
    (variant,) = await _variant_ids(db, ids[1])
    r = await _unlist(client, admin_headers, variant)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "product_in_highlights"
    assert r.json()["error"]["meta"] == {"position": 1}
    got = await db.get(Variant, uuid.UUID(variant))
    await db.refresh(got)
    assert (got.attributes or {}).get("listed", True) is True  # still on sale
    assert await _stored(db) == list(enumerate(ids))
    assert await rows(db, "variant_updated") == []


async def test_the_unlist_can_take_the_product_off_the_highlights_in_one_step(
    client, admin_headers, db
):
    ids = await _live(client, admin_headers, 2)
    await _put(client, admin_headers, ids)
    (variant,) = await _variant_ids(db, ids[0])
    r = await _unlist(client, admin_headers, variant, remove_from_highlights=True)
    assert r.status_code == 200, r.text[:300]
    assert await _stored(db) == [(1, ids[1])]
    row = await one(db, "variant_updated", "variant", variant)
    assert row.meta["fields"] == ["attributes"]
    assert row.meta["removed_from_highlights"] is True and row.meta["highlight_position"] == 0


async def test_unlisting_any_variant_of_a_highlight_is_refused_not_only_the_last(
    client, admin_headers, db
):
    (pid,) = await _live(client, admin_headers, 1)
    first = (await _variant_ids(db, pid))[0]
    extra = Variant(
        product_id=uuid.UUID(pid),
        sku=f"X-{uuid.uuid4().hex[:6]}",
        title="L",
        price_minor=2500,
        position=5,
        attributes={},
    )
    db.add(extra)
    await db.flush()
    await _put(client, admin_headers, [pid])
    for variant in (str(extra.id), first):  # a spare variant and the first one alike
        r = await _unlist(client, admin_headers, variant)
        assert r.status_code == 409 and r.json()["error"]["code"] == "product_in_highlights"
    assert await rows(db, "variant_updated") == []
    assert await _stored(db) == [(0, pid)]
    # listing again (or any other edit) is not an unlist and stays allowed
    ok = await client.patch(
        f"{P}/variants/{extra.id}", json={"attributes": {"listed": True}}, headers=admin_headers
    )
    assert ok.status_code == 200
    # and the explicit flag does it, removing the product from the highlights
    done = await _unlist(client, admin_headers, str(extra.id), remove_from_highlights=True)
    assert done.status_code == 200 and await _stored(db) == []


async def test_a_product_that_is_not_highlighted_can_be_unlisted_freely(client, admin_headers, db):
    ids = await _live(client, admin_headers, 2)
    await _put(client, admin_headers, [ids[0]])
    (variant,) = await _variant_ids(db, ids[1])
    assert (await _unlist(client, admin_headers, variant)).status_code == 200


async def test_the_flag_changes_nothing_when_the_product_is_not_highlighted(
    client, admin_headers, db
):
    (pid,) = await _live(client, admin_headers, 1)
    (variant,) = await _variant_ids(db, pid)
    r = await _unlist(client, admin_headers, variant, remove_from_highlights=True)
    assert r.status_code == 200
    row = await one(db, "variant_updated", "variant", variant)
    assert "removed_from_highlights" not in row.meta


async def test_the_provider_going_dark_is_not_ours_to_block(client, admin_headers, db):
    """Provider flags are sync-owned and the sync is authoritative: the lock only guards the
    admin's own unlist. (The sync side is covered under the provider sync tests.)"""
    ids = await _live(client, admin_headers, 1)
    await _put(client, admin_headers, ids)
    (variant,) = await _variant_ids(db, ids[0])
    reserved = await client.patch(
        f"{P}/variants/{variant}",
        json={"attributes": {"provider_enabled": False}},
        headers=admin_headers,
    )
    assert reserved.status_code == 422  # an admin cannot forge a provider flag to get around it


# --- the provider sync ---------------------------------------------------------------------------


async def _imported(db) -> tuple[Product, dict]:
    raw = json.loads(RAW.read_text())
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    product.status = ProductStatus.ACTIVE
    await db.flush()
    return product, raw


def _all_gone(raw: dict) -> dict:
    gone = copy.deepcopy(raw)
    for variant in gone["variants"]:
        variant["is_enabled"] = False
    return gone


async def test_a_highlight_that_stops_being_sellable_comes_off_with_a_warning(
    client, admin_headers, db
):
    product, raw = await _imported(db)
    kept = await _live(client, admin_headers, 1)
    r = await _put(client, admin_headers, [kept[0], str(product.id)])
    assert r.status_code == 200, r.text[:300]
    assert r.json()[1]["live"] is True

    report = await printify_sync.apply_availability_sync(db, product, _all_gone(raw))
    assert len(report["warnings"]) == 1
    warning = report["warnings"][0]
    assert warning["kind"] == "highlight_removed" and warning["position"] == 1
    assert warning["product_id"] == str(product.id) and warning["product_title"] == product.title
    assert await _stored(db) == [(0, kept[0])]  # the other pick is untouched
    assert product.status == ProductStatus.ACTIVE  # the sync never archives

    listed = (await client.get("/api/v1/admin/sync-warnings", headers=admin_headers)).json()
    assert listed["total"] == 1
    item = listed["items"][0]
    assert item["unread"] is True and item["read_at"] is None
    assert item["source"] == "availability_sync" and item["details"]["position"] == 1
    assert product.title in item["message"]


async def test_a_sync_that_retires_some_variants_keeps_the_product_highlighted(
    client, admin_headers, db
):
    """Highlights are about the product: as long as one variant can still be bought, whatever
    the provider did to the others, the product stays and nothing is logged."""
    product, raw = await _imported(db)
    await _put(client, admin_headers, [str(product.id)])
    enabled = [v for v in raw["variants"] if v["is_enabled"]]
    assert len(enabled) > 2
    partial = copy.deepcopy(raw)
    keep = enabled[0]["id"]
    for v in partial["variants"]:
        if v["id"] != keep:
            v["is_enabled"] = False  # the provider retired every variant but one
    report = await printify_sync.apply_availability_sync(db, product, partial)
    assert report["flags_changed"] > 0 and report["warnings"] == []
    assert await _stored(db) == [(0, str(product.id))]
    assert (await _public(client))["items"][0]["product"]["id"] == str(product.id)

    await db.refresh(product, attribute_names=["variants"])
    out_of_stock = copy.deepcopy(raw)  # the last one sells out at the provider instead
    for v in out_of_stock["variants"]:
        v["is_available"] = False
    report = await printify_sync.apply_availability_sync(db, product, out_of_stock)
    assert [w["kind"] for w in report["warnings"]] == ["highlight_removed"]
    assert await _stored(db) == []


async def test_the_same_sync_twice_warns_once(client, admin_headers, db):
    product, raw = await _imported(db)
    await _put(client, admin_headers, [str(product.id)])
    gone = _all_gone(raw)
    first = await printify_sync.apply_availability_sync(db, product, gone)
    await db.refresh(product, attribute_names=["variants"])  # a save expires relationships
    second = await printify_sync.apply_availability_sync(db, product, gone)
    assert len(first["warnings"]) == 1 and second["warnings"] == []
    total = (await client.get("/api/v1/admin/sync-warnings", headers=admin_headers)).json()["total"]
    assert total == 1


async def test_a_product_that_is_not_highlighted_or_still_sellable_logs_nothing(
    client, admin_headers, db
):
    product, raw = await _imported(db)
    still = await printify_sync.apply_availability_sync(db, product, raw)
    assert still["warnings"] == []  # sellable and not highlighted
    await db.refresh(product, attribute_names=["variants"])
    await _put(client, admin_headers, [str(product.id)])
    assert (await printify_sync.apply_availability_sync(db, product, raw))["warnings"] == []
    assert await _stored(db) == [(0, str(product.id))]  # still sellable: stays
    await db.refresh(product, attribute_names=["variants"])
    gone = await printify_sync.apply_availability_sync(db, product, _all_gone(raw))
    assert len(gone["warnings"]) == 1  # the same product, once it really is unsellable


async def test_a_content_sync_that_retires_everything_also_comes_off(client, admin_headers, db):
    product, raw = await _imported(db)
    await _put(client, admin_headers, [str(product.id)])
    deleted = copy.deepcopy(raw)
    deleted["is_deleted"] = True
    report = await printify_sync.apply_content_sync(db, product, deleted, None)
    assert [w["kind"] for w in report["warnings"]] == ["highlight_removed"]
    assert report["warnings"][0]["position"] == 0 and await _stored(db) == []
    row = (await client.get("/api/v1/admin/sync-warnings", headers=admin_headers)).json()["items"][
        0
    ]
    assert row["source"] == "content_sync"


async def test_the_admin_sync_routes_report_the_warnings(client, admin_headers, db, monkeypatch):
    from domains.fulfillment.adapters import registry
    from tests.test_printify_sync_guards import _Adapter

    product, raw = await _imported(db)
    await _put(client, admin_headers, [str(product.id)])
    monkeypatch.setattr(registry, "get", lambda name: _Adapter(_all_gone(raw)))
    why = {"reason": "checking the product is still sold", "confirmed": True}
    r = await client.post(
        f"/api/v1/admin/sync/printify/products/{product.id}/availability",
        json=why,
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text[:300]
    assert [w["kind"] for w in r.json()["report"]["warnings"]] == ["highlight_removed"]


async def test_the_sweep_returns_the_warnings(client, admin_headers, db, monkeypatch):
    from domains.fulfillment.adapters import registry
    from tests.test_printify_sync import _FakePrintifyAdapter
    from workers.tasks.sync import run_printify_availability_sweep

    product, raw = await _imported(db)
    await _put(client, admin_headers, [str(product.id)])
    monkeypatch.setattr(registry, "get", lambda name: _FakePrintifyAdapter(_all_gone(raw)))
    report = await run_printify_availability_sweep(db)
    assert [w["product_id"] for w in report["warnings"]] == [str(product.id)]
    assert await _stored(db) == []
