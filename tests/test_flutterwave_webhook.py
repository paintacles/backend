"""POST /webhooks/flutterwave: signature gate, dedupe, fetch-and-confirm dispatch."""

import base64
import hashlib
import hmac
import json

import pytest
from sqlalchemy import func, select

from domains.payments.providers import ChargeResult
from domains.webhooks.models import ProcessedEvent
from tests.support import make_order, pay_body, register

SECRET = "whsec_pytest_secret"
KEY = base64.b64encode(b"k" * 32).decode()


@pytest.fixture(autouse=True)
def _flutterwave_env(monkeypatch):
    for name, value in {
        "ENV": "local",
        "FLUTTERWAVE_ENV": "sandbox",
        "FLUTTERWAVE_REDIRECT_URL": "https://shop.example.com/return",
        "FLUTTERWAVE_SANDBOX_CLIENT_ID": "cid",
        "FLUTTERWAVE_SANDBOX_CLIENT_SECRET": "csecret",
        "FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS": KEY,
        "FLUTTERWAVE_SANDBOX_WEBHOOK_SECRET": SECRET,
    }.items():
        monkeypatch.setenv(name, value)


def sign(body: bytes, secret: str = SECRET) -> str:
    return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()


async def post(client, payload: dict | bytes, signature: str | None = "auto"):
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if signature == "auto":
        headers["flutterwave-signature"] = sign(raw)
    elif signature is not None:
        headers["flutterwave-signature"] = signature
    return await client.post("/api/v1/webhooks/flutterwave", content=raw, headers=headers)


def charge_event(txn, wid="wbk_1", **data):
    return {
        "webhook_id": wid,
        "timestamp": 1735116884019,
        "type": "charge.completed",
        "data": {"id": txn.provider_ref, "reference": txn.reference, "status": "succeeded", **data},
    }


async def _awaiting_3ds(client, db, scripted, admin_headers):
    from tests.test_payments_async import REDIRECT, _txn

    h = await register(client)
    scripted.next_charge = [ChargeResult(status="requires_action", next_action=REDIRECT)]
    order = await make_order(client, h, admin_headers)
    await client.post(f"/api/v1/payments/orders/{order['id']}/pay", json=pay_body(), headers=h)
    return h, order, await _txn(db)


async def _event_count(db) -> int:
    return await db.scalar(select(func.count()).select_from(ProcessedEvent)) or 0


async def test_signed_event_confirms_payment_and_replay_is_deduped(
    client, db, admin_headers, scripted
):
    h, order, txn = await _awaiting_3ds(client, db, scripted, admin_headers)
    scripted.settle(txn.provider_ref)
    r = await post(client, charge_event(txn))
    assert r.status_code == 200 and r.json()["applied"] is True
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"

    again = await post(client, charge_event(txn))
    assert again.status_code == 200 and again.json() == {
        "applied": False,
        "note": "duplicate acknowledged",
    }
    assert await _event_count(db) == 1
    # the id spelling in the prose docs ("id") is accepted too
    legacy = charge_event(txn)
    legacy["id"] = legacy.pop("webhook_id")
    assert (await post(client, legacy)).json()["note"] == "duplicate acknowledged"


async def test_bad_or_missing_signature_is_401_and_writes_nothing(
    client, db, admin_headers, scripted
):
    h, order, txn = await _awaiting_3ds(client, db, scripted, admin_headers)
    scripted.settle(txn.provider_ref)
    body = json.dumps(charge_event(txn)).encode()
    for sig in (None, "", "garbage", sign(body, "wrong-secret"), sign(b"other body")):
        r = await post(client, body, signature=sig)
        assert r.status_code == 401 and r.json()["error"]["code"] == "bad_webhook_signature", sig
    assert await _event_count(db) == 0
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "pending_payment"


async def test_tampered_body_with_valid_old_signature_rejected(client, db, admin_headers, scripted):
    _h, _order, txn = await _awaiting_3ds(client, db, scripted, admin_headers)
    original = json.dumps(charge_event(txn)).encode()
    tampered = original.replace(b"succeeded", b"succeedee")
    r = await post(client, tampered, signature=sign(original))
    assert r.status_code == 401


async def test_unsigned_route_is_closed_when_unconfigured(client, monkeypatch):
    monkeypatch.delenv("FLUTTERWAVE_SANDBOX_WEBHOOK_SECRET")
    r = await post(client, {"type": "charge.completed"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "provider_unconfigured"


async def test_payload_claims_are_not_trusted(client, db, admin_headers, scripted):
    """A signed event says 'succeeded' but the provider says the charge is still pending."""
    h, order, txn = await _awaiting_3ds(client, db, scripted, admin_headers)
    r = await post(client, charge_event(txn))  # provider book: still pending
    assert r.status_code == 200
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "pending_payment"


async def test_provider_outage_answers_non_200_so_flutterwave_retries(
    client, db, admin_headers, scripted
):
    _h, _order, txn = await _awaiting_3ds(client, db, scripted, admin_headers)
    scripted.settle(txn.provider_ref)
    scripted.fetch_fails = True
    r = await post(client, charge_event(txn))
    assert r.status_code == 503 and r.json()["error"]["code"] == "provider_unavailable"
    assert await _event_count(db) == 0  # not recorded: the retry must be processed, not deduped
    scripted.fetch_fails = False
    assert (await post(client, charge_event(txn))).json()["applied"] is True


async def test_unknown_charge_and_unknown_type_are_acknowledged(client, db, scripted):
    r = await post(
        client,
        {
            "webhook_id": "w1",
            "type": "charge.completed",
            "data": {"id": "chg_x", "reference": "r-1"},
        },
    )
    assert r.status_code == 200 and r.json()["applied"] is False and "sweep" in r.json()["note"]
    r = await post(client, {"webhook_id": "w2", "type": "transfer.disburse", "data": {"id": "t1"}})
    assert r.status_code == 200 and r.json()["applied"] is False and "ignored" in r.json()["note"]
    r = await post(client, {"nonsense": True})
    assert r.status_code == 200 and r.json()["applied"] is False
    assert await _event_count(db) == 3


async def test_refund_completed_event_settles_pending_refund(client, db, admin_headers, scripted):
    from tests.test_payments_async import _paid, _refund, _txn, bind_admin

    bind_admin(admin_headers)
    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers)
    await _refund(client, h, pay["id"], 1000)
    t = await _txn(db, "refund")
    scripted.settle_refund(t.provider_ref)
    r = await post(
        client, {"webhook_id": "wbk_r", "type": "refund.completed", "data": {"id": t.provider_ref}}
    )
    assert r.status_code == 200 and r.json()["applied"] is True
    assert (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "partially_refunded"


async def test_body_must_be_json_object(client):
    raw = b"not json"
    r = await post(client, raw)
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_webhook_body"
    r = await post(client, b"[1,2]")
    assert r.status_code == 400
