"""Flutterwave adapter plumbing: AES, token manager, HTTP client."""

import asyncio
import base64
import json

import httpx2
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from domains.payments.flutterwave.auth import FlutterwaveTokenManager
from domains.payments.flutterwave.client import (
    FlutterwaveRequestError,
    dumps,
    redact,
)
from domains.payments.flutterwave.crypto import AESEncryptor, EncryptionError
from shared.providers import (
    ProviderAuthError,
    ProviderError,
    ProviderNotFound,
    ProviderRateLimited,
)
from tests.flutterwave_fake import KEY_B64, FakeFlutterwave, err, make_settings, ok

# --- crypto -------------------------------------------------------------------


def _decrypt(token: str, nonce: str) -> str:
    key = base64.b64decode(KEY_B64)
    return AESGCM(key).decrypt(nonce.encode(), base64.b64decode(token), None).decode()


def test_encrypt_round_trip_and_shared_nonce():
    enc = AESEncryptor(KEY_B64)
    out = enc.encrypt_card("4242424242424242", "09", "32", "123")
    nonce = out["nonce"]
    assert len(nonce) == 12 and nonce.isalnum()
    assert _decrypt(out["encrypted_card_number"], nonce) == "4242424242424242"
    assert _decrypt(out["encrypted_expiry_month"], nonce) == "09"
    assert _decrypt(out["encrypted_expiry_year"], nonce) == "32"
    assert _decrypt(out["encrypted_cvv"], nonce) == "123"
    assert "4242" not in json.dumps(out)


def test_nonce_is_fresh_per_call_and_pin_encrypts():
    enc = AESEncryptor(KEY_B64)
    assert len({enc.generate_nonce() for _ in range(50)}) == 50
    pin = enc.encrypt_pin("1234")
    assert _decrypt(pin["encrypted_pin"], pin["nonce"]) == "1234"


@pytest.mark.parametrize("key", ["!!!", base64.b64encode(b"short").decode(), ""])
def test_bad_keys_rejected_without_echoing(key):
    with pytest.raises(EncryptionError) as exc:
        AESEncryptor(key)
    assert key not in str(exc.value) or key == ""


def test_bad_inputs_rejected():
    enc = AESEncryptor(KEY_B64)
    with pytest.raises(EncryptionError):
        enc.encrypt("", "abcdefghijkl")
    with pytest.raises(EncryptionError):
        enc.encrypt("x", "short")
    with pytest.raises(EncryptionError):
        enc.encrypt("x", "abcdefghij!l")


# --- token manager ----------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_token_cached_then_refreshed_inside_margin():
    fake, clock = FakeFlutterwave(), Clock()
    settings, _, _ = fake.build()
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(fake))
    tokens = FlutterwaveTokenManager(settings, http, clock=clock)
    assert await tokens.get_token() == "tok-1"
    clock.now += 500  # 100s left: still valid
    assert await tokens.get_token() == "tok-1"
    clock.now += 45  # 55s left: inside the 60s margin
    assert await tokens.get_token() == "tok-2"
    assert tokens.fetch_count == 2


async def test_concurrent_callers_trigger_one_refresh():
    fake = FakeFlutterwave()
    _, tokens, _ = fake.build()
    results = await asyncio.gather(*(tokens.get_token() for _ in range(20)))
    assert set(results) == {"tok-1"} and fake.token_requests == 1


async def test_bad_credentials_raise_auth_error_without_secret():
    fake = FakeFlutterwave()
    fake.token_status = 401
    _, tokens, _ = fake.build()
    with pytest.raises(ProviderAuthError) as exc:
        await tokens.get_token()
    assert "test-client-secret" not in str(exc.value)


async def test_invalidate_forces_refresh():
    fake = FakeFlutterwave()
    _, tokens, _ = fake.build()
    await tokens.get_token()
    tokens.invalidate()
    assert await tokens.get_token() == "tok-2"


# --- client ---------------------------------------------------------------------


async def test_headers_and_idempotency_key_on_post():
    fake = FakeFlutterwave()
    fake.on("POST", "/customers", ok({"id": "cus_1"}, 201))
    _, _, client = fake.build(scenario_key="scenario:no_auth&issuer:approved")
    await client.request(
        "POST", "/customers", json_body={"email": "a@b.co"}, idempotency_key="cust:0123456789ab"
    )
    req = fake.requests[0]
    assert req.headers["Authorization"] == "Bearer tok-1"
    assert req.headers["X-Idempotency-Key"] == "cust:0123456789ab"
    assert len(req.headers["X-Trace-Id"]) >= 12
    assert req.headers["X-Scenario-Key"] == "scenario:no_auth&issuer:approved"


async def test_scenario_header_is_never_sent_outside_sandbox():
    fake = FakeFlutterwave()
    fake.on("GET", "/charges/chg_1", ok({"id": "chg_1"}))
    # Even a hand-built production settings object that carries a scenario key must not send it.
    _, _, client = fake.build(scenario_key="scenario:no_auth&issuer:approved", env="production")
    await client.request("GET", "/charges/chg_1")
    assert "X-Scenario-Key" not in fake.requests[0].headers


async def test_no_scenario_header_when_unset():
    fake = FakeFlutterwave()
    fake.on("GET", "/charges/chg_1", ok({"id": "chg_1"}))
    _, _, client = fake.build()
    await client.request("GET", "/charges/chg_1")
    assert "X-Scenario-Key" not in fake.requests[0].headers


async def test_post_requires_a_valid_idempotency_key():
    fake = FakeFlutterwave()
    _, _, client = fake.build()
    with pytest.raises(ValueError):
        await client.request("POST", "/charges", json_body={})
    with pytest.raises(ValueError):
        await client.request("POST", "/charges", json_body={}, idempotency_key="short")
    assert fake.requests == []


async def test_5xx_retries_with_same_key_then_succeeds():
    fake = FakeFlutterwave()
    calls = {"n": 0}

    def flaky(request, body):
        calls["n"] += 1
        return err(503, "10500") if calls["n"] < 3 else ok({"id": "chg_1"}, 201)

    fake.on("POST", "/charges", flaky)
    _, _, client = fake.build()
    out = await client.request(
        "POST", "/charges", json_body={}, idempotency_key="charge:abcdef123456"
    )
    assert out["data"]["id"] == "chg_1" and calls["n"] == 3
    keys = {r.headers["X-Idempotency-Key"] for r in fake.requests}
    assert keys == {"charge:abcdef123456"}


async def test_single_attempt_does_not_retry():
    fake = FakeFlutterwave()
    fake.on("GET", "/charges/chg_1", lambda r, b: err(503, "10500"))
    _, _, client = fake.build()
    with pytest.raises(ProviderError):
        await client.request("GET", "/charges/chg_1", max_attempts=1)
    assert len(fake.requests) == 1


async def test_transport_error_retries_then_raises_without_leaking():
    fake = FakeFlutterwave()

    def boom(request, body):
        raise httpx2.ConnectError("net down", request=request)

    fake.on("GET", "/charges/chg_1", boom)
    _, _, client = fake.build()
    with pytest.raises(ProviderError) as exc:
        await client.request("GET", "/charges/chg_1")
    assert len(fake.requests) == 3 and "trace=" in str(exc.value)


async def test_401_refreshes_token_once():
    fake = FakeFlutterwave()
    state = {"n": 0}

    def handler(request, body):
        state["n"] += 1
        if request.headers["Authorization"] == "Bearer tok-1":
            return err(401, "10401")
        return ok({"id": "chg_1"})

    fake.on("GET", "/charges/chg_1", handler)
    _, _, client = fake.build()
    out = await client.request("GET", "/charges/chg_1")
    assert out["data"]["id"] == "chg_1" and fake.token_requests == 2


async def test_persistent_401_raises_auth_error():
    fake = FakeFlutterwave()
    fake.on("GET", "/charges/chg_1", lambda r, b: err(401, "10401"))
    _, _, client = fake.build()
    with pytest.raises(ProviderAuthError):
        await client.request("GET", "/charges/chg_1")
    assert fake.token_requests == 2  # one refresh, then give up


async def test_status_mapping_429_404_400():
    fake = FakeFlutterwave()
    fake.on("GET", "/a", lambda r, b: httpx2.Response(429, headers={"Retry-After": "7"}, json={}))
    fake.on("GET", "/b", lambda r, b: err(404, "10404"))
    fake.on(
        "GET",
        "/c",
        lambda r, b: err(400, "1137400", "CLIENT_ENCRYPTION_ERROR", "Unable to decrypt"),
    )
    _, _, client = fake.build()
    with pytest.raises(ProviderRateLimited) as rl:
        await client.request("GET", "/a")
    assert rl.value.retry_after == 7.0
    with pytest.raises(ProviderNotFound):
        await client.request("GET", "/b")
    with pytest.raises(FlutterwaveRequestError) as bad:
        await client.request("GET", "/c")
    assert bad.value.code == "1137400" and bad.value.status_code == 400


def test_decimal_amounts_serialize_exactly_and_unsafe_ones_refuse():
    from decimal import Decimal

    assert dumps({"amount": Decimal("19.99")}) == b'{"amount":19.99}'
    assert dumps({"amount": Decimal("49.00")}) == b'{"amount":49.0}'
    with pytest.raises(ValueError):
        dumps({"amount": Decimal("0.1000000000000000000001")})


def test_redact_strips_secrets_and_stringifies_decimals():
    from decimal import Decimal

    out = redact(
        {
            "nonce": "n",
            "pin": {"encrypted_pin": "x", "nonce": "n"},
            "card": {"encrypted_card_number": "x", "last4": "4242"},
            "amount": Decimal("1.50"),
            "list": [{"cvv": "123", "ok": 1}],
        }
    )
    assert out["nonce"] == "[redacted]" and out["pin"] == "[redacted]"
    assert out["card"] == {"encrypted_card_number": "[redacted]", "last4": "4242"}
    assert out["amount"] == "1.50" and out["list"][0] == {"cvv": "[redacted]", "ok": 1}
    json.dumps(out)  # JSON-safe for JSONB storage


def test_make_settings_helper_is_consistent():
    assert make_settings().base_url == "https://flw.test"
