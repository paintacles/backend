"""Inbound webhook gates: production fails closed, the test endpoint is a dev fixture."""

import hashlib
import hmac
import json

SECRET = "printify-pytest-secret"
BODY = json.dumps({"provider": "test", "event_id": "e1", "event_type": "test"}).encode()
HEADERS = {"Content-Type": "application/json"}


def sign(raw: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


async def test_printify_without_a_secret_stays_open_outside_production(client, monkeypatch):
    monkeypatch.setenv("ENV", "local")
    monkeypatch.delenv("PRINTIFY_WEBHOOK_SECRET", raising=False)
    response = await client.post("/api/v1/webhooks/printify", content=b"{}", headers=HEADERS)
    assert response.status_code == 202


async def test_printify_without_a_secret_fails_closed_in_production(client, monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.delenv("PRINTIFY_WEBHOOK_SECRET", raising=False)
    response = await client.post("/api/v1/webhooks/printify", content=b"{}", headers=HEADERS)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unconfigured"


async def test_printify_with_a_secret_checks_the_signature_in_production(client, monkeypatch):
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("PRINTIFY_WEBHOOK_SECRET", SECRET)
    bad = await client.post(
        "/api/v1/webhooks/printify", content=b"{}", headers={**HEADERS, "X-Pfy-Signature": "x"}
    )
    assert bad.status_code == 401
    good = await client.post(
        "/api/v1/webhooks/printify",
        content=b"{}",
        headers={**HEADERS, "X-Pfy-Signature": sign(b"{}")},
    )
    assert good.status_code == 202


async def test_the_test_endpoint_exists_outside_production_only(client, monkeypatch):
    monkeypatch.setenv("ENV", "local")
    assert (
        await client.post("/api/v1/webhooks/test", content=BODY, headers=HEADERS)
    ).status_code == 202
    monkeypatch.setenv("ENV", "production")
    response = await client.post("/api/v1/webhooks/test", content=BODY, headers=HEADERS)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "unknown_provider"
