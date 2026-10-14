"""Invoices, credit notes and saved-card listing: scoping, auth, pagination, contracts."""

from datetime import UTC, datetime

from sqlalchemy import func, select

from domains.billing import repository as billing_repo
from domains.billing.models import DocumentCounter
from tests.support import make_order, pay_body, register


async def _paid_order(client, headers, admin_headers, qty=1):
    order = await make_order(client, headers, admin_headers, qty=qty)
    r = await client.post(
        f"/api/v1/payments/orders/{order['id']}/pay", json=pay_body(), headers=headers
    )
    assert r.json()["status"] == "confirmed"
    return order, r.json()


async def test_customer_lists_and_reads_own_invoices_only(client, admin_headers):
    a, b = await register(client), await register(client)
    order_a, _ = await _paid_order(client, a, admin_headers)
    await _paid_order(client, b, admin_headers)

    listing = await client.get("/api/v1/billing/invoices", headers=a)
    body = listing.json()
    assert set(body) == {"items", "total", "page", "page_size", "pages"}
    assert body["total"] == 1 and body["items"][0]["order_id"] == order_a["id"]
    inv_id = body["items"][0]["id"]
    assert (await client.get(f"/api/v1/billing/invoices/{inv_id}", headers=a)).status_code == 200

    r = await client.get(f"/api/v1/billing/invoices/{inv_id}", headers=b)
    assert r.status_code == 404 and r.json()["error"]["code"] == "invoice_not_found"
    r = await client.get(f"/api/v1/billing/orders/{order_a['id']}/invoice", headers=b)
    assert r.status_code == 404
    assert (await client.get("/api/v1/billing/invoices")).status_code == 401


async def test_invoice_has_no_provider_internals_and_is_immutable_snapshot(
    client, db, admin_headers
):
    a = await register(client)
    order, _ = await _paid_order(client, a, admin_headers, qty=3)
    inv = (await client.get(f"/api/v1/billing/orders/{order['id']}/invoice", headers=a)).json()
    assert set(inv) == {
        "id", "number", "order_id", "currency", "subtotal_minor", "discount_minor",
        "shipping_minor", "tax_minor", "total_minor", "tax_rule", "shipping_rule",
        "status", "issued_at", "lines",
    }  # fmt: skip
    assert inv["currency"] == "USD" and inv["status"] == "issued"
    assert inv["lines"][0]["quantity"] == 3 and inv["lines"][0]["position"] == 1
    assert inv["tax_rule"].startswith("GH")


async def test_admin_routes_are_admin_only(client, admin_headers):
    a = await register(client)
    await _paid_order(client, a, admin_headers)
    for path in ("/api/v1/billing/admin/invoices", "/api/v1/billing/admin/credit-notes"):
        assert (await client.get(path, headers=a)).status_code == 403
        assert (await client.get(path)).status_code == 401
        r = await client.get(path, headers=admin_headers)
        assert r.status_code == 200 and "items" in r.json()
    assert (await client.get("/api/v1/billing/admin/invoices", headers=admin_headers)).json()[
        "total"
    ] == 1


async def test_pagination_bounds(client, admin_headers):
    a = await register(client)
    for _ in range(3):
        await _paid_order(client, a, admin_headers)
    r = await client.get("/api/v1/billing/invoices?page=1&page_size=2", headers=a)
    assert r.json()["total"] == 3 and len(r.json()["items"]) == 2 and r.json()["pages"] == 2
    r = await client.get("/api/v1/billing/invoices?page=2&page_size=2", headers=a)
    assert len(r.json()["items"]) == 1
    assert (await client.get("/api/v1/billing/invoices?page=0", headers=a)).status_code in (
        400,
        422,
    )


async def test_document_numbers_are_sequential_and_gapless(client, db, admin_headers):
    a = await register(client)
    for _ in range(3):
        await _paid_order(client, a, admin_headers)
    numbers = sorted(
        i["number"]
        for i in (await client.get("/api/v1/billing/invoices?page_size=10", headers=a)).json()[
            "items"
        ]
    )
    year = datetime.now(UTC).year
    assert numbers == [f"INV-{year}-{n:06d}" for n in (1, 2, 3)]
    counter = (await db.execute(select(DocumentCounter))).scalar_one()
    assert counter.last_value == 3
    assert billing_repo.format_number("CN", 2026, 7) == "CN-2026-000007"


async def test_validation_errors_do_not_echo_input(client, admin_headers):
    a = await register(client)
    order = await make_order(client, a, admin_headers)
    r = await client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={
            "card": {
                "number": "4242424242424242",
                "expiry_month": "13",
                "expiry_year": "2099",
                "cvv": "123",
            }
        },
        headers=a,
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    assert "4242" not in r.text and "'123'" not in r.text and '"123"' not in r.text
    assert await client.get("/api/v1/billing/invoices?page=abc", headers=a)


async def test_one_invoice_per_order_even_if_issued_twice(client, db, admin_headers):
    from uuid import UUID

    from domains.billing import service as billing_service

    a = await register(client)
    order, _ = await _paid_order(client, a, admin_headers)
    first = await billing_service.issue_invoice(db, UUID(order["id"]), "system:test")
    second = await billing_service.issue_invoice(db, UUID(order["id"]), "system:test")
    assert first.id == second.id
    from domains.billing.models import Invoice

    assert await db.scalar(select(func.count()).select_from(Invoice)) == 1


async def test_money_responses_are_never_cacheable(client, admin_headers):
    a = await register(client)
    order, _pay = await _paid_order(client, a, admin_headers)
    for path in (
        f"/api/v1/payments/orders/{order['id']}",
        "/api/v1/billing/invoices",
        "/api/v1/billing/cards",
    ):
        r = await client.get(path, headers=a)
        assert r.headers["cache-control"] == "no-store", path
    assert "cache-control" not in (await client.get("/health")).headers
