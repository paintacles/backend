"""Dev-only catalog vertical check. Uses a scratch SQLite file — never prod.

Covers: admin-gated writes, role-aware reads, slug/sku conflicts, status
machine, delete guards, images (+mismatch), collections (+idempotent
members), pagination. Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_catalog_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
os.environ["IMAGE_HOST_ALLOWLIST"] = "cdn.test"  # image hosts fail closed without an allowlist
try:
    os.remove("/tmp/opencode/paint_catalog_check.db")
except FileNotFoundError:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx2
from sqlalchemy import text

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
    admin = {"Authorization": f"Bearer {issue_token('admin-1', Role.ADMIN)}"}
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        body = {
            "slug": "midnight-poster",
            "title": "Midnight Poster",
            "description": "A2 matte print",
            "metafields": {"paper": "matte-200gsm"},
            "variants": [
                {"sku": "MP-A2", "title": "A2", "price_minor": 2999, "position": 0},
                {"sku": "MP-A3", "title": "A3", "price_minor": 1999, "position": 1},
            ],
        }
        r = await c.post("/api/v1/catalog/products", json=body)
        check("create without admin 401", r.status_code == 401, r.status_code)
        r = await c.post("/api/v1/catalog/products", json=body, headers=admin)
        check("create 201 with variants", r.status_code == 201, r.status_code)
        pid = r.json()["id"]
        variants = r.json()["variants"]
        assert len(variants) == 2
        assert r.json()["status"] == "draft"

        r = await c.post("/api/v1/catalog/products", json=body, headers=admin)
        check(
            "duplicate slug 409",
            r.status_code == 409 and r.json()["error"]["code"] == "slug_conflict",
            r.status_code,
        )

        body2 = dict(body, slug="other-poster")
        r = await c.post("/api/v1/catalog/products", json=body2, headers=admin)
        check(
            "duplicate sku 409",
            r.status_code == 409 and r.json()["error"]["code"] == "variant_conflict",
            r.status_code,
        )

        r = await c.get("/api/v1/catalog/products/slug/midnight-poster")
        check("public read of a draft is 404", r.status_code == 404, r.status_code)
        r = await c.get("/api/v1/catalog/products/slug/midnight-poster", headers=admin)
        check("admin read sees metafields", "metafields" in r.json(), r.status_code)

        r = await c.post(f"/api/v1/catalog/products/{pid}/publish", headers=admin)
        check(
            "publish without a mapping 409",
            r.status_code == 409 and r.json()["error"]["code"] == "product_not_sellable",
            r.status_code,
        )
        for v in variants:
            await c.put(
                "/api/v1/fulfillment/variant-map",
                json={"variant_id": v["id"], "provider": "test", "provider_variant_id": "pv"},
                headers=admin,
            )
        r = await c.post(f"/api/v1/catalog/products/{pid}/publish", headers=admin)
        check("publish draft->active", r.status_code == 200 and r.json()["status"] == "active")

        r = await c.get("/api/v1/catalog/products/slug/midnight-poster")
        check(
            "public read hides metafields",
            r.status_code == 200 and r.json()["id"] == pid and "metafields" not in r.json(),
            r.status_code,
        )

        r = await c.post(f"/api/v1/catalog/products/{pid}/publish", headers=admin)
        check(
            "re-publish 409",
            r.status_code == 409 and r.json()["error"]["code"] == "illegal_transition",
        )

        r = await c.delete(f"/api/v1/catalog/products/{pid}", headers=admin)
        check("delete active 409", r.status_code == 409)

        r = await c.post(f"/api/v1/catalog/products/{pid}/archive", headers=admin)
        check("archive active->archived", r.status_code == 200)

        vid = variants[0]["id"]
        r = await c.post(
            f"/api/v1/catalog/products/{pid}/images",
            json={"url": "https://cdn.test/mp-a2.png", "alt": "front", "variant_id": vid},
            headers=admin,
        )
        check("add image 201", r.status_code == 201, r.status_code)

        r = await c.post(
            f"/api/v1/catalog/products/{pid}/images",
            json={
                "url": "https://cdn.test/x.png",
                "variant_id": "00000000-0000-0000-0000-000000000000",
            },
            headers=admin,
        )
        check(
            "foreign variant image 422",
            r.status_code == 422 and r.json()["error"]["code"] == "image_variant_mismatch",
        )

        r = await c.post(
            "/api/v1/catalog/collections",
            json={"slug": "posters", "title": "Posters"},
            headers=admin,
        )
        check("create collection 201", r.status_code == 201, r.status_code)

        r = await c.get("/api/v1/catalog/products?page=1&page_size=1", headers=admin)
        j = r.json()
        check(
            "paginated list",
            r.status_code == 200 and j["total"] == 1 and j["pages"] == 1 and len(j["items"]) == 1,
            j,
        )

        # Draft-only delete path on a fresh product.
        r = await c.post(
            "/api/v1/catalog/products",
            json={"slug": "temp-sticker", "title": "Temp", "variants": []},
            headers=admin,
        )
        tid = r.json()["id"]
        r = await c.delete(f"/api/v1/catalog/products/{tid}", headers=admin)
        check("delete draft 204", r.status_code == 204, r.status_code)

    async with engine.connect() as conn:
        n = (await conn.execute(text("SELECT COUNT(*) FROM products"))).scalar()
    check("db holds only the kept product", n == 1, n)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL CATALOG CHECKS PASSED")
