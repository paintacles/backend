"""Customer quotes tests: personalisation and bulk order inquiries."""

from datetime import date, timedelta

import pytest

from tests.rewards_support import customer
from tests.test_cart_quote_checkout import _product

Q = "/api/v1/quotes"


async def shopper(client):
    headers, cid, _ = await customer(client, marketing=False)
    return headers, cid


@pytest.mark.asyncio
async def test_customer_can_request_personalisation(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)

    r = await client.post(
        f"{Q}/personalisation",
        json={
            "variant_id": vid,
            "category": "text_or_graphic",
            "note": "Ada, born 2019. Center chest print.",
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["status"] == "pending"
    assert data["category"] == "text_or_graphic"
    assert data["note"] == "Ada, born 2019. Center chest print."
    assert data["variant"]["id"] == vid
    assert data["variant"]["sku"] is not None
    assert data["variant"]["title"] is not None
    assert data["variant"]["currency"] == "USD"
    assert data["variant"]["product_id"] is not None


@pytest.mark.asyncio
async def test_personalisation_input_boundaries(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)

    # Note too short (< 3 chars)
    r = await client.post(
        f"{Q}/personalisation",
        json={"variant_id": vid, "category": "text_or_graphic", "note": "hi"},
        headers=h,
    )
    assert r.status_code == 422

    # Note too long (> 300 chars)
    r = await client.post(
        f"{Q}/personalisation",
        json={"variant_id": vid, "category": "text_or_graphic", "note": "x" * 301},
        headers=h,
    )
    assert r.status_code == 422

    # Invalid category
    r = await client.post(
        f"{Q}/personalisation",
        json={"variant_id": vid, "category": "laser_engraving", "note": "valid note"},
        headers=h,
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_personalisation_unauthenticated_fails_closed(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    r = await client.post(
        f"{Q}/personalisation",
        json={"variant_id": vid, "category": "text_or_graphic", "note": "Ada, born 2019."},
    )
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_customer_can_request_bulk_quote(client, admin_headers):
    pid, _ = await _product(client, admin_headers)
    h, _ = await shopper(client)

    target_date = str(date.today() + timedelta(days=20))
    r = await client.post(
        f"{Q}/bulk",
        json={
            "product_id": pid,
            "quantity": 50,
            "target_delivery_date": target_date,
            "destination_country": "US",
            "breakdown_notes": "10 Small, 20 Medium, 20 Large.",
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["status"] == "pending"
    assert data["quantity"] == 50
    assert data["destination_country"] == "US"
    assert data["product"]["id"] == pid


@pytest.mark.asyncio
async def test_bulk_quote_quantity_threshold(client, admin_headers):
    pid, _ = await _product(client, admin_headers)
    h, _ = await shopper(client)

    # Quantity < 20 must be rejected
    r = await client.post(
        f"{Q}/bulk",
        json={
            "product_id": pid,
            "quantity": 19,
            "destination_country": "US",
            "breakdown_notes": "19 Small shirts.",
        },
        headers=h,
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_bulk_quote_target_date_too_soon(client, admin_headers):
    pid, _ = await _product(client, admin_headers)
    h, _ = await shopper(client)

    # Target delivery date within 5 days (< 7)
    soon_date = str(date.today() + timedelta(days=3))
    r = await client.post(
        f"{Q}/bulk",
        json={
            "product_id": pid,
            "quantity": 30,
            "target_delivery_date": soon_date,
            "destination_country": "GB",
            "breakdown_notes": "Rush order needed quickly.",
        },
        headers=h,
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "delivery_date_too_soon"


@pytest.mark.asyncio
async def test_quote_preserves_usd_for_non_usd_shopper(client, admin_headers):
    pid, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)
    # Set customer preference to EUR
    pref_res = await client.patch(
        "/api/v1/customers/me/preferences", json={"preferred_currency": "EUR"}, headers=h
    )
    assert pref_res.status_code == 200

    r = await client.post(
        f"{Q}/personalisation",
        json={"variant_id": vid, "category": "text_or_graphic", "note": "Ada 2019"},
        headers=h,
    )
    assert r.status_code == 201
    assert r.json()["variant"]["currency"] == "USD"
    assert r.json()["variant"]["product_id"] == pid


@pytest.mark.asyncio
async def test_bulk_quote_country_validation(client, admin_headers):
    pid, _ = await _product(client, admin_headers)
    h, _ = await shopper(client)

    r = await client.post(
        f"{Q}/bulk",
        json={
            "product_id": pid,
            "quantity": 25,
            "destination_country": "ZZ",
            "breakdown_notes": "25 Hoodies",
        },
        headers=h,
    )
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error"


@pytest.mark.asyncio
async def test_customer_can_view_own_quotes(client, admin_headers):
    pid, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)

    await client.post(
        f"{Q}/personalisation",
        json={
            "variant_id": vid,
            "category": "specific_color",
            "note": "Want heather forest green.",
        },
        headers=h,
    )
    await client.post(
        f"{Q}/bulk",
        json={
            "product_id": pid,
            "quantity": 25,
            "destination_country": "CA",
            "breakdown_notes": "25 Large.",
        },
        headers=h,
    )

    r = await client.get(f"{Q}/me", headers=h)
    assert r.status_code == 200
    data = r.json()
    assert len(data["personalisation"]) == 1
    assert len(data["bulk"]) == 1
    assert data["personalisation"][0]["category"] == "specific_color"
    assert data["bulk"][0]["quantity"] == 25
