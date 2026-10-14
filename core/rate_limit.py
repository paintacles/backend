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

limiter = Limiter(key_func=get_remote_address)

LIMITS = {
    "auth": "10/minute",
    "checkout": "20/minute",
    "card": "5/minute",  # card entry/authorization: tight, card-testing defence
    "webhooks": "60/minute",
    "default": "200/minute",
}


def limit(surface: str) -> Callable[..., Any]:
    return limiter.limit(LIMITS[surface])


async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    _ = request
    return JSONResponse(
        status_code=429,
        content=ErrorResponse(
            error=ErrorDetail(
                code="rate_limited",
                message="Too many requests — slow down and retry",
                meta={"limit": str(exc.detail)},
            )
        ).model_dump(),
    )
