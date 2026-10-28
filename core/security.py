"""Authentication primitives: Argon2id passwords, JWT access tokens.

Principles: fail closed (invalid/expired credentials deny, never degrade),
distinct customer/admin roles, no plaintext secrets. Argon2 is CPU-heavy by
design, so blocking calls stay out of the event loop — async callers use the
`a*` variants, which run in worker threads.
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHash, VerifyMismatchError
from pydantic import BaseModel


class Role(StrEnum):
    CUSTOMER = "customer"
    ADMIN = "admin"


_ph = PasswordHasher(time_cost=3, memory_cost=65_536, parallelism=4, hash_len=32)

ALGORITHM = "HS256"


def _secret_key() -> str:
    """Return configured SECRET_KEY after verifying minimum length."""
    key = os.getenv("SECRET_KEY", "")
    if not key:
        raise RuntimeError("SECRET_KEY is not set — refusing to sign tokens")
    if len(key.encode()) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 bytes — refusing weak secret")
    return key


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _ph.verify(password_hash, password)
    except VerifyMismatchError, InvalidHash:
        return False


async def ahash_password(password: str) -> str:
    """Asynchronously hash a plaintext password off the main event loop thread."""
    return await asyncio.to_thread(hash_password, password)


async def averify_password(password_hash: str, password: str) -> bool:
    """Asynchronously verify a password hash off the main event loop thread."""
    return await asyncio.to_thread(verify_password, password_hash, password)


class TokenPayload(BaseModel):
    sub: str
    role: Role
    jti: str
    exp: datetime
    sid: str | None = None  # the customer session this token belongs to (None for admins)


class InvalidTokenError(Exception):
    """Token is malformed, mis-signed, or carries an unknown role."""


class ExpiredTokenError(InvalidTokenError):
    """Token signature is valid but past its expiry."""


def issue_token(
    subject: str | uuid.UUID,
    role: Role,
    expires_in: timedelta | None = None,
    session_id: str | uuid.UUID | None = None,
) -> str:
    now = datetime.now(UTC)
    lifetime = expires_in or timedelta(minutes=int(os.getenv("JWT_EXPIRE_MINUTES", "60")))
    claims: dict[str, object] = {
        "sub": str(subject),
        "role": role.value,
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + lifetime,
    }
    if session_id is not None:
        claims["sid"] = str(session_id)
    return jwt.encode(claims, _secret_key(), algorithm=ALGORITHM)


def verify_token(token: str) -> TokenPayload:
    """Decode and validate a JWT bearer token, returning its parsed payload."""
    try:
        data = jwt.decode(
            token,
            _secret_key(),
            algorithms=[ALGORITHM],
            options={"require": ["sub", "role", "exp", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise ExpiredTokenError("token has expired") from exc
    except jwt.PyJWTError as exc:
        raise InvalidTokenError(f"token rejected: {exc}") from exc
    try:
        role = Role(data["role"])
    except ValueError as exc:
        raise InvalidTokenError(f"unknown role: {data['role']!r}") from exc
    return TokenPayload(
        sub=data["sub"], role=role, jti=data["jti"], exp=data["exp"], sid=data.get("sid")
    )
