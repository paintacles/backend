"""Rate limits (slowapi). Limits are explicit per surface — no global default
that could silently throttle checkout or webhooks.

429s use the uniform error envelope (code `rate_limited`); the offending
limit string is echoed in `meta` so operators can see which ceiling fired.
"""

from collections.abc import Callable
from typing import Any

from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.requests import Request
from starlette.responses import JSONResponse

from core.errors import ErrorDetail, ErrorResponse
from core.security import InvalidTokenError, verify_token

limiter = Limiter(key_func=get_remote_address)


def _customer_or_ip(request: Request) -> str:
    """Per-customer bucket for card routes. Behind a proxy or serverless gateway every
    caller can share one IP, which would make a per-IP card limit a global outage;
    a verified customer id is the right unit (and a card tester cannot dodge it by
    rotating IPs). Unverifiable tokens fall back to the IP."""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        try:
            return "customer:" + verify_token(header[7:]).sub
        except InvalidTokenError:
            pass  # ExpiredTokenError subclasses it; the route will 401 anyway
    return get_remote_address(request)


LIMITS = {
    "auth": "10/minute",
    "checkout": "20/minute",
    "card": "10/minute",  # card entry/authorization, per customer: card-testing defence
    "webhooks": "60/minute",
    "default": "200/minute",
}


_KEY_FUNCS: dict[str, Callable[[Request], str]] = {"card": _customer_or_ip}


def limit(surface: str) -> Callable[..., Any]:
    return limiter.limit(LIMITS[surface], key_func=_KEY_FUNCS.get(surface))


def _retry_after_seconds(exc: RateLimitExceeded) -> str:
    """Upper bound until the window resets (the limit's period); conservative on purpose."""
    try:
        return str(int(exc.limit.limit.get_expiry()))  # type: ignore[union-attr]
    except AttributeError, TypeError, ValueError:
        return "60"


async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    _ = request
    return JSONResponse(
        status_code=429,
        headers={"Retry-After": _retry_after_seconds(exc)},
        content=ErrorResponse(
            error=ErrorDetail(
                code="rate_limited",
                message="Too many requests — slow down and retry",
                meta={"limit": str(exc.detail)},
            )
        ).model_dump(),
    )
