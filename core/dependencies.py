"""Shared route dependencies. Auth enforcement lives here, not in services.

Fail-closed mapping: missing/invalid/expired token → 401, valid token with
the wrong role → 403. Services additionally enforce ownership (e.g. cart
belongs to payload.sub); the dependency layer only settles identity + role.
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from core.errors import ErrorDetail, ErrorResponse
from core.security import (
    ExpiredTokenError,
    InvalidTokenError,
    Role,
    TokenPayload,
    verify_token,
)

_bearer = HTTPBearer(auto_error=False)


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail=ErrorResponse(error=ErrorDetail(code=code, message=message)).model_dump(),
    )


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


def require_customer(
    payload: TokenPayload = Depends(get_current_payload),
) -> TokenPayload:
    if payload.role != Role.CUSTOMER:
        raise _error(
            status.HTTP_403_FORBIDDEN,
            "forbidden_role",
            "Customer role required",
        )
    return payload


def require_admin(
    payload: TokenPayload = Depends(get_current_payload),
) -> TokenPayload:
    if payload.role != Role.ADMIN:
        raise _error(
            status.HTTP_403_FORBIDDEN,
            "forbidden_role",
            "Admin role required",
        )
    return payload
