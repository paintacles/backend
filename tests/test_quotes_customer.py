"""Customer quotes tests: personalisation and bulk order inquiries."""

from datetime import date, timedelta

import pytest

from tests.category_support import make_category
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


CUSTOM = {
    "custom_design": True,
    "quantity": 40,
    "destination_country": "US",
    "breakdown_notes": "A reunion tee with our family crest and the year 2027.",
}


@pytest.mark.asyncio
async def test_customer_can_ask_for_a_design_that_is_not_in_the_catalog(client, admin_headers, db):
    mugs = await make_category(db, "Mugs", ["mug"])
    h, _ = await shopper(client)

    r = await client.post(f"{Q}/bulk", json={**CUSTOM, "product_kind": mugs.handle}, headers=h)

    assert r.status_code == 201, r.text
    data = r.json()
    assert data["custom_design"] is True
    assert data["product_kind"] == mugs.handle
    assert data["product"]["id"] is None
    # The title names the category, never the random part of its handle.
    assert data["product"]["title"] == "Custom design (Mugs)"
    assert data["status"] == "pending"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["blankets-zzzzzz", "not-a-category"])
async def test_a_kind_that_names_no_category_is_dropped_not_refused(client, admin_headers, kind):
    h, _ = await shopper(client)

    r = await client.post(f"{Q}/bulk", json={**CUSTOM, "product_kind": kind}, headers=h)

    assert r.status_code == 201, r.text
    assert r.json()["product_kind"] is None
    assert r.json()["product"]["title"] == "Custom design"


@pytest.mark.asyncio
async def test_a_hidden_category_is_not_kept_as_a_kind(client, admin_headers, db):
    hidden = await make_category(db, "Secret", [], visible=False)
    h, _ = await shopper(client)

    r = await client.post(f"{Q}/bulk", json={**CUSTOM, "product_kind": hidden.handle}, headers=h)

    assert r.status_code == 201, r.text
    assert r.json()["product_kind"] is None


@pytest.mark.asyncio
async def test_a_custom_request_needs_no_kind(client, admin_headers):
    h, _ = await shopper(client)

    r = await client.post(f"{Q}/bulk", json=CUSTOM, headers=h)

    assert r.status_code == 201, r.text
    assert r.json()["product_kind"] is None


@pytest.mark.asyncio
async def test_a_request_is_a_product_or_a_custom_design_never_both_or_neither(
    client, admin_headers
):
    pid, _ = await _product(client, admin_headers)
    h, _ = await shopper(client)

    both = await client.post(f"{Q}/bulk", json={**CUSTOM, "product_id": pid}, headers=h)
    neither = await client.post(
        f"{Q}/bulk",
        json={"quantity": 40, "destination_country": "US", "breakdown_notes": "10 Small, 30 Large"},
        headers=h,
    )

    for r in (both, neither):
        assert r.status_code == 422, r.text
        assert "choose_product_or_custom" in r.text


@pytest.mark.asyncio
async def test_a_custom_request_must_describe_the_design(client, admin_headers):
    h, _ = await shopper(client)

    r = await client.post(
        f"{Q}/bulk", json={**CUSTOM, "breakdown_notes": "Something nice"}, headers=h
    )

    assert r.status_code == 422
    assert "custom_notes_too_short" in r.text


@pytest.mark.asyncio
async def test_a_product_kind_goes_only_with_a_custom_request(client, admin_headers):
    pid, _ = await _product(client, admin_headers)
    h, _ = await shopper(client)

    r = await client.post(
        f"{Q}/bulk",
        json={
            "product_id": pid,
            "product_kind": "mugs",
            "quantity": 30,
            "destination_country": "US",
            "breakdown_notes": "All in navy.",
        },
        headers=h,
    )

    assert r.status_code == 422
    assert "kind_needs_custom" in r.text


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["Mugs", "mugs and more", "../etc", "", "x" * 101])
async def test_a_product_kind_must_look_like_a_category_handle(client, admin_headers, kind):
    h, _ = await shopper(client)

    r = await client.post(f"{Q}/bulk", json={**CUSTOM, "product_kind": kind}, headers=h)

    assert r.status_code == 422, r.text


@pytest.mark.asyncio
async def test_open_custom_requests_are_capped_and_a_catalog_request_is_not_blocked(
    client, admin_headers
):
    pid, _ = await _product(client, admin_headers)
    h, _ = await shopper(client)

    for _n in range(3):
        assert (await client.post(f"{Q}/bulk", json=CUSTOM, headers=h)).status_code == 201

    fourth = await client.post(f"{Q}/bulk", json=CUSTOM, headers=h)
    assert fourth.status_code == 409
    assert fourth.json()["error"]["code"] == "custom_request_limit"
    assert fourth.json()["error"]["meta"] == {"limit": 3}

    catalog = await client.post(
        f"{Q}/bulk",
        json={
            "product_id": pid,
            "quantity": 30,
            "destination_country": "US",
            "breakdown_notes": "All in navy.",
        },
        headers=h,
    )
    assert catalog.status_code == 201, catalog.text


@pytest.mark.asyncio
async def test_a_custom_request_is_listed_for_the_customer(client, admin_headers, db):
    mugs = await make_category(db, "Mugs", ["mug"])
    h, _ = await shopper(client)
    await client.post(f"{Q}/bulk", json={**CUSTOM, "product_kind": mugs.handle}, headers=h)

    r = await client.get(f"{Q}/me", headers=h)

    (quote,) = r.json()["bulk"]
    assert quote["custom_design"] is True and quote["product_kind"] == mugs.handle
