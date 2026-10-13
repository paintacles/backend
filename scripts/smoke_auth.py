"""Task-2 smoke check: password hashing + JWT lifecycle. Run with venv python.

SECRET_KEY is set here (test-only value); the app itself honors no default.
"""

import os
import sys
from datetime import timedelta

os.environ["SECRET_KEY"] = "smoke-test-secret-key-padded-to-32b"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.security import (
    ExpiredTokenError,
    InvalidTokenError,
    Role,
    ahash_password,
    averify_password,
    hash_password,
    issue_token,
    verify_password,
    verify_token,
)

failures = []


def check(name: str, cond: bool) -> None:
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        failures.append(name)


async def main() -> None:
    digest = await ahash_password("correct horse")
    check("hash verifies", await averify_password(digest, "correct horse"))
    check("wrong password rejected", not await averify_password(digest, "wrong"))
    check("garbage hash rejected", not verify_password("not-a-hash", "x"))
    check("sync hash verifies", verify_password(hash_password("s3cr3t"), "s3cr3t"))

    token = issue_token("customer-1", Role.CUSTOMER)
    payload = verify_token(token)
    check("round-trip sub/role", payload.sub == "customer-1" and payload.role == Role.CUSTOMER)

    admin = verify_token(issue_token("admin-1", Role.ADMIN))
    check("admin role preserved", admin.role == Role.ADMIN)

    try:
        verify_token(issue_token("c", Role.CUSTOMER, expires_in=timedelta(seconds=-1)))
        check("expired rejected", False)
    except ExpiredTokenError:
        check("expired rejected", True)

    try:
        verify_token(token[:-4] + "AAAA")
        check("tampered rejected", False)
    except InvalidTokenError:
        check("tampered rejected", True)

    os.environ["SECRET_KEY"] = "short"
    try:
        issue_token("c", Role.CUSTOMER)
        check("short secret refuses", False)
    except RuntimeError:
        check("short secret refuses", True)

    del os.environ["SECRET_KEY"]
    try:
        issue_token("c", Role.CUSTOMER)
        check("missing secret refuses", False)
    except RuntimeError:
        check("missing secret refuses", True)


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES")
        raise SystemExit(1)
    print("\nALL SMOKE CHECKS PASSED")
