"""Printify sync guards: bad payloads, provider-side deletes, stale stock, scale.

Pins the sync audit findings: a missing provider price imported as a free
variant, empty or duplicate SKUs crashed the flush, a provider-side delete or
print-provider swap read as "unchanged", disabled variants kept their stock,
and everything past the first 200 products was invisible to sync.
"""

import json
from pathlib import Path

import pytest
from sqlalchemy import func, select

from domains.catalog import printify_sync, repository
from domains.catalog import service as catalog_service
from domains.catalog.errors import ProviderPayloadError, SkuConflictError
from domains.catalog.models import Product, Variant
from domains.fulfillment.adapters import registry
from domains.inventory import service as inventory_service

RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)
ADMIN = "/api/v1/admin/sync/printify"


@pytest.fixture
def raw():
    return json.loads(RAW.read_text())


def _enabled(payload):
    return [v for v in payload["variants"] if v["is_enabled"]]


async def _product_count(db) -> int:
    return await db.scalar(select(func.count()).select_from(Product))


class _Adapter:
    """Stands in for the Printify adapter; serves whatever payload it is given."""

    def __init__(self, payload):
        self.payload = payload

    async def get_shop_product(self, *, printify_product_id):
        return self.payload

    async def get_size_guide(self, *, blueprint_id):
        return None


@pytest.fixture
def serve(monkeypatch):
    def _serve(payload):
        monkeypatch.setattr(registry, "get", lambda name: _Adapter(payload))

    return _serve


# --- bad payloads are rejected before any write -----------------------------------------


async def test_missing_price_is_rejected_not_imported_as_free(db, raw):
    for v in raw["variants"]:
        v.pop("price", None)
    with pytest.raises(ProviderPayloadError, match="positive price"):
        await printify_sync.import_printify_product(db, raw, None)
    assert await _product_count(db) == 0


async def test_empty_skus_are_rejected_not_a_flush_crash(db, raw):
    for v in _enabled(raw)[:2]:
        v["sku"] = ""
    with pytest.raises(ProviderPayloadError, match="no sku"):
        await printify_sync.import_printify_product(db, raw, None)
    assert await _product_count(db) == 0


async def test_duplicate_skus_inside_the_payload_are_rejected(db, raw):
    first, second = _enabled(raw)[:2]
    second["sku"] = first["sku"]
    with pytest.raises(ProviderPayloadError, match="duplicate sku"):
        await printify_sync.import_printify_product(db, raw, None)
    assert await _product_count(db) == 0


async def test_disabled_variants_may_be_degenerate(db, raw):
    disabled = [v for v in raw["variants"] if not v["is_enabled"]]
    assert disabled
    for v in disabled:
        v.pop("price", None)
        v["sku"] = ""
    product, report = await printify_sync.import_printify_product(db, raw, None)
    assert report["variants_imported"] == len(_enabled(raw))
    assert product.id


async def test_refresh_with_a_colliding_new_sku_changes_nothing(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    other = Product(slug="other", title="Other", metafields={})
    db.add(other)
    await db.flush()
    db.add(Variant(product_id=other.id, sku="TAKEN-ELSEWHERE", title="x", price_minor=100))
    await db.flush()

    changed = json.loads(json.dumps(raw))
    clone = dict(_enabled(changed)[0], id=987654321, sku="TAKEN-ELSEWHERE")
    changed["variants"].append(clone)
    before = (await catalog_service.get_by_id(db, product.id)).metafields["sync"][
        "last_content_hash"
    ]
    with pytest.raises(SkuConflictError):
        await printify_sync.apply_content_sync(db, product, changed, None)
    fresh = await catalog_service.get_by_id(db, product.id)
    assert len(fresh.variants) == len(_enabled(raw))
    assert fresh.metafields["sync"]["last_content_hash"] == before


async def test_refresh_rejects_a_new_variant_whose_sku_repeats_in_the_payload(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    changed = json.loads(json.dumps(raw))
    changed["variants"].append(dict(_enabled(changed)[0], id=111, sku="NEW-1"))
    changed["variants"].append(dict(_enabled(changed)[0], id=112, sku="NEW-1"))
    with pytest.raises(ProviderPayloadError, match="duplicate sku"):
        await printify_sync.apply_content_sync(db, product, changed, None)


# --- admin routes translate those failures ------------------------------------------------


def _body(pid):
    return {"printify_product_id": pid, "reason": "audit regression check", "confirmed": True}


async def test_admin_import_maps_payload_and_sku_failures(client, admin_headers, db, raw, serve):
    bad = json.loads(json.dumps(raw))
    for v in bad["variants"]:
        v.pop("price", None)
    serve(bad)
    r = await client.post(f"{ADMIN}/import", json=_body(bad["id"]), headers=admin_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "provider_payload_invalid"

    serve(raw)
    ok = await client.post(f"{ADMIN}/import", json=_body(raw["id"]), headers=admin_headers)
    assert ok.status_code == 200, ok.text[:300]

    twin = json.loads(json.dumps(raw))
    twin["id"] = "ffffffffffffffffffffffff"
    twin["title"] = "A different title"
    serve(twin)
    r = await client.post(f"{ADMIN}/import", json=_body(twin["id"]), headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "sync_conflict"


async def test_admin_refresh_maps_payload_and_sku_failures(client, admin_headers, db, raw, serve):
    serve(raw)
    imported = await client.post(f"{ADMIN}/import", json=_body(raw["id"]), headers=admin_headers)
    product_id = imported.json()["product_id"]
    refresh = f"{ADMIN}/products/{product_id}/refresh"
    body = {"reason": "audit regression check", "confirmed": True}

    bad = json.loads(json.dumps(raw))
    bad["variants"].append(dict(_enabled(bad)[0], id=222, sku="", title="no sku"))
    serve(bad)
    r = await client.post(refresh, json=body, headers=admin_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "provider_payload_invalid"

    other = Product(slug="other-2", title="Other", metafields={})
    db.add(other)
    await db.flush()
    db.add(Variant(product_id=other.id, sku="CLASH", title="x", price_minor=100))
    await db.flush()
    clash = json.loads(json.dumps(raw))
    clash["variants"].append(dict(_enabled(clash)[0], id=333, sku="CLASH", title="clash"))
    serve(clash)
    r = await client.post(refresh, json=body, headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "sync_conflict"


# --- the content hash sees what a refresh acts on ----------------------------------------------


async def test_provider_side_delete_retires_every_variant_and_is_reversible(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    live = len(_enabled(raw))

    gone = json.loads(json.dumps(raw))
    gone["is_deleted"] = True
    report = await printify_sync.apply_content_sync(db, product, gone, None)
    assert report["unchanged"] is False and report["variants_retired"] == live
    fresh = await catalog_service.get_by_id(db, product.id)
    assert all(v.attributes["provider_enabled"] is False for v in fresh.variants)
    assert fresh.metafields["sync"]["provider_deleted"] is True
    assert printify_sync.present_public(fresh)["variants"] == []  # nothing left to sell

    # Callers load the product fresh for each sync (save() expires relationships).
    again = await printify_sync.apply_content_sync(
        db, await catalog_service.get_by_id(db, product.id), gone, None
    )
    assert again["unchanged"] is True  # stable: a repeat sync is a no-op

    back = await printify_sync.apply_content_sync(
        db, await catalog_service.get_by_id(db, product.id), raw, None
    )
    assert back["unchanged"] is False and back["variants_updated"] == live
    restored = await catalog_service.get_by_id(db, product.id)
    assert all(v.attributes["provider_enabled"] is True for v in restored.variants)
    assert restored.metafields["sync"]["provider_deleted"] is False


async def test_a_deleted_product_can_always_be_retired_even_if_its_payload_is_degenerate(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    gone = json.loads(json.dumps(raw))
    gone["is_deleted"] = True
    for v in gone["variants"]:
        v.pop("price", None)
    report = await printify_sync.apply_content_sync(db, product, gone, None)
    assert report["variants_retired"] == len(_enabled(raw))


async def test_print_provider_swap_reaches_the_catalog(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    swapped = json.loads(json.dumps(raw))
    swapped["print_provider_id"] = 12345
    report = await printify_sync.apply_content_sync(db, product, swapped, None)
    assert report["unchanged"] is False
    fresh = await catalog_service.get_by_id(db, product.id)
    assert fresh.metafields["provider"]["print_provider_id"] == 12345


# --- stock follows availability ----------------------------------------------------------------------


async def test_a_disabled_variant_loses_its_stock(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    await printify_sync.apply_availability_sync(db, product, raw)
    target = _enabled(raw)[0]
    assert (await inventory_service.availability(db, target["sku"]))[0] == 999

    changed = json.loads(json.dumps(raw))
    next(v for v in changed["variants"] if v["id"] == target["id"])["is_enabled"] = False
    product = await catalog_service.get_by_id(db, product.id)
    report = await printify_sync.apply_availability_sync(db, product, changed)
    assert report["flags_changed"] == 1
    assert (await inventory_service.availability(db, target["sku"]))[0] == 0


async def test_a_deleted_product_has_no_stock_anywhere(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    await printify_sync.apply_availability_sync(db, product, raw)
    gone = json.loads(json.dumps(raw))
    gone["is_deleted"] = True
    product = await catalog_service.get_by_id(db, product.id)
    report = await printify_sync.apply_availability_sync(db, product, gone)
    assert report["flags_changed"] == len(_enabled(raw))
    for v in _enabled(raw)[:5]:
        assert (await inventory_service.availability(db, v["sku"]))[0] == 0


# --- scale: nothing past the first page is invisible --------------------------------------------------


def _bulk(n):
    return [
        Product(
            slug=f"bulk-{i}",
            title="B",
            metafields={"provider": {"printify_product_id": f"pid-{i}"}},
        )
        for i in range(n)
    ]


class _MinimalAdapter:
    def __init__(self, fetched):
        self.fetched = fetched

    async def get_shop_product(self, *, printify_product_id):
        self.fetched.append(printify_product_id)
        return {"id": printify_product_id, "variants": [], "options": [], "images": []}


async def test_iter_products_covers_every_row_exactly_once(db):
    db.add_all(_bulk(201))
    await db.flush()
    pages = [page async for page in repository.iter_products(db, 200, detail=False)]
    assert [len(p) for p in pages] == [200, 1]
    ids = [p.id for page in pages for p in page]
    assert len(ids) == len(set(ids)) == 201


async def test_find_local_product_reaches_past_the_first_page(db):
    db.add_all(_bulk(201))
    await db.flush()
    first_page_last = [p async for p in repository.iter_products(db, 200)][1][0]
    pid = first_page_last.metafields["provider"]["printify_product_id"]  # on page two
    found = await printify_sync.find_local_product(db, pid)
    assert found is not None and found.id == first_page_last.id
    assert await printify_sync.find_local_product(db, "pid-nope") is None


async def test_sweep_rotates_through_every_linked_product(db, monkeypatch):
    from workers.tasks.sync import run_printify_availability_sweep

    db.add_all(_bulk(201))
    await db.flush()
    fetched: list[str] = []
    monkeypatch.setattr(registry, "get", lambda name: _MinimalAdapter(fetched))

    first = await run_printify_availability_sweep(db, limit=100)
    second = await run_printify_availability_sweep(db, limit=100)
    assert first["swept"] == second["swept"] == 100 and first["failed"] == second["failed"] == 0
    assert len(set(fetched)) == 200  # least-recently-checked first: no repeats, no gaps
    third = await run_printify_availability_sweep(db, limit=100)
    assert third["swept"] == 100
    assert set(fetched) == {f"pid-{i}" for i in range(201)}


async def test_sync_writes_take_the_product_row_lock(db, raw, monkeypatch):
    from domains.admin import service as admin_service
    from workers.tasks.sync import run_printify_availability_sweep

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    events: list[str] = []
    real = repository.get_product

    async def spy(db_, product_id, *, for_update=False):
        events.append("lock" if for_update else "read")
        return await real(db_, product_id, for_update=for_update)

    class Recording(_Adapter):
        async def get_shop_product(self, *, printify_product_id):
            events.append("fetch")
            return await super().get_shop_product(printify_product_id=printify_product_id)

    monkeypatch.setattr(repository, "get_product", spy)
    monkeypatch.setattr(registry, "get", lambda name: Recording(raw))

    await run_printify_availability_sweep(db)
    # Provider network time never sits inside the row lock.
    assert events == ["fetch", "lock"]

    events.clear()
    await admin_service.printify_refresh(db, product.id, "audit regression check", True, "admin:t")
    assert events == ["read", "fetch", "lock"]

    events.clear()
    await admin_service.printify_availability(
        db, product.id, "audit regression check", True, "admin:t"
    )
    assert events == ["read", "fetch", "lock"]
