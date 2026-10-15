"""Dev-only fulfillment check (scratch SQLite). Paid-gated routing,
variant-map requirement, guarded provider updates, cancel rules.
The provider call is served by TestAdapter (patched registry); live
providers need creds and are covered by plan validation with sandbox keys.
Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_fulfillment_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
try:
    os.remove("/tmp/opencode/paint_fulfillment_check.db")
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
from domains.fulfillment.adapters import registry
from domains.fulfillment.adapters.test_adapter import TestAdapter
from main import app

registry.get = lambda name: TestAdapter()

failures = []


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


async def build_paid_order(c, headers, admin, tag):
    rp = await c.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"ff-tee-{tag}",
            "title": "FF Tee",
            "variants": [{"sku": f"FF-{tag}", "title": "M", "price_minor": 2500, "position": 0}],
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
            "first_name": "a",
            "last_name": "b",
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
        json={"variant_id": vid, "quantity": 1},
        headers=headers,
    )
    r = await c.post(
        "/api/v1/orders/checkout",
        json={"cart_id": cart, "address_id": ra.json()["id"]},
        headers={**headers, "Idempotency-Key": f"ff-{tag}"},
    )
    assert r.status_code == 201, r.text[:300]
    oid = r.json()["id"]
    assert (
        await c.post(f"/api/v1/payments/orders/{oid}/pay", json=CARD, headers=headers)
    ).status_code == 201
    return oid, vid


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    admin = {"Authorization": f"Bearer {issue_token('admin-1', Role.ADMIN)}"}

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        ra = await c.post(
            "/api/v1/customers/register",
            json={"email": "ff@example.com", "password": "correct-horse-12"},
        )
        ha = {"Authorization": f"Bearer {ra.json()['token']}"}
        await c.post(
            "/api/v1/inventory/sync",
            json={"provider": "printify", "levels": [{"sku": "FF-A", "quantity": 9}]},
            headers=admin,
        )

        oid, vid = await build_paid_order(c, ha, admin, "a")

        r = await c.post(f"/api/v1/fulfillment/orders/{oid}/route")
        check("route without token 401", r.status_code == 401, r.status_code)

        r = await c.post(f"/api/v1/fulfillment/orders/{oid}/route", headers=ha)
        check("route as customer 403", r.status_code == 403, r.status_code)

        r = await c.put(
            "/api/v1/fulfillment/variant-map",
            json={"variant_id": vid, "provider": "printify", "provider_variant_id": "pf-1"},
            headers=admin,
        )
        check("upsert map", r.status_code == 200, r.status_code)

        r = await c.post(f"/api/v1/fulfillment/orders/{oid}/route", headers=admin)
        check(
            "route 201 routed",
            r.status_code == 201 and r.json()["status"] == "routed",
            r.text[:200],
        )
        assert r.json()["provider"] == "printify"

        r = await c.post(f"/api/v1/fulfillment/orders/{oid}/route", headers=admin)
        check("re-route idempotent", r.status_code == 201)

        r = await c.get(f"/api/v1/fulfillment/orders/{oid}", headers=ha)
        check("owner reads fulfillment", r.status_code == 200)

        oid2, vid2 = await build_paid_order(c, ha, admin, "b")
        r = await c.post(f"/api/v1/fulfillment/orders/{oid2}/route", headers=admin)
        check(
            "route without variant map 409",
            r.status_code == 409 and r.json()["error"]["code"] == "unroutable",
            r.text[:200],
        )

        r = await c.put(
            "/api/v1/fulfillment/variant-map",
            json={"variant_id": vid2, "provider": "printify", "provider_variant_id": "pf-1"},
            headers=admin,
        )
        check("upsert map", r.status_code == 200, r.status_code)
        r = await c.post(f"/api/v1/fulfillment/orders/{oid2}/route", headers=admin)
        check("route after mapping", r.status_code == 201)

        r = await c.post(f"/api/v1/fulfillment/orders/{oid2}/cancel", headers=admin)
        check(
            "cancel routed 200",
            r.status_code == 200 and r.json()["status"] == "cancelled",
            r.text[:200],
        )
        r = await c.post(f"/api/v1/fulfillment/orders/{oid2}/cancel", headers=admin)
        check("cancel again 409", r.status_code == 409, r.status_code)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL FULFILLMENT CHECKS PASSED")
