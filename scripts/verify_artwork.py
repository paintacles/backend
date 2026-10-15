"""Dev-only artwork check (scratch SQLite). Upload validation pure checks,
presigned-URL offline signing with fake creds, upload dedupe + freeze in a
real checkout (R2 network calls patched out). Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_artwork_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
os.environ["R2_ENDPOINT"] = "https://fake.r2.example"
os.environ["R2_BUCKET"] = "art"
os.environ["R2_ACCESS_KEY"] = "fake-key"
os.environ["R2_SECRET_KEY"] = "fake-secret"
os.environ["R2_PUBLIC_BASE"] = "https://cdn.example"
try:
    os.remove("/tmp/opencode/paint_artwork_check.db")
except FileNotFoundError:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx2

PNG = b"\x89PNG\r\n\x1a\n"  # real signature: uploads are checked against their declared type

from core.base import Base
from core.db import engine
from core.security import Role, issue_token
from main import app
from shared.storage import r2

failures = []


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


async def fake_put(key: str, data: bytes, content_type: str) -> None:
    fake_put.store[key] = (data, content_type)


fake_put.store = {}


async def main() -> None:
    # Pure validation + offline signing (no network: presigning is HMAC).
    try:
        r2.validate_upload(b"x", "application/zip")
        check("bad type rejected", False)
    except r2.StorageError:
        check("bad type rejected", True)
    try:
        r2.validate_upload(b"", "image/png")
        check("empty rejected", False)
    except r2.StorageError:
        check("empty rejected", True)
    try:
        r2.validate_upload(b"x" * (r2.MAX_BYTES + 1), "image/png")
        check("oversize rejected", False)
    except r2.StorageError:
        check("oversize rejected", True)
    try:
        r2.validate_upload(b"MZ-not-a-png", "image/png")
        check("mismatched signature rejected", False)
    except r2.StorageError:
        check("mismatched signature rejected", True)
    ext = r2.validate_upload(PNG, "image/png")
    k1 = r2.storage_key(PNG, ext)
    check(
        "content-addressed stable",
        k1 == r2.storage_key(PNG, ext) and k1.startswith("artworks/") and k1.endswith(".png"),
        k1,
    )
    url = r2.presigned_upload_url("artworks/abc.png", "image/png")
    check("presigned offline", "/art/artworks/abc.png?" in url, url[:80])
    check("public url", r2.public_url("artworks/abc.png") == "https://cdn.example/artworks/abc.png")

    r2.aput_bytes = fake_put

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    admin = {"Authorization": f"Bearer {issue_token('admin-1', Role.ADMIN)}"}

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        ra = await c.post(
            "/api/v1/customers/register",
            json={"email": "art@example.com", "password": "correct-horse-12"},
        )
        ha = {"Authorization": f"Bearer {ra.json()['token']}"}
        rp = await c.post(
            "/api/v1/catalog/products",
            json={
                "slug": "art-poster",
                "title": "AP",
                "variants": [{"sku": "AP1", "title": "A2", "price_minor": 1000, "position": 0}],
            },
            headers=admin,
        )
        vid = rp.json()["variants"][0]["id"]
        pid = rp.json()["id"]
        rm = await c.put(
            "/api/v1/fulfillment/variant-map",
            json={"variant_id": vid, "provider": "test", "provider_variant_id": "pv-1"},
            headers=admin,
        )
        check("variant mapped", rm.status_code == 200, rm.status_code)
        rpub = await c.post(f"/api/v1/catalog/products/{pid}/publish", headers=admin)
        check("publish 200 once mapped", rpub.status_code == 200, rpub.status_code)

        r = await c.post(
            f"/api/v1/catalog/variants/{vid}/artwork",
            headers=ha,
            files={"file": ("art.zip", b"PK", "application/zip")},
        )
        check("customer upload 403 (guard first)", r.status_code == 403, r.status_code)

        r = await c.post(
            f"/api/v1/catalog/variants/{vid}/artwork",
            headers=admin,
            files={"file": ("art.zip", b"PK", "application/zip")},
        )
        check("bad upload 422", r.status_code == 422, r.status_code)

        r = await c.post(
            f"/api/v1/catalog/variants/{vid}/artwork",
            headers=ha,
            files={"file": ("art.png", PNG + b"-DATA", "image/png")},
        )
        check("upload customer 403", r.status_code == 403, r.status_code)

        r = await c.post(
            f"/api/v1/catalog/variants/{vid}/artwork",
            headers=admin,
            files={"file": ("art.png", PNG + b"-DATA", "image/png")},
        )
        check(
            "upload 201 stored",
            r.status_code == 201 and r.json()["storage_key"] in fake_put.store,
            r.status_code,
        )

        r = await c.post(
            f"/api/v1/catalog/variants/{vid}/artwork",
            headers=admin,
            files={"file": ("art2.png", PNG + b"-DATA", "image/png")},
        )
        check("same bytes deduped", r.status_code == 201 and len(fake_put.store) == 1)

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
        r = await c.post(
            "/api/v1/orders/checkout",
            json={"cart_id": rc.json()["id"], "address_id": ra2.json()["id"]},
            headers={**ha, "Idempotency-Key": "art-1"},
        )
        check("checkout freezes snapshot", r.status_code == 201, r.status_code)
        oid = r.json()["id"]

        r = await c.get(f"/api/v1/catalog/orders/{oid}/artwork", headers=ha)
        snaps = r.json()
        check(
            "snapshot readable by owner",
            len(snaps) == 1 and snaps[0]["print_url"].startswith("https://fake.r2.example"),
            len(snaps),
        )

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL ARTWORK CHECKS PASSED")
