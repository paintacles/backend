"""Catalog API: vertical slice through HTTP, incl. envelope shapes."""

import uuid


async def _product(client, slug=None):
    slug = slug or f"p-{uuid.uuid4().hex[:8]}"
    r = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": slug,
            "title": "Tee",
            "variants": [{"sku": f"S-{slug}", "title": "M", "price_minor": 2500, "position": 0}],
        },
    )
    assert r.status_code == 201, r.text[:200]
    return r.json()


async def test_create_get_publish(client):
    created = await _product(client, "envelope-tee")
    assert created["status"] == "draft"
    assert created["variants"][0]["price_minor"] == 2500

    r = await client.get("/api/v1/catalog/products/slug/envelope-tee")
    assert r.status_code == 200 and r.json()["id"] == created["id"]

    r = await client.post(f"/api/v1/catalog/products/{created['id']}/publish")
    assert r.status_code == 200 and r.json()["status"] == "active"

    r = await client.post(f"/api/v1/catalog/products/{created['id']}/publish")
    assert r.status_code == 409 and r.json()["error"]["code"] == "illegal_transition"


async def test_slug_conflict_envelope(client):
    await _product(client, "dup-slug")
    r = await client.post(
        "/api/v1/catalog/products",
        json={"slug": "dup-slug", "title": "Other", "variants": []},
    )
    assert r.status_code == 409
    assert set(r.json()) == {"error"} and r.json()["error"]["code"] == "slug_conflict"


async def test_list_paginates(client):
    await _product(client)
    r = await client.get("/api/v1/catalog/products?page=1&page_size=1")
    body = r.json()
    assert r.status_code == 200
    assert set(body) == {"items", "total", "page", "page_size", "pages"}
    assert len(body["items"]) == 1 and body["total"] >= 1
