"""Catalog input bounds, and the smart-collection match cache."""

import time

import pytest

from domains.catalog import repository, service
from domains.catalog.schemas import INT4_MAX, MAX_DESCRIPTION_CHARS
from tests.test_catalog_collections import _c, _collection, _product_api, _rule

P = "/api/v1/catalog"
HOST = "images.example.com"


def _product_body(slug: str, **extra) -> dict:
    return {
        "slug": slug,
        "title": "Tee",
        "variants": [{"sku": f"S-{slug}", "title": "M", "price_minor": 100}],
        **extra,
    }


# -- image position ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("position", "status"), [(-1, 422), (0, 201), (INT4_MAX, 201), (INT4_MAX + 1, 422)]
)
async def test_image_position_is_bounded_by_the_column(
    client, admin_headers, monkeypatch, position, status
):
    monkeypatch.setenv("IMAGE_HOST_ALLOWLIST", HOST)
    made = await client.post(f"{P}/products", json=_product_body("img-pos"), headers=admin_headers)
    added = await client.post(
        f"{P}/products/{made.json()['id']}/images",
        json={"url": f"https://{HOST}/a.png", "position": position},
        headers=admin_headers,
    )
    assert added.status_code == status, added.text[:200]  # 422, never a database 500


# -- description length -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("length", "status"), [(0, 201), (MAX_DESCRIPTION_CHARS, 201), (MAX_DESCRIPTION_CHARS + 1, 422)]
)
async def test_a_product_description_has_a_ceiling_on_create(client, admin_headers, length, status):
    made = await client.post(
        f"{P}/products",
        json=_product_body(f"desc-{length}", description="d" * length),
        headers=admin_headers,
    )
    assert made.status_code == status, made.text[:200]


@pytest.mark.parametrize(
    ("length", "status"), [(MAX_DESCRIPTION_CHARS, 200), (MAX_DESCRIPTION_CHARS + 1, 422)]
)
async def test_a_product_description_has_a_ceiling_on_update(client, admin_headers, length, status):
    made = await client.post(
        f"{P}/products", json=_product_body(f"desc-up-{length}"), headers=admin_headers
    )
    patched = await client.patch(
        f"{P}/products/{made.json()['id']}",
        json={"description": "d" * length},
        headers=admin_headers,
    )
    assert patched.status_code == status, patched.text[:200]


async def test_a_synced_description_is_not_held_to_the_admin_form_limit(db):
    """The cap guards the admin API; Printify's text is cleaned and stored by sync."""
    from domains.catalog import printify_sync

    long = "<p>" + "word " * 6000 + "</p>"
    assert len(printify_sync.description_clean(long)) > MAX_DESCRIPTION_CHARS


# -- smart collection matches are cached per catalog version ----------------------------------


@pytest.fixture
def scans(monkeypatch):
    """Counts how often the whole catalog is paged through a rule."""
    calls = []
    real = repository.iter_products

    def counting(db, *args, **kwargs):
        calls.append(1)
        return real(db, *args, **kwargs)

    monkeypatch.setattr(repository, "iter_products", counting)
    return calls


async def _listing(client, collection_id, headers=None) -> list[str]:
    r = await client.get(f"{P}/collections/{collection_id}/products", headers=headers)
    assert r.status_code == 200
    return [i["id"] for i in r.json()["items"]]


async def test_repeat_reads_scan_the_catalog_once(client, admin_headers, scans):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    inside = await _product_api(client, admin_headers, "Beach Tee", tags=["summer"])
    before = len(scans)
    for _ in range(4):
        assert await _listing(client, coll["id"]) == [inside["id"]]
    assert len(scans) - before == 1


async def test_a_new_product_starts_a_fresh_scan(client, admin_headers, scans):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    first = await _product_api(client, admin_headers, "A", tags=["summer"])
    assert await _listing(client, coll["id"]) == [first["id"]]
    second = await _product_api(client, admin_headers, "B", tags=["summer"])
    assert set(await _listing(client, coll["id"])) == {first["id"], second["id"]}


async def test_the_catalog_version_moves_with_products_and_variants(client, admin_headers, db):
    v0 = await repository.catalog_version(db)
    product = await _product_api(client, admin_headers, "V", price=1500)
    v1 = await repository.catalog_version(db)
    assert v1 != v0
    added = await client.post(
        f"{P}/products/{product['id']}/variants",
        json={"sku": f"EXTRA-{product['id'][:8]}", "title": "L", "price_minor": 100},
        headers=admin_headers,
    )
    assert added.status_code == 201
    assert await repository.catalog_version(db) != v1  # a variant alone changes it


async def test_the_cache_never_leaks_a_draft_to_the_public(client, admin_headers, scans):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "x")))
    live = await _product_api(client, admin_headers, "Live", tags=["x"])
    draft = await _product_api(client, admin_headers, "Draft", tags=["x"], live=False)
    # The admin read fills the cache with every status...
    assert set(await _listing(client, coll["id"], admin_headers)) == {live["id"], draft["id"]}
    # ...and the public read of the same version still sees only what is live.
    assert await _listing(client, coll["id"]) == [live["id"]]
    public = (await client.get(f"{P}/collections/{coll['id']}/products")).json()
    assert public["total"] == 1


async def test_the_ceiling_ttl_forces_a_rescan(client, admin_headers, scans, monkeypatch):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "t")))
    await _product_api(client, admin_headers, "T", tags=["t"])
    await _listing(client, coll["id"])
    await _listing(client, coll["id"])
    before = len(scans)
    later = time.monotonic() + service._MATCH_TTL_SECONDS + 1
    monkeypatch.setattr(service.time, "monotonic", lambda: later)
    await _listing(client, coll["id"])
    assert len(scans) - before == 1


async def test_paging_loads_only_the_requested_page(client, admin_headers, db):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "page")))
    made = [await _product_api(client, admin_headers, f"P{i}", tags=["page"]) for i in range(5)]
    url = f"{P}/collections/{coll['id']}/products"
    page1 = (await client.get(f"{url}?page=1&page_size=2")).json()
    page3 = (await client.get(f"{url}?page=3&page_size=2")).json()
    assert page1["total"] == 5 and len(page1["items"]) == 2 and len(page3["items"]) == 1
    assert {i["id"] for i in page1["items"]} <= {m["id"] for m in made}


async def test_the_cache_is_bounded(client, admin_headers, monkeypatch):
    monkeypatch.setattr(service, "_MATCH_CACHE_MAX", 3)
    await _product_api(client, admin_headers, "Seed", tags=["b"])
    for _ in range(6):
        coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "b")))
        await _listing(client, coll["id"])
    assert len(service._matches) <= 3
