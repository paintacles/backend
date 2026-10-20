"""One Redis setting is enough: rate limits reuse TASK_BROKER_URL unless told otherwise.

The resolver returns the variable it used, never the URL (URLs carry passwords).
"""

from pathlib import Path

import pytest

from core.config import DEFAULT_BROKER_URL, broker_url, rate_limit_storage

UPSTASH = "rediss://default:s3cret@eu1-example-12345.upstash.io:6379"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("RATE_LIMIT_STORAGE_URI", raising=False)
    monkeypatch.delenv("TASK_BROKER_URL", raising=False)


def test_nothing_configured_means_memory():
    assert rate_limit_storage() == ("", "memory")


def test_the_task_broker_url_is_reused(monkeypatch):
    monkeypatch.setenv("TASK_BROKER_URL", UPSTASH)
    assert rate_limit_storage() == (UPSTASH, "TASK_BROKER_URL")


def test_plain_redis_to_a_real_host_is_reused_too(monkeypatch):
    monkeypatch.setenv("TASK_BROKER_URL", "redis://redis.internal.example:6379/2")
    assert rate_limit_storage() == ("redis://redis.internal.example:6379/2", "TASK_BROKER_URL")


@pytest.mark.parametrize(
    "broker",
    [
        "redis://localhost:6379/0",  # the .env.example default
        "redis://127.0.0.1:6379/0",
        "redis://[::1]:6379/0",
        "rediss://LOCALHOST:6379",
        "redis://0.0.0.0:6379",
    ],
)
def test_a_local_broker_is_not_shared_storage(monkeypatch, broker):
    monkeypatch.setenv("TASK_BROKER_URL", broker)
    assert rate_limit_storage() == ("", "memory")


@pytest.mark.parametrize(
    "broker",
    ["", "   ", "amqp://broker.example/", "not a url", "redis://", "sqs://queue"],
)
def test_anything_that_is_not_a_redis_url_to_a_host_is_ignored(monkeypatch, broker):
    monkeypatch.setenv("TASK_BROKER_URL", broker)
    assert rate_limit_storage() == ("", "memory")


def test_an_explicit_setting_wins_over_the_broker(monkeypatch):
    monkeypatch.setenv("TASK_BROKER_URL", UPSTASH)
    monkeypatch.setenv("RATE_LIMIT_STORAGE_URI", "rediss://default:other@limits.example:6379")
    uri, source = rate_limit_storage()
    assert source == "RATE_LIMIT_STORAGE_URI" and "limits.example" in uri


def test_memory_forces_per_process_counters_even_with_a_broker(monkeypatch):
    monkeypatch.setenv("TASK_BROKER_URL", UPSTASH)
    monkeypatch.setenv("RATE_LIMIT_STORAGE_URI", "memory://")
    assert rate_limit_storage() == ("memory://", "RATE_LIMIT_STORAGE_URI")
    from core.rate_limit import build_limiters

    local, shared = build_limiters("memory://")
    assert shared is local  # and the limiter really does stay in memory


def test_the_source_never_contains_the_secret(monkeypatch):
    monkeypatch.setenv("TASK_BROKER_URL", UPSTASH)
    assert "s3cret" not in rate_limit_storage()[1]


def test_the_limiter_is_built_from_the_resolved_url(monkeypatch):
    """What the app does at import, with a broker URL and no explicit setting."""
    from core import rate_limit

    monkeypatch.setenv("TASK_BROKER_URL", "redis://redis.example.invalid:6379/0")
    uri, source = rate_limit_storage()
    local, shared = rate_limit.build_limiters(uri)
    assert source == "TASK_BROKER_URL" and shared is not local  # a separate, Redis-backed one


# --- one Redis, however many settings name it ---------------------------------------


def test_the_same_url_in_both_settings_is_one_redis(monkeypatch):
    monkeypatch.setenv("TASK_BROKER_URL", UPSTASH)
    monkeypatch.setenv("RATE_LIMIT_STORAGE_URI", UPSTASH)
    assert rate_limit_storage() == (UPSTASH, "TASK_BROKER_URL")  # not reported as a second Redis


@pytest.mark.parametrize(
    ("broker", "explicit"),
    [
        # host case, trailing slash, omitted default port, omitted default database
        ("rediss://default:pw@HOST.upstash.io:6379/0", "rediss://default:pw@host.upstash.io"),
        ("rediss://default:pw@host.upstash.io:6379/0", "rediss://default:pw@host.upstash.io/"),
        ("redis://cache.example/0", "redis://cache.example:6379"),
        ("redis://cache.example", "redis://cache.example:6379/0"),
        ("rediss://default:p%40ss@host.example:6379", "rediss://default:p%40ss@host.example:6379/"),
    ],
)
def test_different_spellings_of_the_same_server_are_still_one_redis(monkeypatch, broker, explicit):
    monkeypatch.setenv("TASK_BROKER_URL", broker)
    monkeypatch.setenv("RATE_LIMIT_STORAGE_URI", explicit)
    assert rate_limit_storage() == (broker, "TASK_BROKER_URL")


@pytest.mark.parametrize(
    "explicit",
    [
        "rediss://default:s3cret@eu1-example-12345.upstash.io:6379/1",  # another database
        "redis://default:s3cret@eu1-example-12345.upstash.io:6379",  # no TLS: another endpoint
        "rediss://default:different@eu1-example-12345.upstash.io:6379",  # another credential
        "rediss://default:s3cret@eu1-example-12345.upstash.io:6380",  # another port
        "rediss://default:s3cret@other-host.upstash.io:6379",  # another server
    ],
)
def test_genuinely_different_redis_is_not_collapsed(monkeypatch, explicit):
    monkeypatch.setenv("TASK_BROKER_URL", UPSTASH)
    monkeypatch.setenv("RATE_LIMIT_STORAGE_URI", explicit)
    assert rate_limit_storage() == (explicit, "RATE_LIMIT_STORAGE_URI")


def test_an_explicit_setting_equal_to_a_local_broker_is_still_what_you_asked_for(monkeypatch):
    monkeypatch.setenv("TASK_BROKER_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("RATE_LIMIT_STORAGE_URI", "redis://localhost:6379/0")
    assert rate_limit_storage() == ("redis://localhost:6379/0", "RATE_LIMIT_STORAGE_URI")


# --- the queue's URL is decided in one place -------------------------------------------


def test_broker_url_has_one_default_and_honors_the_setting(monkeypatch):
    assert broker_url() == DEFAULT_BROKER_URL == "redis://localhost:6379/0"
    monkeypatch.setenv("TASK_BROKER_URL", "  " + UPSTASH + "  ")
    assert broker_url() == UPSTASH  # whitespace from a pasted value is harmless
    monkeypatch.setenv("TASK_BROKER_URL", "   ")
    assert broker_url() == DEFAULT_BROKER_URL


def test_the_queue_modules_take_the_url_from_config_not_from_the_environment():
    """Reading the variable (and repeating its default) in several modules is how the
    rate limiter and the queue could end up on different Redis. Only config reads it."""
    from workers import taskiq_app

    root = Path(__file__).parent.parent
    offenders = [
        str(path.relative_to(root))
        for path in list((root / "workers").rglob("*.py")) + list((root / "domains").rglob("*.py"))
        if "TASK_BROKER_URL" in path.read_text()
    ]
    assert offenders == []
    assert taskiq_app.BROKER_URL == broker_url()
