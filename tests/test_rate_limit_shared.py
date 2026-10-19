"""Rate limits shared through Redis, proven against a real redis-server.

On serverless every instance has its own memory, so in-memory counters let a caller
spread across instances through. These tests run two independent "instances" (two
limiter pairs built exactly as the app builds them) against one Redis and check the
sensitive surfaces count together, the high-volume one stays local, and Redis
trouble degrades the limits instead of the shop.
"""

import asyncio
import shutil
import signal
import socket
import subprocess
import time

import httpx2
import pytest
import redis as redis_lib
from fastapi import FastAPI, Request
from slowapi.errors import RateLimitExceeded

from core import rate_limit
from core.rate_limit import build_limiters, rate_limit_handler

pytestmark = pytest.mark.skipif(shutil.which("redis-server") is None, reason="needs redis-server")


class RedisServer:
    def __init__(self) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.proc: subprocess.Popen | None = None

    @property
    def url(self) -> str:
        return f"redis://127.0.0.1:{self.port}/0"

    def start(self) -> None:
        self.proc = subprocess.Popen(
            ["redis-server", "--port", str(self.port), "--save", "", "--appendonly", "no"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        client = redis_lib.Redis(port=self.port, socket_connect_timeout=0.2)
        for _ in range(50):
            try:
                if client.ping():
                    client.flushall()
                    return
            except redis_lib.RedisError:
                time.sleep(0.1)
        raise RuntimeError("redis-server did not start")

    def stop(self) -> None:
        if self.proc is not None:
            self.proc.terminate()
            self.proc.wait(timeout=5)
            self.proc = None


@pytest.fixture
def server():
    srv = RedisServer()
    srv.start()
    yield srv
    srv.stop()


def make_instance(uri: str, per_minute: int = 3) -> tuple[httpx2.AsyncClient, object, object]:
    """One serverless instance: its own app and its own limiters, same configuration."""
    local, shared = build_limiters(uri)
    app = FastAPI()
    app.state.limiter = local
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)  # type: ignore[arg-type]

    @app.get("/sensitive")
    @shared.limit(f"{per_minute}/minute")
    async def sensitive(request: Request):
        _ = request
        return {"ok": True}

    @app.get("/browse")
    @local.limit(f"{per_minute}/minute")
    async def browse(request: Request):
        _ = request
        return {"ok": True}

    client = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://test")
    return client, local, shared


async def hit(client, path="/sensitive", who="203.0.113.7") -> int:
    r = await client.get(path, headers={"X-Forwarded-For": who})
    return r.status_code


@pytest.fixture(autouse=True)
def _trust_forwarded_for(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Forwarded-For")


async def test_without_a_storage_uri_nothing_changes():
    for uri in ("", "   ", "memory://"):
        local, shared = build_limiters(uri)
        assert shared is local


async def test_instances_count_a_caller_together_through_redis(server):
    a, _, _ = make_instance(server.url)
    b, _, _ = make_instance(server.url)
    # Three allowed in total, however the caller's requests are spread across instances.
    assert [await hit(a), await hit(b), await hit(a)] == [200, 200, 200]
    assert await hit(b) == 429
    assert await hit(a) == 429
    # ...and another caller is unaffected.
    assert await hit(a, who="203.0.113.99") == 200


async def test_the_same_traffic_on_memory_slips_through(server):
    a, _, _ = make_instance("")
    b, _, _ = make_instance("")
    first = [await hit(a) for _ in range(3)]
    second = [await hit(b) for _ in range(3)]
    # Each instance lets its own three through: six requests, no 429. This is exactly
    # what shared storage exists to prevent.
    assert first == second == [200, 200, 200]


async def test_the_high_volume_surface_stays_per_instance(server):
    a, _, _ = make_instance(server.url)
    b, _, _ = make_instance(server.url)
    assert [await hit(a, "/browse") for _ in range(3)] == [200, 200, 200]
    assert await hit(a, "/browse") == 429
    assert await hit(b, "/browse") == 200  # instance B has its own count, by design
    keys = redis_lib.Redis(port=server.port).keys("*")
    assert not any(b"browse" in k for k in keys)  # nothing for it is stored in Redis


async def test_keys_carry_our_prefix(server):
    a, _, _ = make_instance(server.url)
    await hit(a)
    keys = redis_lib.Redis(port=server.port).keys("*")
    assert keys and all(b"LIMITER/paintacles-rl/" in k for k in keys), keys


async def test_a_redis_outage_degrades_to_per_instance_limits_and_recovers(server):
    a, _, shared = make_instance(server.url, per_minute=3)
    assert await hit(a) == 200
    server.stop()

    started = time.monotonic()
    codes = [await hit(a, who="203.0.113.50") for _ in range(4)]
    elapsed = time.monotonic() - started
    # Requests keep being served and keep being limited (in memory) while Redis is gone,
    # and the dead connection costs about one timeout, not one per request.
    assert codes == [200, 200, 200, 429]
    assert elapsed < rate_limit.REDIS_TIMEOUT_SECONDS * 4 + 2
    assert shared._storage_dead is True

    server.start()
    # The limiter re-probes Redis on an exponential backoff (1s, 2s, 4s ... capped near
    # 32s), so recovery is a matter of time, not of request count.
    deadline = time.monotonic() + 40
    i = 0
    while shared._storage_dead and time.monotonic() < deadline:
        i += 1
        await hit(a, who=f"198.51.100.{i % 250}")
        await asyncio.sleep(0.25)
    assert shared._storage_dead is False, "the limiter never went back to Redis"
    assert [await hit(a, who="203.0.113.60") for _ in range(4)] == [200, 200, 200, 429]
    assert redis_lib.Redis(port=server.port).keys("*")  # counting in Redis again


async def test_a_hung_redis_costs_a_timeout_not_the_request():
    """A server that accepts connections and never answers is worse than a dead one:
    without client timeouts every limited request would block until the platform
    kills it. The alarm turns a regression into a failure instead of a hung suite."""

    def _hung(signum, frame):
        raise TimeoutError("limiter blocked on an unresponsive Redis (no client timeout?)")

    with socket.socket() as hole:
        hole.bind(("127.0.0.1", 0))
        hole.listen(16)  # the kernel completes handshakes; nothing ever reads or replies
        uri = f"redis://127.0.0.1:{hole.getsockname()[1]}/0"
        a, _, shared = make_instance(uri)
        previous = signal.signal(signal.SIGALRM, _hung)
        signal.alarm(25)
        try:
            started = time.monotonic()
            codes = [await hit(a, who="203.0.113.70") for _ in range(4)]
            elapsed = time.monotonic() - started
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
    assert codes == [200, 200, 200, 429]  # served, and still limited, from memory
    assert elapsed < 12, elapsed
    assert shared._storage_dead is True


def test_limit_picks_the_shared_limiter_only_for_sensitive_surfaces(monkeypatch):
    chosen: list[str] = []
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Forwarded-For")

    class Recorder:
        def __init__(self, name: str) -> None:
            self.name = name

        def limit(self, value, key_func=None):
            chosen.append(f"{self.name}:{value() if callable(value) else value}")
            return lambda fn: fn

        def shared_limit(self, value, scope, key_func=None):
            chosen.append(f"{self.name}:{value() if callable(value) else value}@{scope}")
            return lambda fn: fn

    monkeypatch.setattr(rate_limit, "limiter", Recorder("local"))
    monkeypatch.setattr(rate_limit, "shared_limiter", Recorder("shared"))
    for surface in ("auth", "checkout", "card", "card_ip", "webhooks", "promo", "default"):
        rate_limit.limit(surface)
    assert chosen == [
        "shared:10/minute",
        "shared:20/minute",
        "shared:10/minute@card",
        "shared:30/minute@card_ip",
        "shared:60/minute",
        "shared:20/minute@promo",
        "local:200/minute",
    ]


def test_every_limited_surface_is_deliberately_placed():
    assert set(rate_limit.LIMITS) - rate_limit.SHARED_SURFACES == {"default"}


def test_tls_redis_urls_are_understood_by_the_limits_library():
    # Upstash's connection string is rediss:// (TLS); make sure the library accepts it.
    from limits.storage import SCHEMES

    assert "rediss" in SCHEMES and "redis" in SCHEMES
