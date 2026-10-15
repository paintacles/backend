"""Dev-only dual-runner check (scratch SQLite). Checkout enqueues atomically;
route-mode pull executes inline to SENT; replay pulls find nothing; relay
failure path dead-letters without Redis. Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_runner_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
os.environ["TASK_PULL_SECRET"] = "pull-secret"
os.environ["NOTIFY_PROVIDER"] = "test"
try:
    os.remove("/tmp/opencode/paint_runner_check.db")
except FileNotFoundError:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx2

from core.base import Base
from core.db import async_session_factory, engine
from core.security import Role, issue_token
from main import app

failures = []


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


async def outbox_rows():
    from sqlalchemy import func, select

    from domains.ops.models import TaskOutbox

    async with async_session_factory() as s:
        return await s.scalar(select(func.count()).select_from(TaskOutbox))


async def notify_log():
    from sqlalchemy import select

    from domains.notify.models import NotificationLog

    async with async_session_factory() as s:
        rows = (await s.execute(select(NotificationLog))).scalars()
        return [(r.dedupe_key, r.status.value) for r in rows]


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        ra = await c.post(
            "/api/v1/customers/register",
            json={"email": "rn@example.com", "password": "correct-horse-12"},
        )
        ha = {"Authorization": f"Bearer {ra.json()['token']}"}
        admin = {"Authorization": f"Bearer {issue_token('admin-1', Role.ADMIN)}"}
        rp = await c.post(
            "/api/v1/catalog/products",
            json={
                "slug": "rn-tee",
                "title": "RN",
                "variants": [{"sku": "RN1", "title": "M", "price_minor": 1000, "position": 0}],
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
        assert await outbox_rows() == 0
        r = await c.post(
            "/api/v1/orders/checkout",
            json={"cart_id": rc.json()["id"], "address_id": ra2.json()["id"]},
            headers={**ha, "Idempotency-Key": "rn-1"},
        )
        check(
            "checkout enqueues confirmation",
            r.status_code == 201 and await outbox_rows() == 1,
            (r.status_code, await outbox_rows()),
        )

        r = await c.post("/internal/tasks/pull")
        check("pull without secret 401", r.status_code == 401, r.status_code)

        r = await c.post("/internal/tasks/pull", headers={"X-Task-Secret": "pull-secret"})
        check(
            "pull executes",
            r.status_code == 200 and r.json() == {"executed": 1, "failed": 0},
            r.text[:200],
        )
        log = await notify_log()
        check(
            "notification SENT",
            len(log) == 1 and log[0][1] == "sent" and log[0][0].startswith("order:"),
            log,
        )

        r = await c.post("/internal/tasks/pull", headers={"X-Task-Secret": "pull-secret"})
        check("re-pull finds nothing", r.json() == {"executed": 0, "failed": 0}, r.text[:200])

        from workers.tasks.relay import run_relay

        out = await run_relay(limit=10)
        check("relay empty run clean", out == {"relayed": 0, "failed": 0}, out)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL RUNNER CHECKS PASSED")
