"""Checkout accepts only supported currencies (USD, EUR, GBP, NGN): rejected before any write, with the error envelope."""

import uuid


async def test_checkout_rejects_non_usd(client, customer_headers):
    r = await client.post(
        "/api/v1/orders/checkout",
        headers={**customer_headers, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "cart_id": str(uuid.uuid4()),
            "address_id": str(uuid.uuid4()),
            "currency": "JPY",
            "expected_total_minor": 0,
        },
    )
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "unsupported_currency"
    assert err["field"] == "currency"


async def test_checkout_usd_passes_currency_gate(client, customer_headers):
    r = await client.post(
        "/api/v1/orders/checkout",
        headers={**customer_headers, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "cart_id": str(uuid.uuid4()),
            "address_id": str(uuid.uuid4()),
            "currency": "USD",
            "expected_total_minor": 0,
        },
    )
    assert r.status_code == 404  # gate passed; random cart does not exist
    assert r.json()["error"]["code"] == "cart_not_found"
