"""Dev-only admin check (scratch SQLite). Review queue, override guards,
force-fulfill, cancel-after-route. Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_admin_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
try:
    os.remove("/tmp/opencode/paint_admin_check.db")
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


async def build_paid(c, ha, admin, tag, country="GH", route=True):
    rp = await c.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"ad-tee-{tag}",
            "title": "AD Tee",
            "variants": [{"sku": f"AD-{tag}", "title": "M", "price_minor": 2500, "position": 0}],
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
            "country": country,
        },
        headers=ha,
    )
    rc = await c.post("/api/v1/orders/carts", headers=ha)
    cart = rc.json()["id"]
    await c.post(
        f"/api/v1/orders/carts/{cart}/items", json={"variant_id": vid, "quantity": 1}, headers=ha
    )
    r = await c.post(
        "/api/v1/orders/checkout",
        json={"cart_id": cart, "address_id": ra.json()["id"]},
        headers={**ha, "Idempotency-Key": f"ad-{tag}"},
    )
    assert r.status_code == 201, r.text[:300]
    oid = r.json()["id"]
    assert (
        await c.post(f"/api/v1/payments/orders/{oid}/pay", json=CARD, headers=ha)
    ).status_code == 201
    assert (
        await c.put(
            "/api/v1/fulfillment/variant-map",
            json={"variant_id": vid, "provider": "printify", "provider_variant_id": "pf-1"},
            headers=admin,
        )
    ).status_code == 200
    if route:
        assert (
            await c.post(f"/api/v1/fulfillment/orders/{oid}/route", headers=admin)
        ).status_code == 201
    return oid


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    admin = {"Authorization": f"Bearer {issue_token('admin-1', Role.ADMIN)}"}

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        ra = await c.post(
            "/api/v1/customers/register",
            json={"email": "ad@example.com", "password": "correct-horse-12"},
        )
        ha = {"Authorization": f"Bearer {ra.json()['token']}"}

        r = await c.get("/api/v1/admin/review-queue", headers=ha)
        check("review queue customer 403", r.status_code == 403, r.status_code)

        oid = await build_paid(c, ha, admin, "q", route=False)

        r = await c.get("/api/v1/admin/review-queue", headers=admin)
        kinds = {i["kind"] for i in r.json()["items"]}
        check("paid_unrouted listed", "paid_unrouted" in kinds, kinds)

        oid = await build_paid(c, ha, admin, "a")

        r = await c.post(
            f"/api/v1/admin/orders/{oid}/override-total",
            json={"new_total_minor": 1, "reason": "goodwill gesture here", "confirmed": True},
            headers=admin,
        )
        check("override paid order 409", r.status_code == 409, r.status_code)

        oid2 = await build_paid(c, ha, admin, "b")
        # Unpay oid2's order? Already paid by builder. Build an unpaid one instead.
        rp = await c.post(
            "/api/v1/catalog/products",
            json={
                "slug": "ad-cap-c",
                "title": "C",
                "variants": [{"sku": "ADC", "title": "M", "price_minor": 1000, "position": 0}],
            },
            headers=admin,
        )
        pid, vid = rp.json()["id"], rp.json()["variants"][0]["id"]
        await c.put(
            "/api/v1/fulfillment/variant-map",
            json={"variant_id": vid, "provider": "test", "provider_variant_id": "pv"},
            headers=admin,
        )  # publishing needs a provider mapping
        await c.post(f"/api/v1/catalog/products/{pid}/publish", headers=admin)
        ra2 = await c.post(
            "/api/v1/customers/me/addresses",
            json={
                "first_name": "A",
                "last_name": "B",
                "line1": "1",
                "city": "C",
                "postal_code": "1",
                "country": "GH",
            },
            headers=ha,
        )
        rc = await c.post("/api/v1/orders/carts", headers=ha)
        await c.post(
            f"/api/v1/orders/carts/{rc.json()['id']}/items",
            json={"variant_id": vid, "quantity": 1},
            headers=ha,
        )
        ro = await c.post(
            "/api/v1/orders/checkout",
            json={"cart_id": rc.json()["id"], "address_id": ra2.json()["id"]},
            headers={**ha, "Idempotency-Key": "ad-c"},
        )
        unpaid = ro.json()["id"]

        r = await c.post(
            f"/api/v1/admin/orders/{unpaid}/override-total",
            json={"new_total_minor": 500, "reason": "short", "confirmed": True},
            headers=admin,
        )
        check("short reason 422", r.status_code == 422, r.status_code)

        r = await c.post(
            f"/api/v1/admin/orders/{unpaid}/override-total",
            json={"new_total_minor": 500, "reason": "goodwill gesture here", "confirmed": False},
            headers=admin,
        )
        check("unconfirmed 422", r.status_code == 422, r.status_code)

        r = await c.post(
            f"/api/v1/admin/orders/{unpaid}/override-total",
            json={"new_total_minor": 500, "reason": "goodwill gesture here", "confirmed": True},
            headers=admin,
        )
        check(
            "override unpaid 200",
            r.status_code == 200 and r.json()["total_minor"] == 500,
            r.text[:200],
        )

        r = await c.post(
            f"/api/v1/admin/orders/{oid}/force-fulfilled",
            json={"reason": "provider confirms print done", "confirmed": True},
            headers=admin,
        )
        check(
            "force-fulfilled",
            r.status_code == 200 and r.json()["status"] == "fulfilled",
            r.text[:200],
        )

        r = await c.post(
            f"/api/v1/admin/orders/{oid2}/cancel-after-route",
            json={"reason": "customer asked before ship", "confirmed": True},
            headers=admin,
        )
        check(
            "cancel-after-route",
            r.status_code == 200 and r.json()["status"] == "cancelled",
            r.text[:200],
        )

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL ADMIN CHECKS PASSED")
