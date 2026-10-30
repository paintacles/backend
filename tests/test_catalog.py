"""Catalog API: vertical slice through HTTP, incl. envelope shapes.

Writes need the admin role; reads are role-aware (admins see every product in
full, everyone else only active products in the storefront view).
"""

import uuid

from tests.support import map_variant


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

    # A draft does not exist for the public: same 404 as an unknown product.
    h = created["handle"]
    r = await client.get(f"/api/v1/catalog/products/handle/{h}")
    assert r.status_code == 404 and r.json()["error"]["code"] == "product_not_found"
    r = await client.get(f"/api/v1/catalog/products/{created['id']}")
    assert r.status_code == 404

    r = await client.get(f"/api/v1/catalog/products/handle/{h}", headers=admin_headers)
    assert r.status_code == 200 and "metafields" in r.json()  # admin sees all

    await map_variant(client, admin_headers, created["variants"][0]["id"])
    r = await client.post(
        f"/api/v1/catalog/products/{created['id']}/publish", headers=admin_headers
    )
    assert r.status_code == 200 and r.json()["status"] == "active"

    r = await client.get(f"/api/v1/catalog/products/handle/{h}")
    assert r.status_code == 200 and r.json()["id"] == created["id"]
    assert "metafields" not in r.json()  # public view leaks nothing internal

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


async def test_two_products_can_share_a_slug(client, admin_headers):
    first = await _product(client, admin_headers, "dup-slug")
    r = await client.post(
        "/api/v1/catalog/products",
        json={"slug": "dup-slug", "title": "Other", "variants": []},
        headers=admin_headers,
    )
    assert r.status_code == 201
    second = r.json()
    assert second["slug"] == first["slug"] and second["uid"] != first["uid"]
    assert second["handle"] == f"dup-slug-{second['uid']}"


async def test_list_paginates(client, admin_headers):
    product = await _product(client, admin_headers)
    await map_variant(client, admin_headers, product["variants"][0]["id"])
    await client.post(f"/api/v1/catalog/products/{product['id']}/publish", headers=admin_headers)
    r = await client.get("/api/v1/catalog/products?page=1&page_size=1")
    body = r.json()
    assert r.status_code == 200
    assert set(body) == {"items", "total", "page", "page_size", "pages"}
    assert len(body["items"]) == 1 and body["total"] >= 1


async def test_bulk_publish_products(client, admin_headers):
    p1 = await _product(client, admin_headers, "bulk-1")
    p2 = await _product(client, admin_headers, "bulk-2")
    p3 = await _product(client, admin_headers, "bulk-unsellable")

    # Map variants for p1 and p2 so they are sellable; leave p3 unmapped
    await map_variant(client, admin_headers, p1["variants"][0]["id"])
    await map_variant(client, admin_headers, p2["variants"][0]["id"])

    # Dry run
    res = await client.post(
        "/api/v1/catalog/products/bulk-publish",
        json={"product_ids": [p1["id"], p2["id"], p3["id"]], "dry_run": True},
        headers=admin_headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["dry_run"] is True
    assert data["published"] == 2
    assert len(data["skipped"]) == 1
    assert data["skipped"][0]["id"] == p3["id"]

    # Products should still be draft after dry run
    r1 = await client.get(f"/api/v1/catalog/products/handle/{p1['handle']}", headers=admin_headers)
    assert r1.json()["status"] == "draft"

    # Live run
    res = await client.post(
        "/api/v1/catalog/products/bulk-publish",
        json={"product_ids": [p1["id"], p2["id"], p3["id"]]},
        headers=admin_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["dry_run"] is False
    assert data["published"] == 2
    assert len(data["skipped"]) == 1
    assert data["skipped"][0]["id"] == p3["id"]

    # Test missing/unknown product IDs and non-draft product in product_ids
    unknown_id = str(uuid.uuid4())
    res_edge = await client.post(
        "/api/v1/catalog/products/bulk-publish",
        json={"product_ids": [unknown_id, p1["id"]]},
        headers=admin_headers,
    )
    assert res_edge.status_code == 200
    edge_data = res_edge.json()
    assert edge_data["published"] == 0
    assert len(edge_data["skipped"]) == 2
    reasons_by_id = {s["id"]: s["reasons"] for s in edge_data["skipped"]}
    assert "product not found" in reasons_by_id[unknown_id]
    assert any("not in draft status" in r for r in reasons_by_id[p1["id"]])

    # Test omitting product_ids publishes all remaining drafts
    # p3 is still draft and unsellable; create p4 which is sellable
    p4 = await _product(client, admin_headers, "bulk-4")
    await map_variant(client, admin_headers, p4["variants"][0]["id"])

    res_all = await client.post(
        "/api/v1/catalog/products/bulk-publish",
        json={},
        headers=admin_headers,
    )
    assert res_all.status_code == 200
    all_data = res_all.json()
    assert all_data["published"] >= 1
    # p4 was published, p3 was skipped
    assert any(s["id"] == p3["id"] for s in all_data["skipped"])
    r4 = await client.get(f"/api/v1/catalog/products/handle/{p4['handle']}")
    assert r4.status_code == 200
