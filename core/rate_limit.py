"""Rate limits (slowapi). Limits are explicit per surface — no global default
that could silently throttle checkout or webhooks.

429s use the uniform error envelope (code `rate_limited`); the offending
limit string is echoed in `meta` so operators can see which ceiling fired.

Where the counters live. By default in this process's memory, which is exact on
one long-lived server but only approximate on serverless: every instance counts
on its own, and instances come and go, so a caller spread across instances is
barely limited. Point it at Redis (for Upstash, the `rediss://` connection string,
not the REST URL) and the sensitive surfaces (see SHARED_SURFACES) count in Redis,
shared by every instance. The URL comes from RATE_LIMIT_STORAGE_URI, or, when that
is unset, from TASK_BROKER_URL (see core.config.rate_limit_storage), so one Redis
setting is enough. The high-volume
"default" surface stays in memory on purpose: it exists to blunt abuse, not to be
exact, and a Redis round trip on every storefront read is not worth that.

If Redis is slow or down the limiter does not take the shop with it: connections
time out after a second, the limiter falls back to per-instance memory, and it
switches back when Redis answers again.
"""

import ipaddress
import os
from collections.abc import Callable
from typing import Any

from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.requests import Request
from starlette.responses import JSONResponse

from core.config import rate_limit_storage
from core.errors import ErrorDetail, ErrorResponse
from core.security import InvalidTokenError, verify_token


def client_ip(request: Request) -> str:
    """The caller's address for rate limiting.

    Behind a proxy or serverless gateway the socket peer is the proxy itself, so
    every caller would share one bucket (one customer's burst would throttle the
    whole shop). Set TRUSTED_PROXY_HEADER to the header your edge writes
    (X-Forwarded-For, CF-Connecting-IP, X-Real-IP, ...) and, for a header that
    appends hops, TRUSTED_PROXY_HOPS to the number of trusted proxies in front
    of the app; the address is then taken that many entries from the right,
    which is the one our own edge recorded and not anything the client sent.

    Opt-in on purpose: trusting a forwarded header when no proxy sets it would let
    any caller pick their own bucket. An unset, empty, or unparseable header falls
    back to the socket address.
    """
    header = os.getenv("TRUSTED_PROXY_HEADER", "").strip()
    if header:
        parts = [p.strip() for p in request.headers.get(header, "").split(",") if p.strip()]
        try:
            hops = max(1, int(os.getenv("TRUSTED_PROXY_HOPS", "1")))
        except ValueError:
            hops = 1
        if parts:
            candidate = parts[-hops] if len(parts) >= hops else parts[0]
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass  # garbage in the header: do not let it name a bucket
    return get_remote_address(request)


# Surfaces whose limits protect money or accounts (credential stuffing, card
# testing, checkout abuse, webhook floods). These are the ones worth sharing.
SHARED_SURFACES = frozenset({"auth", "checkout", "card", "webhooks"})
KEY_PREFIX = "paintacles-rl"  # keeps our keys apart from anything else in the same Redis
REDIS_TIMEOUT_SECONDS = 1


def build_limiters(storage_uri: str) -> tuple[Limiter, Limiter]:
    """(local, shared) limiters. Without a storage URI both are the same in-memory
    limiter, so nothing changes until Redis is configured."""
    local = Limiter(key_func=client_ip)
    uri = storage_uri.strip()
    if not uri or uri.startswith("memory:"):
        return local, local
    shared = Limiter(
        key_func=client_ip,
        storage_uri=uri,
        storage_options={
            # A hung Redis must not hang requests: fail fast, then fall back.
            "socket_connect_timeout": REDIS_TIMEOUT_SECONDS,
            "socket_timeout": REDIS_TIMEOUT_SECONDS,
        },
        in_memory_fallback_enabled=True,
        key_prefix=KEY_PREFIX,
    )
    return local, shared


_storage_uri, STORAGE_SOURCE = rate_limit_storage()  # which variable supplied it (never its value)
limiter, shared_limiter = build_limiters(_storage_uri)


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
    return client_ip(request)


LIMITS = {
    "auth": "10/minute",
    "checkout": "20/minute",
    "card": "10/minute",  # card entry/authorization, per customer: card-testing defence
    "webhooks": "60/minute",
    "default": "200/minute",
}


_KEY_FUNCS: dict[str, Callable[[Request], str]] = {"card": _customer_or_ip}


def limit(surface: str) -> Callable[..., Any]:
    chosen = shared_limiter if surface in SHARED_SURFACES else limiter
    return chosen.limit(LIMITS[surface], key_func=_KEY_FUNCS.get(surface))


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
