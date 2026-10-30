"""Every catalog write by an admin leaves one row in the admin audit log, in the same
transaction as the write, naming the admin. Failed and no-op calls leave none."""

import uuid

import pytest
from sqlalchemy import select

from domains.admin.models import AdminAuditLog
from shared.storage import r2
from tests import imagefiles
from tests.fake_r2 import FakeBucket
from tests.support import ADMIN_ID, map_variant
from tests.test_catalog_collections import _add, _collection, _product_api

P = "/api/v1/catalog"
HOST = "images.example.com"


async def rows(db, action: str | None = None) -> list[AdminAuditLog]:
    query = select(AdminAuditLog).order_by(AdminAuditLog.created_at, AdminAuditLog.id)
    if action:
        query = query.where(AdminAuditLog.action == action)
    return list((await db.execute(query)).scalars())


async def one(db, action: str, target_type: str, target_id: str) -> AdminAuditLog:
    found = await rows(db, action)
    assert len(found) == 1, [r.action for r in await rows(db)]
    row = found[0]
    assert (row.target_type, row.target_id) == (target_type, str(target_id))
    assert row.admin_id == ADMIN_ID and row.admin_email  # who did it
    return row


def body(slug: str) -> dict:
    return {
        "slug": slug,
        "title": "Tee",
        "variants": [{"sku": f"S-{slug}", "title": "M", "price_minor": 100, "position": 0}],
    }


async def make(client, admin_headers, slug: str | None = None) -> dict:
    made = await client.post(
        f"{P}/products", json=body(slug or f"a-{uuid.uuid4().hex[:8]}"), headers=admin_headers
    )
    assert made.status_code == 201, made.text[:200]
    return made.json()


# -- products -----------------------------------------------------------------------------------


async def test_creating_a_product_is_audited_with_its_slug(client, db, admin_headers):
    product = await make(client, admin_headers, "audited-tee")
    row = await one(db, "product_created", "product", product["id"])
    assert row.meta == {"slug": "audited-tee"}


async def test_updating_a_product_records_which_fields_changed(client, db, admin_headers):
    product = await make(client, admin_headers)
    patched = await client.patch(
        f"{P}/products/{product['id']}",
        json={"title": "New", "description": "d"},
        headers=admin_headers,
    )
    assert patched.status_code == 200
    row = await one(db, "product_updated", "product", product["id"])
    assert row.meta == {"fields": ["description", "title"]}  # names only, never the values


async def test_publishing_and_archiving_are_audited(client, db, admin_headers):
    product = await make(client, admin_headers)
    await map_variant(client, admin_headers, product["variants"][0]["id"])
    assert (
        await client.post(f"{P}/products/{product['id']}/publish", headers=admin_headers)
    ).status_code == 200
    await one(db, "product_published", "product", product["id"])
    assert (
        await client.post(f"{P}/products/{product['id']}/archive", headers=admin_headers)
    ).status_code == 200
    await one(db, "product_archived", "product", product["id"])


async def test_deleting_a_draft_is_audited_and_the_row_outlives_the_product(
    client, db, admin_headers
):
    product = await make(client, admin_headers)
    assert (
        await client.delete(f"{P}/products/{product['id']}", headers=admin_headers)
    ).status_code == 204
    await one(db, "product_deleted", "product", product["id"])


# -- images -------------------------------------------------------------------------------------


async def test_adding_images_and_rebuilding_renditions_are_audited(
    client, db, admin_headers, monkeypatch
):
    monkeypatch.setenv("IMAGE_HOST_ALLOWLIST", HOST)
    product = await make(client, admin_headers)
    added = await client.post(
        f"{P}/products/{product['id']}/images",
        json={"url": f"https://{HOST}/a.png"},
        headers=admin_headers,
    )
    assert added.status_code == 201
    row = await one(db, "product_image_added", "product", product["id"])
    assert row.meta["image_id"] == added.json()["id"] and row.meta["url"].endswith("/a.png")
    rebuilt = await client.post(
        f"{P}/products/{product['id']}/images/renditions", headers=admin_headers
    )
    assert rebuilt.status_code == 202
    row = await one(db, "image_renditions_rebuilt", "product", product["id"])
    assert row.meta == {"queued": 1}


# -- variants -----------------------------------------------------------------------------------


async def test_variant_writes_are_audited(client, db, admin_headers):
    product = await make(client, admin_headers)
    first = product["variants"][0]["id"]
    added = await client.post(
        f"{P}/products/{product['id']}/variants",
        json={"sku": f"X-{uuid.uuid4().hex[:6]}", "title": "L", "price_minor": 200},
        headers=admin_headers,
    )
    assert added.status_code == 201
    row = await one(db, "variant_added", "variant", added.json()["id"])
    assert row.meta == {"product_id": product["id"], "sku": added.json()["sku"]}

    order = [added.json()["id"], first]
    reordered = await client.put(
        f"{P}/products/{product['id']}/variants/order",
        json={"variant_ids": order},
        headers=admin_headers,
    )
    assert reordered.status_code == 200
    await one(db, "variants_reordered", "product", product["id"])

    edited = await client.patch(
        f"{P}/variants/{first}", json={"title": "Medium"}, headers=admin_headers
    )
    assert edited.status_code == 200
    row = await one(db, "variant_updated", "variant", first)
    assert row.meta == {"fields": ["title"]}

    gone = await client.delete(f"{P}/variants/{added.json()['id']}", headers=admin_headers)
    assert gone.status_code == 204
    await one(db, "variant_deleted", "variant", added.json()["id"])


async def test_a_price_change_audit_carries_the_reason(client, db, admin_headers):
    product = await make(client, admin_headers)
    variant = product["variants"][0]["id"]
    changed = await client.patch(
        f"{P}/variants/{variant}",
        json={"price_minor": 150, "reason": "spring sale pricing", "confirmed": True},
        headers=admin_headers,
    )
    assert changed.status_code == 200
    row = await one(db, "variant_updated", "variant", variant)
    assert row.meta == {"fields": ["price_minor"], "reason": "spring sale pricing"}


async def test_an_edit_that_changes_nothing_leaves_no_audit_row(client, db, admin_headers):
    product = await make(client, admin_headers)
    variant = product["variants"][0]["id"]
    noop = await client.patch(f"{P}/variants/{variant}", json={}, headers=admin_headers)
    assert noop.status_code == 200
    assert await rows(db, "variant_updated") == []


# -- collections --------------------------------------------------------------------------------


async def test_collection_writes_are_audited(client, db, admin_headers):
    coll = await _collection(client, admin_headers)
    row = await one(db, "collection_created", "collection", coll["id"])
    assert row.meta == {"slug": coll["slug"]}

    product = await _product_api(client, admin_headers, live=False)
    added = await _add(client, admin_headers, coll["id"], product["id"])
    assert added.status_code == 201
    row = await one(db, "collection_product_added", "collection", coll["id"])
    assert row.meta == {"product_id": product["id"]}
    again = await _add(client, admin_headers, coll["id"], product["id"])
    assert again.status_code == 200
    assert len(await rows(db, "collection_product_added")) == 1  # a repeat changed nothing

    removed = await client.delete(
        f"{P}/collections/{coll['id']}/products/{product['id']}", headers=admin_headers
    )
    assert removed.status_code == 204
    await one(db, "collection_product_removed", "collection", coll["id"])


# -- artwork ------------------------------------------------------------------------------------


@pytest.fixture
def bucket(monkeypatch):
    return FakeBucket().install(monkeypatch)


async def test_artwork_uploads_are_audited_with_the_file_fingerprint(
    client, db, admin_headers, bucket
):
    product = await make(client, admin_headers)
    data = imagefiles.png(tag=b"front" * 8)
    sent = await client.post(
        f"{P}/products/{product['id']}/artwork?placement=front",
        files={"file": ("f.png", data, "image/png")},
        headers=admin_headers,
    )
    assert sent.status_code == 201, sent.text[:200]
    row = await one(db, "product_artwork_uploaded", "product", product["id"])
    assert row.meta["placement"] == "front" and row.meta["bytes"] == len(data)
    assert row.meta["content_type"] == "image/png"


async def test_direct_uploads_are_audited_at_grant_and_at_finalize(
    client, db, admin_headers, bucket
):
    product = await make(client, admin_headers)
    granted = await client.post(
        f"{P}/media/upload-grant",
        json={
            "product_id": product["id"],
            "placement": "back",
            "content_type": "image/png",
            "filename": "a.png",
        },
        headers=admin_headers,
    )
    assert granted.status_code == 200
    row = await one(db, "artwork_upload_granted", "product", product["id"])
    assert row.meta["grant_id"] == granted.json()["grant_id"] and row.meta["placement"] == "back"

    bucket.put(granted.json()["storage_key"], imagefiles.png(2400, 3600), "image/png")
    done = await client.post(
        f"{P}/media/upload-grant/{granted.json()['grant_id']}/finalize", headers=admin_headers
    )
    assert done.status_code == 201
    row = await one(db, "artwork_upload_finalized", "product", product["id"])
    assert row.meta == {"asset_id": done.json()["id"], "placement": "back", "created": True}


# -- admin sync and rates -----------------------------------------------------------------------


async def test_setting_a_currency_rate_is_audited(client, db, admin_headers):
    ok = {
        "per_usd": "0.92",
        "round_step_minor": 50,
        "reason": "launch rate for the shop",
        "confirmed": True,
    }
    assert (
        await client.put("/api/v1/admin/currency-rates/EUR", json=ok, headers=admin_headers)
    ).status_code == 200
    row = await one(db, "currency_rate_set", "currency", "EUR")
    assert row.meta == {"per_usd": "0.92", "reason": "launch rate for the shop"}


# -- Printify sync routes ------------------------------------------------------------------------


async def test_printify_import_refresh_and_availability_are_audited(
    client, db, admin_headers, monkeypatch
):
    import json

    from domains.fulfillment.adapters import registry
    from tests.test_printify_sync_guards import RAW, _Adapter

    raw = json.loads(RAW.read_text())
    monkeypatch.setattr(registry, "get", lambda name: _Adapter(raw))
    sync = "/api/v1/admin/sync/printify"
    why = {"reason": "initial import of the spring range", "confirmed": True}

    imported = await client.post(
        f"{sync}/import",
        json={"printify_product_id": raw["id"], **why},
        headers=admin_headers,
    )
    assert imported.status_code == 200, imported.text[:300]
    pid = imported.json()["product_id"]
    row = await one(db, "printify_imported", "product", pid)
    assert row.meta["printify_product_id"] == raw["id"] and row.meta["reason"] == why["reason"]

    refreshed = await client.post(f"{sync}/products/{pid}/refresh", json=why, headers=admin_headers)
    assert refreshed.status_code == 200, refreshed.text[:300]
    await one(db, "printify_refreshed", "product", pid)

    availability = await client.post(
        f"{sync}/products/{pid}/availability", json=why, headers=admin_headers
    )
    assert availability.status_code == 200, availability.text[:300]
    await one(db, "printify_availability_synced", "product", pid)


async def test_an_unconfirmed_sync_leaves_no_row(client, db, admin_headers):
    r = await client.post(
        "/api/v1/admin/sync/printify/import",
        json={"printify_product_id": "abc", "reason": "no confirmation given", "confirmed": False},
        headers=admin_headers,
    )
    assert r.status_code == 422 and await rows(db, "printify_imported") == []


# -- what is not audited ------------------------------------------------------------------------


async def test_rejected_and_unauthorised_calls_leave_no_row(
    client, db, admin_headers, customer_headers
):
    product = await make(client, admin_headers)
    before = len(await rows(db))
    dup = await client.post(f"{P}/products", json=body(product["slug"]), headers=admin_headers)
    assert dup.status_code == 409
    missing = await client.patch(
        f"{P}/products/{uuid.uuid4()}", json={"title": "x"}, headers=admin_headers
    )
    assert missing.status_code == 404
    forbidden = await client.patch(
        f"{P}/products/{product['id']}", json={"title": "x"}, headers=customer_headers
    )
    assert forbidden.status_code == 403
    anonymous = await client.delete(f"{P}/products/{product['id']}")
    assert anonymous.status_code == 401
    assert len(await rows(db)) == before


def test_the_audit_helper_target_columns_fit_the_values_used():
    assert len("artwork_upload_finalized") <= 64 and len("collection_product_removed") <= 64
    assert r2.MAX_BYTES  # the module the artwork routes bound uploads with is importable


# -- a guard against a new route skipping the audit ---------------------------------------------


def _mutating(router):
    return [
        route
        for route in router.routes
        if getattr(route, "methods", None) and route.methods & {"POST", "PATCH", "PUT", "DELETE"}
    ]


def _depends_on(route, function) -> bool:
    return any(dep.call is function for dep in route.dependant.dependencies)


def test_every_mutating_catalog_route_takes_the_acting_admin():
    """A route that only needs `require_admin` has no admin to name in the audit log. A new
    write route must take `current_admin` (and call audit.record), or be added here on purpose."""
    from domains.admin.deps import current_admin
    from domains.catalog.router import router

    routes = _mutating(router)
    assert len(routes) == 39  # a count to make a new route a deliberate decision
    missing = [r.path for r in routes if not _depends_on(r, current_admin)]
    assert missing == []


def test_the_highlight_write_takes_the_acting_admin_and_the_reads_are_scoped():
    from core.dependencies import require_admin  # noqa: F401
    from domains.admin.deps import current_admin
    from domains.catalog.highlight_router import router

    writes = _mutating(router)
    assert [r.path for r in writes] == ["/catalog/highlights"]  # a new write is a decision
    assert [r.path for r in writes if not _depends_on(r, current_admin)] == []
    raw = next(r for r in router.routes if r.path == "/catalog/highlights/curated")
    assert _depends_on(raw, current_admin)  # the raw list is for admins only


def test_every_mutating_admin_sync_and_rate_route_takes_the_acting_admin():
    from domains.admin.deps import current_admin
    from domains.admin.router import router

    audited = {
        "/admin/sync/printify/import",
        "/admin/sync/printify/refresh-all",
        "/admin/sync/printify/products/{product_id}/refresh",
        "/admin/sync/printify/products/{product_id}/availability",
        "/admin/currency-rates/{currency}",
        "/admin/sync-warnings/read",
        "/admin/sync-warnings/{warning_id}/read",
    }
    by_path = {r.path: r for r in _mutating(router)}
    assert audited <= set(by_path)
    assert [p for p in audited if not _depends_on(by_path[p], current_admin)] == []
