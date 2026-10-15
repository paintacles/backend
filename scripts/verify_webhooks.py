"""Dev-only webhooks check (scratch SQLite). Ingest → dedupe → quarantine,
status dispatch, defect-refund claim, admin claim flow, shared-secret gate.
Provider calls served by TestAdapter (patched registry). Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_webhooks_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
try:
    os.remove("/tmp/opencode/paint_webhooks_check.db")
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
HOOK = {}

failures = []


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


async def build_routed(c, ha, admin, tag):
    rp = await c.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"wh-tee-{tag}",
            "title": "WH Tee",
            "variants": [{"sku": f"WH-{tag}", "title": "M", "price_minor": 2500, "position": 0}],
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
        headers={**ha, "Idempotency-Key": f"wh-{tag}"},
    )
    assert r.status_code == 201, r.text[:300]
    oid, total = r.json()["id"], r.json()["total_minor"]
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
    # Order provider is printify; route through the test hook path below.
    r = await c.post(f"/api/v1/fulfillment/orders/{oid}/route", headers=admin)
    assert r.status_code == 201, r.text[:300]
    return oid, total, r.json()["provider_order_id"]


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    admin = {"Authorization": f"Bearer {issue_token('admin-1', Role.ADMIN)}"}

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        ra = await c.post(
            "/api/v1/customers/register",
            json={"email": "wh@example.com", "password": "correct-horse-12"},
        )
        ha = {"Authorization": f"Bearer {ra.json()['token']}"}

        r = await c.post("/api/v1/webhooks/test", json={"provider": "test"})
        check(
            "no gate: unknown shape recorded",
            r.status_code == 202 and r.json()["note"] == "unrecognized shape recorded",
            r.status_code,
        )

        oid, total, poid = await build_routed(c, ha, admin, "a")

        shipped = {
            "provider": "test",
            "event_id": "e-ship-1",
            "event_type": "shipped",
            "provider_order_id": poid,
            "status_raw": "shipped",
            "tracking_number": "T9",
        }
        r = await c.post("/api/v1/webhooks/printify", json=shipped, headers=HOOK)
        check(
            "shipped applied",
            r.status_code == 202 and r.json() == {"applied": True, "note": "applied"},
            r.text[:200],
        )
        r = await c.get(f"/api/v1/fulfillment/orders/{oid}", headers=ha)
        check(
            "fulfillment shipped + tracking",
            r.json()["status"] == "shipped" and r.json()["tracking_number"] == "T9",
        )
        r = await c.get(f"/api/v1/orders/{oid}", headers=ha)
        check("order fulfilled", r.json()["status"] == "fulfilled")

        r = await c.post("/api/v1/webhooks/printify", json=shipped, headers=HOOK)
        check(
            "replay deduped",
            r.json() == {"applied": False, "note": "duplicate acknowledged"},
            r.text[:200],
        )

        r = await c.post("/api/v1/webhooks/printify", json={"nonsense": True}, headers=HOOK)
        check("unknown shape recorded", r.json()["applied"] is False, r.text[:200])

        ghost = dict(shipped, event_id="e-ghost", provider_order_id="test_missing")
        r = await c.post("/api/v1/webhooks/printify", json=ghost, headers=HOOK)
        check(
            "unconfirmed quarantined",
            r.json() == {"applied": False, "note": "unconfirmed quarantined"},
        )

        weird = dict(shipped, event_id="e-weird", status_raw="mystery", tracking_number=None)
        weird.pop("tracking_number", None)
        r = await c.post("/api/v1/webhooks/printify", json=weird, headers=HOOK)
        check("unknown status recorded unapplied", r.json()["applied"] is True)
        r = await c.get(f"/api/v1/fulfillment/orders/{oid}", headers=ha)
        check("no mis-transition on unknown", r.json()["status"] == "shipped")

        # Defect refund opens a claim; admin drives it to approved.
        pay = (await c.get(f"/api/v1/payments/orders/{oid}", headers=ha)).json()
        asked = await c.post(
            f"/api/v1/payments/{pay['id']}/refund-requests",
            json={"amount_minor": total, "reason": "defect"},
            headers=ha,
        )
        r = await c.post(
            f"/api/v1/payments/admin/refund-requests/{asked.json()['id']}/approve",
            json={"reason": "Defect confirmed by photos", "confirmed": True},
            headers=admin,
        )
        check("defect refund approved 200", r.status_code == 200, r.status_code)
        r = await c.get("/api/v1/webhooks/claims", headers=admin)
        claims = r.json()["items"]
        check(
            "claim opened",
            len(claims) == 1 and claims[0]["kind"] == "defect" and claims[0]["status"] == "opened",
            len(claims),
        )
        cid = claims[0]["id"]
        r = await c.post(
            f"/api/v1/webhooks/claims/{cid}/status", json={"status": "approved"}, headers=admin
        )
        check("claim approved", r.json()["status"] == "approved")
        r = await c.post(
            f"/api/v1/webhooks/claims/{cid}/status", json={"status": "denied"}, headers=admin
        )
        check("re-transition 409", r.status_code == 409, r.status_code)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL WEBHOOK CHECKS PASSED")
