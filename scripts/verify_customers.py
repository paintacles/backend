"""Dev-only customers check (scratch SQLite). Register/login/profile,
addresses incl. default switch, cross-owner isolation, password change.
Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_customers_check.db"
os.environ["SECRET_KEY"] = "dev-only-test-secret-padded-to-32b"
try:
    os.remove("/tmp/opencode/paint_customers_check.db")
except FileNotFoundError:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx2

from core.base import Base
from core.db import engine
from main import app

failures = []


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


ADDR = {
    "label": "home",
    "first_name": "Ama",
    "last_name": "Serwaa",
    "line1": "12 Palm Ave",
    "city": "Accra",
    "postal_code": "00233",
    "country": "GH",
}


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r = await c.post(
            "/api/v1/customers/register",
            json={"email": "ama@example.com", "password": "correct-horse-12", "first_name": "Ama"},
        )
        check(
            "register 201 + token", r.status_code == 201 and bool(r.json()["token"]), r.status_code
        )
        assert "password_hash" not in r.text, "hash leaked!"
        check("hash never serialized", True)
        token_a = r.json()["token"]
        ha = {"Authorization": f"Bearer {token_a}"}

        r = await c.post(
            "/api/v1/customers/register",
            json={"email": "ama@example.com", "password": "another-horse-12"},
        )
        check(
            "duplicate email 409",
            r.status_code == 409 and r.json()["error"]["code"] == "email_taken",
            r.status_code,
        )

        r = await c.post(
            "/api/v1/customers/register",
            json={"email": "short@example.com", "password": "tiny"},
        )
        check("short password 422", r.status_code == 422, r.status_code)

        r = await c.post(
            "/api/v1/customers/login",
            json={"email": "ama@example.com", "password": "wrong-password-1"},
        )
        check("wrong password 401", r.status_code == 401, r.status_code)

        r = await c.post(
            "/api/v1/customers/login",
            json={"email": "nobody@example.com", "password": "wrong-password-1"},
        )
        check(
            "unknown email same 401 (no oracle)",
            r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials",
        )

        r = await c.get("/api/v1/customers/me")
        check("no token 401", r.status_code == 401, r.status_code)

        r = await c.get("/api/v1/customers/me", headers=ha)
        check("me 200", r.status_code == 200 and r.json()["email"] == "ama@example.com")

        r = await c.post("/api/v1/customers/me/addresses", json=ADDR, headers=ha)
        check("create address 201", r.status_code == 201, r.status_code)
        addr1 = r.json()["id"]

        r = await c.post(
            "/api/v1/customers/register",
            json={"email": "yaw@example.com", "password": "correct-horse-12"},
        )
        hb = {"Authorization": f"Bearer {r.json()['token']}"}

        r = await c.patch(
            f"/api/v1/customers/me/addresses/{addr1}", json={"city": "Kumasi"}, headers=hb
        )
        check("cross-owner patch 404", r.status_code == 404, r.status_code)
        r = await c.delete(f"/api/v1/customers/me/addresses/{addr1}", headers=hb)
        check("cross-owner delete 404", r.status_code == 404, r.status_code)

        r = await c.post(
            "/api/v1/customers/me/addresses",
            json={**ADDR, "label": "office", "is_default": True},
            headers=ha,
        )
        addr2 = r.json()["id"]
        check("second address default", r.json()["is_default"] is True)
        r = await c.get("/api/v1/customers/me/addresses", headers=ha)
        defaults = [a for a in r.json()["items"] if a["is_default"]]
        check(
            "exactly one default", len(defaults) == 1 and defaults[0]["id"] == addr2, len(defaults)
        )

        r = await c.post(
            "/api/v1/customers/me/password",
            json={"current_password": "correct-horse-12", "new_password": "new-horse-battery9"},
            headers=ha,
        )
        check("password change 204", r.status_code == 204, r.status_code)
        r = await c.post(
            "/api/v1/customers/login",
            json={"email": "ama@example.com", "password": "new-horse-battery9"},
        )
        check("login with new password", r.status_code == 200, r.status_code)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL CUSTOMER CHECKS PASSED")
