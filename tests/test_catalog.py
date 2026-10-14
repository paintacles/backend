"""Catalog API: vertical slice through HTTP, incl. envelope shapes.

Writes need the admin role; reads are role-aware (admins see the full
product, everyone else the storefront view).
"""

import uuid


async def _product(client, admin, slug=None):
    slug = slug or f"p-{uuid.uuid4().hex[:8]}"
    r = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": slug,
            "title": "Tee",
            "variants": [{"sku": f"S-{slug}", "title": "M", "price_minor": 2500, "position": 0}],
        },
        headers=admin,
    )
    assert r.status_code == 201, r.text[:200]
    return r.json()


async def test_create_get_publish(client, admin_headers):
    created = await _product(client, admin_headers, "envelope-tee")
    assert created["status"] == "draft"
    assert created["variants"][0]["price_minor"] == 2500

    r = await client.get("/api/v1/catalog/products/slug/envelope-tee")
    assert r.status_code == 200 and r.json()["id"] == created["id"]
    assert "metafields" not in r.json()  # public view leaks nothing internal

    r = await client.get("/api/v1/catalog/products/slug/envelope-tee", headers=admin_headers)
    assert r.status_code == 200 and "metafields" in r.json()  # admin sees all

    r = await client.post(
        f"/api/v1/catalog/products/{created['id']}/publish", headers=admin_headers
    )
    assert r.status_code == 200 and r.json()["status"] == "active"

    r = await client.post(
        f"/api/v1/catalog/products/{created['id']}/publish", headers=admin_headers
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "illegal_transition"


async def test_writes_need_admin(client, admin_headers):
    r = await client.post("/api/v1/catalog/products", json={"slug": "x", "title": "X"})
    assert r.status_code == 401
    r = await client.post(
        "/api/v1/catalog/products", json={"slug": "x", "title": "X"}, headers=admin_headers
    )
    assert r.status_code == 201


async def test_slug_conflict_envelope(client, admin_headers):
    await _product(client, admin_headers, "dup-slug")
    r = await client.post(
        "/api/v1/catalog/products",
        json={"slug": "dup-slug", "title": "Other", "variants": []},
        headers=admin_headers,
    )
    assert r.status_code == 409
    assert set(r.json()) == {"error"} and r.json()["error"]["code"] == "slug_conflict"


async def test_list_paginates(client, admin_headers):
    await _product(client, admin_headers)
    r = await client.get("/api/v1/catalog/products?page=1&page_size=1")
    body = r.json()
    assert r.status_code == 200
    assert set(body) == {"items", "total", "page", "page_size", "pages"}
    assert len(body["items"]) == 1 and body["total"] >= 1
