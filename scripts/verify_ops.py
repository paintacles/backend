"""Dev-only ops/tasks check (scratch SQLite). Dead-letter upsert dedupe,
outbox enqueue/claim/complete, reconcile sweep via TestAdapter, scheduler
import. Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_ops_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
try:
    os.remove("/tmp/opencode/paint_ops_check.db")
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
from core.db import async_session_factory, engine
from core.security import Role, issue_token
from domains.fulfillment.adapters import registry
from domains.fulfillment.adapters.test_adapter import TestAdapter
from domains.ops import service as ops_service
from main import app
from workers.tasks.sync import run_reconcile_fulfillments

registry.get = lambda name: TestAdapter()

failures = []


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    admin = {"Authorization": f"Bearer {issue_token('admin-1', Role.ADMIN)}"}

    async with async_session_factory() as session:
        await ops_service.record_failure(session, "t", "k1", "boom", {})
        await ops_service.record_failure(session, "t", "k1", "boom again", {})
        await session.commit()
        from sqlalchemy import func, select

        from domains.ops.models import DeadLetter

        n = await session.scalar(
            select(func.count()).select_from(DeadLetter).where(DeadLetter.dedupe_key == "k1")
        )
        check("dead letter upsert dedupes", n == 1, n)
        row = (
            await session.execute(select(DeadLetter).where(DeadLetter.dedupe_key == "k1"))
        ).scalar_one()
        check(
            "attempts counted, last error wins",
            row.attempts == 2 and row.last_error == "boom again",
        )

        item = await ops_service.enqueue(session, "notify.send_email", {"a": 1}, dedupe_key="e1")
        await session.commit()
        claimed = await ops_service.claim_due(session, "w1", limit=10)
        await session.commit()
        check("outbox claim", len(claimed) == 1 and claimed[0].id == item.id)
        claimed2 = await ops_service.claim_due(session, "w2", limit=10)
        check("claimed rows invisible", claimed2 == [])
        await ops_service.complete(session, item.id, ok=True)
        await session.commit()
        check("complete done", True)

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        ra = await c.post(
            "/api/v1/customers/register",
            json={"email": "op@example.com", "password": "correct-horse-12"},
        )
        ha = {"Authorization": f"Bearer {ra.json()['token']}"}
        rp = await c.post(
            "/api/v1/catalog/products",
            json={
                "slug": "op-tee",
                "title": "OP",
                "variants": [{"sku": "OP1", "title": "M", "price_minor": 1000, "position": 0}],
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
            headers={**ha, "Idempotency-Key": "op-1"},
        )
        oid = ro.json()["id"]
        await c.post(f"/api/v1/payments/orders/{oid}/pay", json=CARD, headers=ha)
        await c.put(
            "/api/v1/fulfillment/variant-map",
            json={"variant_id": vid, "provider": "printify", "provider_variant_id": "pf-1"},
            headers=admin,
        )
        rr = await c.post(f"/api/v1/fulfillment/orders/{oid}/route", headers=admin)
        before = rr.json()["status"]

    async with async_session_factory() as session:
        out = await run_reconcile_fulfillments(session)
        check("sweep advances test fulfillment", out["swept"] == 1 and out["advanced"] == 1, out)
        out2 = await run_reconcile_fulfillments(session)
        check("second sweep still progressing", out2["swept"] == 1 and out2["advanced"] == 1, out2)
        out3 = await run_reconcile_fulfillments(session)
        check(
            "terminal fulfillments untouched",
            out3 == {"swept": 0, "advanced": 0, "failed": 0},
            out3,
        )
    check("route left it routed", before == "routed", before)

    import workers.scheduler  # noqa: F401

    check("scheduler imports", True)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL OPS CHECKS PASSED")
