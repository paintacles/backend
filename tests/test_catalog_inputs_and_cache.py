"""Catalog input bounds, and how smart collections are read."""

import pytest

from domains.catalog import repository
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


# -- smart collections are evaluated by the database ------------------------------------------


@pytest.fixture
def scans(monkeypatch):
    """Counts how often the whole catalog is paged through Python."""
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


async def test_reading_a_smart_collection_never_pages_the_catalog_through_python(
    client, admin_headers, scans
):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    inside = await _product_api(client, admin_headers, "Beach Tee", tags=["summer"])
    before = len(scans)
    for _ in range(3):
        assert await _listing(client, coll["id"]) == [inside["id"]]
    assert len(scans) == before


async def test_a_new_product_shows_up_on_the_very_next_read(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "summer")))
    first = await _product_api(client, admin_headers, "A", tags=["summer"])
    assert await _listing(client, coll["id"]) == [first["id"]]
    second = await _product_api(client, admin_headers, "B", tags=["summer"])
    assert set(await _listing(client, coll["id"])) == {first["id"], second["id"]}


async def test_an_admin_read_never_leaks_a_draft_to_the_public(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "x")))
    live = await _product_api(client, admin_headers, "Live", tags=["x"])
    draft = await _product_api(client, admin_headers, "Draft", tags=["x"], live=False)
    assert set(await _listing(client, coll["id"], admin_headers)) == {live["id"], draft["id"]}
    assert await _listing(client, coll["id"]) == [live["id"]]
    public = (await client.get(f"{P}/collections/{coll['id']}/products")).json()
    assert public["total"] == 1


async def test_paging_returns_the_requested_page(client, admin_headers):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "page")))
    made = [await _product_api(client, admin_headers, f"P{i}", tags=["page"]) for i in range(5)]
    url = f"{P}/collections/{coll['id']}/products"
    page1 = (await client.get(f"{url}?page=1&page_size=2")).json()
    page3 = (await client.get(f"{url}?page=3&page_size=2")).json()
    assert page1["total"] == 5 and len(page1["items"]) == 2 and len(page3["items"]) == 1
    assert {i["id"] for i in page1["items"]} <= {m["id"] for m in made}
