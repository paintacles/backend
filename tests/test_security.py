"""Auth primitives: hashing, token lifecycle, guards. No DB needed."""

import pytest

from core.security import (
    ExpiredTokenError,
    InvalidTokenError,
    Role,
    ahash_password,
    averify_password,
    issue_token,
    verify_token,
)


async def test_password_round_trip():
    digest = await ahash_password("correct-horse-12")
    assert await averify_password(digest, "correct-horse-12")
    assert not await averify_password(digest, "wrong")
    assert not await averify_password("not-a-hash", "x")


async def test_token_round_trip_and_roles():
    payload = verify_token(issue_token("c1", Role.CUSTOMER))
    assert (payload.sub, payload.role) == ("c1", Role.CUSTOMER)
    assert verify_token(issue_token("a1", Role.ADMIN)).role == Role.ADMIN


async def test_tampered_and_expired_rejected():
    from datetime import timedelta

    token = issue_token("c1", Role.CUSTOMER)
    with pytest.raises(InvalidTokenError):
        verify_token(token[:-4] + "AAAA")
    with pytest.raises(ExpiredTokenError):
        verify_token(issue_token("c1", Role.CUSTOMER, expires_in=timedelta(seconds=-1)))
    with pytest.raises(RuntimeError):
        import os

        old, os.environ["SECRET_KEY"] = os.environ["SECRET_KEY"], "short"
        try:
            issue_token("c1", Role.CUSTOMER)
        finally:
            os.environ["SECRET_KEY"] = old
