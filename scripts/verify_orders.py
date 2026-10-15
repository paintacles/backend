"""Dev-only orders check (scratch SQLite). Cart, idempotent checkout with
server repricing, status machine, owner isolation. Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_orders_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
try:
    os.remove("/tmp/opencode/paint_orders_check.db")
except FileNotFoundError:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        ra = await c.post(
            "/api/v1/customers/register",
            json={"email": "buyer@example.com", "password": "correct-horse-12"},
        )
        ha = {"Authorization": f"Bearer {ra.json()['token']}"}
        admin = {"Authorization": f"Bearer {issue_token('admin-1', Role.ADMIN)}"}
        rb = await c.post(
            "/api/v1/customers/register",
            json={"email": "other@example.com", "password": "correct-horse-12"},
        )
        hb = {"Authorization": f"Bearer {rb.json()['token']}"}

        rp = await c.post(
            "/api/v1/catalog/products",
            json={
                "slug": "ocean-tee",
                "title": "Ocean Tee",
                "variants": [
                    {"sku": "OT-M", "title": "M", "price_minor": 2500, "position": 0},
                    {"sku": "OT-L", "title": "L", "price_minor": 2700, "position": 1},
                ],
            },
            headers=admin,
        )
        assert rp.status_code == 201, rp.text[:300]
        variants = {v["title"]: v["id"] for v in rp.json()["variants"]}
        pid = rp.json()["id"]
        for vid in variants.values():
            await c.put(
                "/api/v1/fulfillment/variant-map",
                json={"variant_id": vid, "provider": "test", "provider_variant_id": "pv"},
                headers=admin,
            )  # publishing needs a provider mapping
        assert (
            await c.post(f"/api/v1/catalog/products/{pid}/publish", headers=admin)
        ).status_code == 200

        ra_ = await c.post(
            "/api/v1/customers/me/addresses",
            json={
                "first_name": "Kwame",
                "last_name": "Mensah",
                "line1": "5 Sea Rd",
                "city": "Accra",
                "postal_code": "00233",
                "country": "GH",
            },
            headers=ha,
        )
        addr = ra_.json()["id"]

        rc = await c.post("/api/v1/orders/carts", headers=ha)
        cart = rc.json()["id"]
        check("create cart 201", rc.status_code == 201, rc.status_code)

        r = await c.post(
            f"/api/v1/orders/carts/{cart}/items",
            json={"variant_id": variants["M"], "quantity": 2},
            headers=ha,
        )
        check("add item", r.status_code == 200 and r.json()["items"][0]["quantity"] == 2)

        r = await c.post(
            "/api/v1/orders/checkout",
            json={"cart_id": cart, "address_id": addr},
            headers=ha,
        )
        check(
            "checkout without key 400",
            r.status_code == 400 and r.json()["error"]["code"] == "idempotency_key_required",
            r.status_code,
        )

        key = {"Idempotency-Key": "order-1"}
        co = {"cart_id": cart, "address_id": addr}
        r = await c.post("/api/v1/orders/checkout", json=co, headers={**ha, **key})
        check("checkout 201", r.status_code == 201, r.text[:300])
        order = r.json()
        # 2x2500 + GH tax 15% + GH shipping 1500 = 5000 + 750 + 1500
        check(
            "server repriced total",
            order["total_minor"] == 5000 + 750 + 1500,
            order["total_minor"],
        )
        check("breakdown frozen", order["price_breakdown"]["tax_rule"].startswith("GH"))
        check("created event", [e["kind"] for e in order["events"]] == ["created"])
        oid = order["id"]

        r = await c.post("/api/v1/orders/checkout", json=co, headers={**ha, **key})
        check("replay returns same order", r.status_code == 201 and r.json()["id"] == oid)

        r = await c.get(f"/api/v1/orders/{oid}", headers=hb)
        check("cross-customer order 404", r.status_code == 404, r.status_code)

        r = await c.post(f"/api/v1/orders/{oid}/cancel", headers=ha)
        check("cancel pending 200", r.status_code == 200 and r.json()["status"] == "cancelled")

        r = await c.post(f"/api/v1/orders/{oid}/cancel", headers=ha)
        check("cancel again 409", r.status_code == 409, r.status_code)

        # Archived product cannot be checked out.
        rp2 = await c.post(
            "/api/v1/catalog/products",
            json={
                "slug": "old-cap",
                "title": "Old Cap",
                "variants": [{"sku": "OC-1", "title": "OS", "price_minor": 999}],
            },
            headers=admin,
        )
        v2 = rp2.json()["variants"][0]["id"]
        rc2 = await c.post("/api/v1/orders/carts", headers=ha)
        cart2 = rc2.json()["id"]
        await c.post(
            f"/api/v1/orders/carts/{cart2}/items",
            json={"variant_id": v2, "quantity": 1},
            headers=ha,
        )
        r = await c.post(
            "/api/v1/orders/checkout",
            json={"cart_id": cart2, "address_id": addr},
            headers={**ha, "Idempotency-Key": "order-2"},
        )
        check("draft product 409", r.status_code == 409, r.status_code)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL ORDER CHECKS PASSED")
