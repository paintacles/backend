"""Dev-only inventory check (scratch SQLite). Locations seed, sync upsert,
availability sums, unknown-provider rejection, admin guard on sync.
Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_inventory_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
try:
    os.remove("/tmp/opencode/paint_inventory_check.db")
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

    admin = {"Authorization": f"Bearer {issue_token('admin-1', Role.ADMIN)}"}

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r = await c.get("/api/v1/inventory/locations")
        check(
            "two locations seeded",
            r.status_code == 200 and {l["provider"] for l in r.json()} == {"printify", "printful"},
            r.status_code,
        )

        r = await c.post(
            "/api/v1/inventory/sync",
            json={"provider": "printify", "levels": [{"sku": "MP-A2", "quantity": 50}]},
        )
        check("sync without admin 401", r.status_code == 401, r.status_code)

        sync = {
            "provider": "printify",
            "levels": [{"sku": "MP-A2", "quantity": 50}, {"sku": "MP-A3", "quantity": 0}],
        }
        r = await c.post("/api/v1/inventory/sync", json=sync, headers=admin)
        check(
            "sync 200 touched=2", r.status_code == 200 and r.json() == {"touched": 2}, r.text[:200]
        )

        r = await c.post(
            "/api/v1/inventory/sync",
            json={"provider": "printful", "levels": [{"sku": "MP-A2", "quantity": 7}]},
            headers=admin,
        )
        check("second provider sync", r.status_code == 200)

        r = await c.get("/api/v1/inventory/availability/MP-A2")
        j = r.json()
        check(
            "availability sums",
            j["total"] == 57 and j["by_provider"] == {"printify": 50, "printful": 7},
            j,
        )

        r = await c.get("/api/v1/inventory/levels/MP-A2")
        check(
            "levels carry timestamps",
            r.json()["total"] == 2 and all("updated_at" in l for l in r.json()["items"]),
        )

        r = await c.post(
            "/api/v1/inventory/sync",
            json={"provider": "acme", "levels": []},
            headers=admin,
        )
        check("unknown provider 422", r.status_code == 422, r.status_code)

        r = await c.get("/api/v1/inventory/availability/NOPE")
        check("unknown sku zero", r.json() == {"sku": "NOPE", "total": 0, "by_provider": {}})

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL INVENTORY CHECKS PASSED")
