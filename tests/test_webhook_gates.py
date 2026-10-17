"""Inbound webhook gates: production fails closed, the test endpoint is a dev fixture."""

import hashlib
import hmac
import json

import pytest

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


# -- Printful: a shared token in the URL path, since Printful signs nothing -----------------------

PRINTFUL = "/api/v1/webhooks/printful"
PF_SECRET = "printful-pytest-secret-0123456789abcdef"


async def test_printful_without_a_secret_stays_open_outside_production(client, monkeypatch):
    monkeypatch.setenv("ENV", "local")
    monkeypatch.delenv("PRINTFUL_WEBHOOK_SECRET", raising=False)
    assert (await client.post(PRINTFUL, content=b"{}", headers=HEADERS)).status_code == 202


async def test_printful_without_a_secret_fails_closed_in_production(client, monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.delenv("PRINTFUL_WEBHOOK_SECRET", raising=False)
    response = await client.post(PRINTFUL, content=b"{}", headers=HEADERS)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unconfigured"


@pytest.mark.parametrize("env", ["local", "production"])
async def test_printful_needs_the_right_token_when_a_secret_is_set(client, monkeypatch, env):
    monkeypatch.setenv("ENV", env)
    monkeypatch.setenv("PRINTFUL_WEBHOOK_SECRET", PF_SECRET)
    # the old query string form no longer authenticates
    for url in (PRINTFUL, f"{PRINTFUL}/wrong", f"{PRINTFUL}?token={PF_SECRET}"):
        refused = await client.post(url, content=b"{}", headers=HEADERS)
        assert refused.status_code == 401, url
        assert refused.json()["error"]["code"] == "bad_webhook_signature"
    accepted = await client.post(f"{PRINTFUL}/{PF_SECRET}", content=b"{}", headers=HEADERS)
    assert accepted.status_code == 202


async def test_printful_secrets_can_overlap_during_a_rotation(client, monkeypatch):
    monkeypatch.setenv("PRINTFUL_WEBHOOK_SECRET", f"{PF_SECRET}, new-{PF_SECRET}")
    for token in (PF_SECRET, f"new-{PF_SECRET}"):
        response = await client.post(f"{PRINTFUL}/{token}", content=b"{}", headers=HEADERS)
        assert response.status_code == 202, token
    assert (await client.post(f"{PRINTFUL}/old", content=b"{}", headers=HEADERS)).status_code == 401


def test_the_printful_secret_is_redacted_from_logs_and_error_reports():
    from core.logging import redact
    from core.sentry import scrub_event

    line = f'POST {PRINTFUL}/{PF_SECRET} HTTP/1.1" 202'
    assert PF_SECRET not in redact(line) and "[Filtered]" in redact(line)
    event = scrub_event({"request": {"url": f"https://api.example.com{PRINTFUL}/{PF_SECRET}"}})
    assert PF_SECRET not in event["request"]["url"]


async def test_a_refused_printful_post_is_not_recorded(client, db, monkeypatch):
    from sqlalchemy import func, select

    from domains.webhooks.models import ProcessedEvent

    monkeypatch.setenv("PRINTFUL_WEBHOOK_SECRET", PF_SECRET)
    body = json.dumps({"provider": "test", "event_id": "never-1", "event_type": "t"}).encode()
    await client.post(PRINTFUL, content=body, headers=HEADERS)
    count = await db.scalar(select(func.count()).select_from(ProcessedEvent))
    assert count == 0  # the gate runs before anything is parsed or stored
