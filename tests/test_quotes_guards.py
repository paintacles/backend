"""Service and integrity guard tests for quotes."""

import uuid

import pytest

from tests.rewards_support import customer
from tests.test_cart_quote_checkout import _product

Q = "/api/v1/quotes"


async def shopper(client):
    headers, cid, _ = await customer(client, marketing=False)
    return headers, cid


@pytest.mark.asyncio
async def test_duplicate_pending_personalisation_rejected(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)

    payload = {
        "variant_id": vid,
        "category": "text_or_graphic",
        "note": "Ada 2019",
    }
    r1 = await client.post(f"{Q}/personalisation", json=payload, headers=h)
    assert r1.status_code == 201

    r2 = await client.post(f"{Q}/personalisation", json=payload, headers=h)
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "duplicate_pending_request"


@pytest.mark.asyncio
async def test_duplicate_pending_bulk_rejected(client, admin_headers):
    pid, _ = await _product(client, admin_headers)
    h, _ = await shopper(client)

    payload = {
        "product_id": pid,
        "quantity": 25,
        "destination_country": "US",
        "breakdown_notes": "25 Navy Hoodies",
    }
    r1 = await client.post(f"{Q}/bulk", json=payload, headers=h)
    assert r1.status_code == 201

    r2 = await client.post(f"{Q}/bulk", json=payload, headers=h)
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "duplicate_pending_request"


@pytest.mark.asyncio
async def test_personalisation_quote_for_inactive_product_rejected(client, admin_headers):
    h, _ = await shopper(client)

    # Create a draft product (not active)
    draft_res = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"draft-prod-{uuid.uuid4().hex[:6]}",
            "title": "Draft Hoodie",
            "variants": [{"sku": f"DF-{uuid.uuid4().hex[:6]}", "title": "M", "price_minor": 1500}],
        },
        headers=admin_headers,
    )
    assert draft_res.status_code == 201
    draft_vid = draft_res.json()["variants"][0]["id"]

    r = await client.post(
        f"{Q}/personalisation",
        json={"variant_id": draft_vid, "category": "text_or_graphic", "note": "Ada 2019"},
        headers=h,
    )
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "variant_not_found"


@pytest.mark.asyncio
async def test_bulk_quote_for_inactive_product_rejected(client, admin_headers):
    h, _ = await shopper(client)

    draft_res = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"draft-bulk-{uuid.uuid4().hex[:6]}",
            "title": "Draft Bulk Product",
            "variants": [
                {"sku": f"DFB-{uuid.uuid4().hex[:6]}", "title": "OneSize", "price_minor": 1200}
            ],
        },
        headers=admin_headers,
    )
    assert draft_res.status_code == 201
    draft_pid = draft_res.json()["id"]

    r = await client.post(
        f"{Q}/bulk",
        json={
            "product_id": draft_pid,
            "quantity": 30,
            "destination_country": "US",
            "breakdown_notes": "30 units",
        },
        headers=h,
    )
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "product_not_found"


@pytest.mark.asyncio
async def test_different_customers_can_quote_same_variant(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h1, _ = await shopper(client)
    h2, _ = await shopper(client)

    payload = {"variant_id": vid, "category": "text_or_graphic", "note": "Personal text"}
    r1 = await client.post(f"{Q}/personalisation", json=payload, headers=h1)
    r2 = await client.post(f"{Q}/personalisation", json=payload, headers=h2)
    assert r1.status_code == 201
    assert r2.status_code == 201
