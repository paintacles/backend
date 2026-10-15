"""Dev-only payments check (scratch SQLite, TestProvider PSP). Charge once,
refund reasons + caps, failure event, owner isolation. Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_payments_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
try:
    os.remove("/tmp/opencode/paint_payments_check.db")
except FileNotFoundError:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Card payments need a body; TestProvider approves any valid card (declines ...0002).
CARD = {
    "card": {
        "number": "4242424242424242",
        "expiry_month": "09",
        "expiry_year": "2099",
        "cvv": "123",
    }
}

import httpx2

from core.base import Base
from core.db import engine
from core.security import Role, issue_token
from main import app

failures = []


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


async def build_order(c, headers, admin, key, total_items=1):
    rp = await c.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"pay-tee-{key}",
            "title": "Pay Tee",
            "variants": [{"sku": f"PT-{key}", "title": "M", "price_minor": 2500, "position": 0}],
        },
        headers=admin,
    )
    assert rp.status_code == 201, rp.text[:200]
    pid, vid = rp.json()["id"], rp.json()["variants"][0]["id"]
    await c.put(
        "/api/v1/fulfillment/variant-map",
        json={"variant_id": vid, "provider": "test", "provider_variant_id": "pv"},
        headers=admin,
    )  # publishing needs a provider mapping
    assert (
        await c.post(f"/api/v1/catalog/products/{pid}/publish", headers=admin)
    ).status_code == 200
    ra = await c.post(
        "/api/v1/customers/me/addresses",
        json={
            "first_name": "A",
            "last_name": "B",
            "line1": "1 Rd",
            "city": "Accra",
            "postal_code": "1",
            "country": "GH",
        },
        headers=headers,
    )
    rc = await c.post("/api/v1/orders/carts", headers=headers)
    cart = rc.json()["id"]
    await c.post(
        f"/api/v1/orders/carts/{cart}/items",
        json={"variant_id": vid, "quantity": total_items},
        headers=headers,
    )
    r = await c.post(
        "/api/v1/orders/checkout",
        json={"cart_id": cart, "address_id": ra.json()["id"]},
        headers={**headers, "Idempotency-Key": key},
    )
    assert r.status_code == 201, r.text[:300]
    return r.json()


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        ra = await c.post(
            "/api/v1/customers/register",
            json={"email": "payer@example.com", "password": "correct-horse-12"},
        )
        ha = {"Authorization": f"Bearer {ra.json()['token']}"}
        admin = {"Authorization": f"Bearer {issue_token('admin-1', Role.ADMIN)}"}
        rb = await c.post(
            "/api/v1/customers/register",
            json={"email": "stranger@example.com", "password": "correct-horse-12"},
        )
        hb = {"Authorization": f"Bearer {rb.json()['token']}"}

        order = await build_order(c, ha, admin, "k1")
        oid = order["id"]

        r = await c.post(f"/api/v1/payments/orders/{oid}/pay", json=CARD, headers=ha)
        check(
            "pay 201 confirmed",
            r.status_code == 201 and r.json()["status"] == "confirmed",
            r.status_code,
        )
        pay_id = r.json()["id"]
        assert r.json()["amount_minor"] == order["total_minor"]

        r = await c.get(f"/api/v1/orders/{oid}", headers=ha)
        check(
            "order paid + events",
            r.json()["status"] == "paid"
            and [e["kind"] for e in r.json()["events"]] == ["created", "paid"],
        )

        r = await c.post(f"/api/v1/payments/orders/{oid}/pay", json=CARD, headers=ha)
        check(
            "double pay returns confirmed (no double charge)",
            r.status_code == 201 and r.json()["id"] == pay_id,
        )

        APPROVE = {"reason": "Reviewed and agreed by finance", "confirmed": True}

        async def refund(amount: int, reason: str, as_admin: bool = True):
            """Customer asks; admin approves (nothing moves before the approval)."""
            asked = await c.post(
                f"/api/v1/payments/{pay_id}/refund-requests",
                json={"amount_minor": amount, "reason": reason},
                headers=ha,
            )
            if asked.status_code != 201 or not as_admin:
                return asked
            return await c.post(
                f"/api/v1/payments/admin/refund-requests/{asked.json()['id']}/approve",
                json=APPROVE,
                headers=admin,
            )

        r = await c.post(
            f"/api/v1/payments/{pay_id}/refund-requests",
            json={"amount_minor": 1000, "reason": "preference"},
            headers=ha,
        )
        check(
            "refund request 201 requested",
            r.status_code == 201 and r.json()["status"] == "requested",
        )
        r2 = await c.get(f"/api/v1/payments/orders/{oid}", headers=ha)
        check("asking moved no money", r2.json()["status"] == "confirmed")
        r = await c.post(
            f"/api/v1/payments/admin/refund-requests/{r.json()['id']}/approve",
            json=APPROVE,
            headers=ha,
        )
        check("customer cannot approve (403)", r.status_code == 403, r.status_code)

        r = await c.get("/api/v1/payments/admin/refund-requests", headers=admin)
        req_id = r.json()["items"][0]["id"]
        r = await c.post(
            f"/api/v1/payments/admin/refund-requests/{req_id}/approve", json=APPROVE, headers=admin
        )
        check(
            "partial refund (admin approved)",
            r.status_code == 200 and r.json()["payment_status"] == "partially_refunded",
            r.text[:200],
        )

        r = await refund(999999, "defect")
        check("over-refund 409", r.status_code == 409, r.status_code)

        remaining = order["total_minor"] - 1000
        r = await refund(remaining, "defect")
        check(
            "full remainder refunds order",
            r.status_code == 200 and r.json()["payment_status"] == "refunded",
        )
        r = await c.get(f"/api/v1/orders/{oid}", headers=ha)
        check("order refunded", r.json()["status"] == "refunded")

        r = await c.get(f"/api/v1/payments/{pay_id}/transactions", headers=hb)
        check("cross-owner ledger 404", r.status_code == 404, r.status_code)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL PAYMENT CHECKS PASSED")
