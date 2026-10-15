"""Rate-limit bucket key: the socket peer by default, a trusted proxy header on opt-in.

Behind a gateway every caller shares the proxy's socket address, so one busy
customer would exhaust the limit for the whole shop. The forwarded header is only
believed when the operator says a proxy sets it.
"""

import pytest
from starlette.requests import Request

from core.rate_limit import client_ip


def _request(headers: dict[str, str] | None = None, peer: str = "10.0.0.1") -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
            "client": (peer, 5000),
        }
    )


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_HEADER", raising=False)
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)


def test_default_is_the_socket_peer_and_ignores_forwarded_headers():
    request = _request({"X-Forwarded-For": "203.0.113.9"})
    assert client_ip(request) == "10.0.0.1"


def test_trusted_single_value_header(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "CF-Connecting-IP")
    assert client_ip(_request({"CF-Connecting-IP": "203.0.113.9"})) == "203.0.113.9"


def test_chain_uses_the_entry_our_own_proxy_recorded(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Forwarded-For")
    # A client can prepend anything; only the right-most entries are written by our edge.
    spoofed = {"X-Forwarded-For": "1.1.1.1, 203.0.113.9"}
    assert client_ip(_request(spoofed)) == "203.0.113.9"
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    chain = {"X-Forwarded-For": "1.1.1.1, 203.0.113.9, 198.51.100.4"}
    assert client_ip(_request(chain)) == "203.0.113.9"


def test_short_chain_uses_the_leftmost_entry(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Forwarded-For")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "3")
    assert client_ip(_request({"X-Forwarded-For": "203.0.113.9"})) == "203.0.113.9"


@pytest.mark.parametrize("value", ["", "not-an-ip", "999.1.1.1", "evil, ,"])
def test_missing_or_garbage_header_falls_back_to_the_peer(monkeypatch, value):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Forwarded-For")
    headers = {"X-Forwarded-For": value} if value else {}
    assert client_ip(_request(headers)) == "10.0.0.1"


def test_ipv6_is_normalized(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Real-IP")
    assert client_ip(_request({"X-Real-IP": "2001:DB8::1"})) == "2001:db8::1"


def test_bad_hops_value_defaults_to_one(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Forwarded-For")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "many")
    assert client_ip(_request({"X-Forwarded-For": "1.1.1.1, 203.0.113.9"})) == "203.0.113.9"


async def _login_burst(client, ip: str, n: int) -> list[int]:
    codes = []
    for _ in range(n):
        r = await client.post(
            "/api/v1/customers/login",
            json={"email": "nobody@example.com", "password": "wrong-password-1"},
            headers={"X-Forwarded-For": ip},
        )
        codes.append(r.status_code)
    return codes


async def test_callers_get_separate_buckets_once_the_proxy_header_is_trusted(
    client, rate_limits_on, monkeypatch
):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Forwarded-For")
    noisy = await _login_burst(client, "203.0.113.1", 12)
    assert 429 in noisy  # the noisy caller is limited ...
    quiet = await _login_burst(client, "203.0.113.2", 1)
    assert quiet == [401]  # ... and a different caller is not


async def test_without_trust_one_noisy_caller_exhausts_the_shared_bucket(client, rate_limits_on):
    await _login_burst(client, "203.0.113.1", 12)
    other = await _login_burst(client, "203.0.113.2", 1)
    # The forwarded header is ignored, so both share the peer's bucket (the failure
    # mode TRUSTED_PROXY_HEADER exists to remove).
    assert other == [429]
