"""Rate limits (a small in-house wrapper over `limits`). Limits are explicit per surface
— no global default that could silently throttle checkout or webhooks.

`limits` owns the window arithmetic and the Redis scripts (fixed-window, the strategy this
app has always counted with); everything above it lives here so it can change without a
library: the surfaces, the key functions, the counters' location, the memory fallback and
the 429 envelope. Driving `limits`' async API directly keeps Redis off the event loop —
its sync half, which the old wrapper used, blocked every request in the process while it
waited.

429s use the uniform error envelope (code `rate_limited`); the offending limit string is
echoed in `meta` so operators can see which ceiling fired.

Where the counters live. By default in this process's memory, which is exact on one
long-lived server but only approximate on serverless: every instance counts on its own,
and instances come and go, so a caller spread across instances is barely limited. Point it
at Redis (for Upstash, the `rediss://` connection string, not the REST URL) and the
sensitive surfaces (see SHARED_SURFACES) count in Redis, shared by every instance. The URL
comes from RATE_LIMIT_STORAGE_URI, or, when that is unset, from TASK_BROKER_URL (see
core.config.rate_limit_storage), so one Redis setting is enough. The high-volume "default"
surface stays in memory on purpose: it exists to blunt abuse, not to be exact, and a Redis
round trip on every storefront read is not worth that.

If Redis is slow or down the limiter does not take the shop with it: connections time out
after a second, the limiter falls back to per-instance memory, and it switches back when
Redis answers again.
"""

import hashlib
import ipaddress
import os
import time
from collections.abc import Callable
from functools import cache, wraps
from inspect import signature
from typing import Any

from limits import RateLimitItem, parse
from limits.aio.storage import MemoryStorage, RedisStorage, Storage
from limits.aio.strategies import FixedWindowRateLimiter
from limits.errors import StorageError
from starlette.requests import Request
from starlette.responses import JSONResponse

from core.config import rate_limit_storage
from core.errors import ErrorDetail, ErrorResponse
from core.logging import get_logger
from core.security import InvalidTokenError, verify_token

log = get_logger("paintacles.rate_limit")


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
    return request.client.host if request.client else "127.0.0.1"


# Surfaces whose limits protect money or accounts (credential stuffing, card
# testing, checkout abuse, webhook floods), plus review writes, which feed the moderation queue
# a person has to read, gift messages, which end up in front of the owner and a recipient, and
# the public visit beacon, whose write a spread-out caller could
# otherwise multiply across serverless instances to inflate the tallies. These are the ones
# worth sharing.
SHARED_SURFACES = frozenset(
    {
        "auth",
        "checkout",
        "card",
        "card_ip",
        "webhooks",
        "promo",
        "review_write",
        "gift_write",
        "quote_write",
        "visits",
        "agent_public_read",
        "agent_read",
        "agent_write",
    }
)
KEY_PREFIX = "paintacles-rl"  # keeps our keys apart from anything else in the same Redis
REDIS_TIMEOUT_SECONDS = 1

# How long to wait before asking a dead Redis whether it is back, and the ceiling that
# delay doubles towards: recovery costs one probe per wait, not one per request.
PROBE_START_SECONDS = 1.0
PROBE_MAX_SECONDS = 30.0


@cache
def _item(text: str) -> RateLimitItem:
    """Parsed once per distinct limit string; `card_ip` is dynamic, so this is not static."""
    return parse(text)


class RateLimitExceeded(Exception):
    """The ceiling that fired. Carries the parsed limit so the handler can render both
    `meta.limit` and `Retry-After` without re-parsing anything."""

    item: RateLimitItem
    detail: str

    def __init__(self, item: RateLimitItem) -> None:
        super().__init__(str(item))
        self.item = item
        self.detail = str(item)


class Limiter:
    """One counter store and the decorators the routes attach.

    Deliberately small: `limits` performs the hit, this class decides which store it
    lands in, what happens when that store is unreachable, and how often to re-check.
    """

    _strategy: FixedWindowRateLimiter
    _key_prefix: str
    _fallback: FixedWindowRateLimiter | None
    enabled: bool
    _storage_dead: bool
    _next_probe: float
    _probe_delay: float

    def __init__(
        self,
        storage: Storage,
        *,
        key_prefix: str = "",
        fallback_to_memory: bool = False,
    ) -> None:
        self._strategy = FixedWindowRateLimiter(storage)
        self._key_prefix = key_prefix
        self._fallback = FixedWindowRateLimiter(MemoryStorage()) if fallback_to_memory else None
        self.enabled = True  # tests switch the limits off wholesale; see tests/conftest.py
        self._storage_dead = False
        self._next_probe = 0.0
        self._probe_delay = PROBE_START_SECONDS

    @property
    def storage(self) -> Storage:
        return self._strategy.storage

    def limit(
        self, value: str | Callable[[], str], key_func: Callable[[Request], str] | None = None
    ):
        """Per-route counter: the route's own name is part of the bucket."""
        return self._decorate(value, scope=None, key_func=key_func)

    def shared_limit(
        self,
        value: str | Callable[[], str],
        scope: str,
        key_func: Callable[[Request], str] | None = None,
    ):
        """One counter across every route that names the same scope. Our card routes carry
        an order id in their path, so without a shared scope each order would get its own
        allowance and a tester would only need more orders."""
        return self._decorate(value, scope=scope, key_func=key_func)

    def _decorate(
        self,
        value: str | Callable[[], str],
        *,
        scope: str | None,
        key_func: Callable[[Request], str] | None,
    ):
        keyfun = key_func or client_ip
        dynamic = callable(value)
        fixed_item = None if dynamic else _item(value)

        def decorate(func: Any) -> Any:
            """Wrap a route handler with dynamic or fixed rate limiting checks."""
            name, index = _request_parameter(func)
            bucket = scope or f"{func.__module__}.{func.__name__}"

            @wraps(func)
            async def wrapper(*args: Any, **kwargs: Any) -> Any:
                """Execute rate limiting check before invoking route handler."""
                if self.enabled:
                    request: Request = (
                        kwargs[name]
                        if name in kwargs
                        else (
                            args[index] if index is not None and index < len(args) else kwargs[name]
                        )
                    )
                    if callable(value):
                        limit_str = value()
                        item: RateLimitItem = _item(limit_str)
                    else:
                        item = fixed_item if fixed_item is not None else _item(value)
                    if not await self._hit(item, keyfun(request), bucket):
                        log.warning("rate limit %s exceeded at %s", item, bucket)
                        raise RateLimitExceeded(item)
                return await func(*args, **kwargs)

            return wrapper

        return decorate

    async def _hit(self, item: RateLimitItem, identifier: str, bucket: str) -> bool:
        """Attempt to consume a rate limit token and return True if allowed."""
        # The identifiers mirror the layout the old wrapper wrote (prefix, caller, scope),
        # so a deploy neither splits buckets nor leaves keys behind.
        identifiers = (identifier, bucket)
        if self._key_prefix:
            identifiers = (self._key_prefix, *identifiers)

        if self._fallback is None:
            return await self._strategy.hit(item, *identifiers)

        if self._storage_dead and not await self._recovered():
            return await self._fallback.hit(item, *identifiers)

        try:
            allowed = await self._strategy.hit(item, *identifiers)
        except StorageError:
            self._storage_dead = True
            self._next_probe = time.monotonic() + self._probe_delay
            log.warning("rate-limit storage unreachable; counting in memory until it returns")
            return await self._fallback.hit(item, *identifiers)

        self._probe_delay = PROBE_START_SECONDS
        return allowed

    async def _recovered(self) -> bool:
        """One health probe when the wait is up; the backoff doubles while Redis stays away."""
        now = time.monotonic()
        if now < self._next_probe:
            return False
        # Claim the probe before awaiting: concurrent requests must not all ping a dead Redis.
        self._next_probe = now + self._probe_delay
        if await self._strategy.storage.check():
            self._storage_dead = False
            self._probe_delay = PROBE_START_SECONDS
            log.info("rate-limit storage recovered; counting in Redis again")
            return True
        self._probe_delay = min(self._probe_delay * 2, PROBE_MAX_SECONDS)
        self._next_probe = now + self._probe_delay
        return False

    async def reset(self) -> None:
        """Clear this store (the test fixture calls it between cases)."""
        await self._strategy.storage.reset()
        if self._fallback is not None:
            await self._fallback.storage.reset()
        self._storage_dead = False
        self._probe_delay = PROBE_START_SECONDS
        self._next_probe = 0.0


def _request_parameter(func: Callable[..., Any]) -> tuple[str, int | None]:
    """Where the endpoint keeps its request, resolved once at decoration.

    Every limited route takes `request: Request` (the old wrapper refused to decorate one
    that did not), so this fails at import time, not on the first request.
    """
    for index, parameter in enumerate(signature(func).parameters.values()):
        if parameter.name in ("request", "websocket"):
            positional = parameter.kind in (
                parameter.POSITIONAL_ONLY,
                parameter.POSITIONAL_OR_KEYWORD,
            )
            return parameter.name, index if positional else None
    raise TypeError(
        f"{func.__module__}.{func.__name__} is rate limited but takes no request argument"
    )


def _async_uri(uri: str) -> str:
    """`limits` selects its async storage with the `async+` scheme."""
    return uri if uri.startswith("async+") else f"async+{uri}"


def build_limiters(storage_uri: str) -> tuple[Limiter, Limiter]:
    """(local, shared) limiters. Without a storage URI both are the same in-memory
    limiter, so nothing changes until Redis is configured."""
    local = Limiter(MemoryStorage())
    uri = storage_uri.strip()
    if not uri or uri.startswith("memory:"):
        return local, local
    shared = Limiter(
        RedisStorage(
            _async_uri(uri),
            implementation="redispy",  # redis is already a direct dependency
            wrap_exceptions=True,  # a dead Redis must raise StorageError, not fail the route
            # A hung Redis must not hang requests: fail fast, then fall back.
            socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
            socket_timeout=REDIS_TIMEOUT_SECONDS,
        ),
        key_prefix=KEY_PREFIX,
        fallback_to_memory=True,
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


def _agent_or_ip(request: Request) -> str:
    """Per-agent-token bucket for MCP routes.

    Keyed by token hash prefix so one agent's query volume does not throttle other agents,
    while unauthenticated or invalid tokens fall back to the client IP address.
    """
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer pnt_agent_"):
        token = header[7:].strip()
        return "agent:" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
    elif header.lower().startswith("bearer "):
        try:
            return "customer:" + verify_token(header[7:]).sub
        except InvalidTokenError:
            pass
    return client_ip(request)


LIMITS = {
    "auth": "10/minute",
    "checkout": "20/minute",
    "card": "10/minute",  # card entry/authorization, per customer: card-testing defence
    # The same routes per caller address, stacked on "card": a tester who rotates through fresh
    # accounts gets a new per-customer allowance each time but stays one address. Only counts
    # once the address is the caller's (see _card_ip_limit).
    "card_ip": "30/minute",
    "webhooks": "60/minute",
    # Trying discount codes, per customer: stops anyone guessing their way to a code.
    "promo": "20/minute",
    # Writing a review (submit, edit): per customer, so a shared address does not throttle
    # honest customers and one account cannot flood the moderation queue.
    "review_write": "10/minute",
    # Editing the gift message on a cart, per customer: it is free text that ends up in front
    # of staff and a stranger, so it is throttled well below the general allowance.
    "gift_write": "20/minute",
    # Submitting assisted-sales quotes (personalisation, bulk): per customer, stops queue/email spam.
    "quote_write": "10/hour",
    # The public visit beacon, per caller address: one source cannot inflate the daily tallies.
    "visits": "30/minute",
    "agent_public_read": "60/minute",
    "agent_read": "120/minute",
    "agent_write": "30/minute",
    "default": "200/minute",
}


_KEY_FUNCS: dict[str, Callable[[Request], str]] = {
    "card": _customer_or_ip,
    "promo": _customer_or_ip,
    "review_write": _customer_or_ip,
    "gift_write": _customer_or_ip,
    "quote_write": _customer_or_ip,
    "agent_read": _agent_or_ip,
    "agent_write": _agent_or_ip,
}

_NEVER_REACHED = "1000000/minute"


def _card_ip_limit() -> str:
    """The per-address card ceiling, evaluated per request.

    Without TRUSTED_PROXY_HEADER the address we see is the proxy's or gateway's own, so every
    customer would share one bucket and a per-address cap would be a shop-wide checkout outage.
    Until the edge header is configured the per-customer limit stands alone (the boot check
    says so) and this one is set out of reach."""
    return LIMITS["card_ip"] if os.getenv("TRUSTED_PROXY_HEADER", "").strip() else _NEVER_REACHED


_LIMIT_VALUES: dict[str, Callable[[], str]] = {"card_ip": _card_ip_limit}


# Counters are scoped by request path unless told otherwise, and the card routes carry an order
# or payment id in theirs: left alone, every order would get its own allowance and a tester
# would only need more orders. These surfaces count under one name across all their routes.
_NAMED_SCOPE = frozenset(
    {
        "card",
        "card_ip",
        "promo",
        "review_write",
        "gift_write",
        "quote_write",
        "agent_public_read",
        "agent_read",
        "agent_write",
    }
)


def limit(surface: str) -> Callable[..., Any]:
    chosen = shared_limiter if surface in SHARED_SURFACES else limiter
    value = _LIMIT_VALUES.get(surface) or LIMITS[surface]
    if surface in _NAMED_SCOPE:
        return chosen.shared_limit(value, scope=surface, key_func=_KEY_FUNCS.get(surface))
    return chosen.limit(value, key_func=_KEY_FUNCS.get(surface))


def _retry_after_seconds(exc: RateLimitExceeded) -> str:
    """Upper bound until the window resets (the limit's period); conservative on purpose."""
    return str(int(exc.item.get_expiry()))


async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    _ = request
    return JSONResponse(
        status_code=429,
        headers={"Retry-After": _retry_after_seconds(exc)},
        content=ErrorResponse(
            error=ErrorDetail(
                code="rate_limited",
                message="Too many requests — slow down and retry",
                meta={"limit": exc.detail},
            )
        ).model_dump(),
    )
