"""Shared route dependencies. Auth enforcement lives here, not in services.

Fail-closed mapping: missing/invalid/expired token → 401, valid token with
the wrong role → 403. Services additionally enforce ownership (e.g. cart
belongs to payload.sub); the dependency layer only settles identity + role.
"""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.security import (
    ExpiredTokenError,
    InvalidTokenError,
    Role,
    TokenPayload,
    verify_token,
)

_bearer = HTTPBearer(auto_error=False)


def _error(status_code: int, code: str, message: str) -> AppError:
    return AppError(status_code=status_code, code=code, message=message)


def get_bearer(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> HTTPAuthorizationCredentials | None:
    return creds


def get_current_payload(
    creds: HTTPAuthorizationCredentials | None = Depends(get_bearer),
) -> TokenPayload:
    if creds is None or creds.scheme.lower() != "bearer":
        raise _error(
            status.HTTP_401_UNAUTHORIZED,
            "unauthenticated",
            "Missing or malformed Authorization header",
        )
    try:
        return verify_token(creds.credentials)
    except ExpiredTokenError:
        raise _error(status.HTTP_401_UNAUTHORIZED, "token_expired", "Token has expired") from None
    except InvalidTokenError:
        raise _error(status.HTTP_401_UNAUTHORIZED, "invalid_token", "Token is invalid") from None


async def require_customer(
    payload: TokenPayload = Depends(get_current_payload),
    db: AsyncSession = Depends(get_db),
) -> TokenPayload:
    """A customer token whose session is still live: logging out, changing the password or a
    detected token theft ends the session, and with it every access token it issued."""
    if payload.role != Role.CUSTOMER:
        raise _error(
            status.HTTP_403_FORBIDDEN,
            "forbidden_role",
            "Customer role required",
        )
    from domains.customers import repository as customers_repo

    try:
        live = payload.sid is not None and await customers_repo.session_is_live(
            db, UUID(payload.sid), UUID(payload.sub), datetime.now(UTC)
        )
    except ValueError:
        live = False
    if not live:
        raise _error(status.HTTP_401_UNAUTHORIZED, "session_ended", "Session ended, sign in again")
    return payload


async def admin_session_is_live(db: AsyncSession, payload: TokenPayload) -> bool:
    """An admin token counts only while its session is live AND the admin is still active:
    disabling an admin, signing out or a password change ends their tokens at once."""
    from domains.admin import auth_repository as admin_repo

    try:
        return payload.sid is not None and await admin_repo.session_is_live(
            db, UUID(payload.sid), UUID(payload.sub), datetime.now(UTC)
        )
    except ValueError:
        return False


async def require_admin(
    payload: TokenPayload = Depends(get_current_payload),
    db: AsyncSession = Depends(get_db),
) -> TokenPayload:
    if payload.role != Role.ADMIN:
        raise _error(
            status.HTTP_403_FORBIDDEN,
            "forbidden_role",
            "Admin role required",
        )
    if not await admin_session_is_live(db, payload):
        raise _error(status.HTTP_401_UNAUTHORIZED, "session_ended", "Session ended, sign in again")
    return payload
