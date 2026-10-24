"""The signed-in device list: one entry per sign-in, revocable one by one."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from core.config import ConfigError
from domains.customers.models import AuthSession
from shared.notify import assert_notifier_safe
from shared.useragent import device_label

C = "/api/v1/customers"
PASSWORD = "correct-horse-12"
CHROME_WIN = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)
SAFARI_IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _signup(client, agent: str = CHROME_WIN) -> dict:
    body = {
        "email": f"dev-{uuid.uuid4().hex[:8]}@example.com",
        "password": PASSWORD,
        "phone": "+14155550100",
        "first_name": "Ada",
        "last_name": "Lovelace",
    }
    r = await client.post(f"{C}/register", json=body, headers={"User-Agent": agent})
    assert r.status_code == 201, r.text[:300]
    return {**r.json(), "email": body["email"]}


async def _login(client, email: str, agent: str) -> dict:
    r = await client.post(
        f"{C}/login", json={"email": email, "password": PASSWORD}, headers={"User-Agent": agent}
    )
    assert r.status_code == 200
    return r.json()


async def test_each_sign_in_is_listed_with_a_device_label_and_the_current_one_marked(client):
    laptop = await _signup(client)
    phone = await _login(client, laptop["email"], SAFARI_IPHONE)
    r = await client.get(f"{C}/me/sessions", headers=_bearer(laptop["token"]))
    assert r.status_code == 200
    rows = r.json()
    assert {x["device"] for x in rows} == {"Chrome on Windows", "Safari on iPhone"}
    assert [x["current"] for x in rows].count(True) == 1
    assert next(x for x in rows if x["current"])["device"] == "Chrome on Windows"
    assert all(x["ip_address"] and x["last_used_at"] for x in rows)
    assert "Mozilla" not in r.text  # the raw User-Agent is never kept
    mine = await client.get(f"{C}/me/sessions", headers=_bearer(phone["token"]))
    assert next(x for x in mine.json() if x["current"])["device"] == "Safari on iPhone"


async def test_revoking_a_device_ends_its_tokens_and_leaves_the_others(client):
    laptop = await _signup(client)
    phone = await _login(client, laptop["email"], SAFARI_IPHONE)
    rows = (await client.get(f"{C}/me/sessions", headers=_bearer(laptop["token"]))).json()
    phone_id = next(x["id"] for x in rows if x["device"] == "Safari on iPhone")
    gone = await client.delete(f"{C}/me/sessions/{phone_id}", headers=_bearer(laptop["token"]))
    assert gone.status_code == 204
    dead = await client.get(f"{C}/me", headers=_bearer(phone["token"]))
    assert dead.status_code == 401 and dead.json()["error"]["code"] == "session_ended"
    assert (
        await client.post(f"{C}/refresh", json={"refresh_token": phone["refresh_token"]})
    ).status_code == 401
    assert (await client.get(f"{C}/me", headers=_bearer(laptop["token"]))).status_code == 200
    left = (await client.get(f"{C}/me/sessions", headers=_bearer(laptop["token"]))).json()
    assert [x["device"] for x in left] == ["Chrome on Windows"]
    again = await client.delete(f"{C}/me/sessions/{phone_id}", headers=_bearer(laptop["token"]))
    assert again.status_code == 404 and again.json()["error"]["code"] == "session_not_found"


async def test_a_session_of_someone_else_is_a_404(client):
    a = await _signup(client)
    b = await _signup(client)
    b_id = (await client.get(f"{C}/me/sessions", headers=_bearer(b["token"]))).json()[0]["id"]
    r = await client.delete(f"{C}/me/sessions/{b_id}", headers=_bearer(a["token"]))
    assert r.status_code == 404
    assert (await client.get(f"{C}/me", headers=_bearer(b["token"]))).status_code == 200
    assert (
        await client.delete(f"{C}/me/sessions/{uuid.uuid4()}", headers=_bearer(a["token"]))
    ).status_code == 404


async def test_sign_out_other_devices_keeps_this_one(client):
    laptop = await _signup(client)
    others = [await _login(client, laptop["email"], SAFARI_IPHONE) for _ in range(2)]
    assert (
        await client.delete(f"{C}/me/sessions", headers=_bearer(laptop["token"]))
    ).status_code == 204
    for other in others:
        assert (await client.get(f"{C}/me", headers=_bearer(other["token"]))).status_code == 401
    assert (await client.get(f"{C}/me", headers=_bearer(laptop["token"]))).status_code == 200
    assert len((await client.get(f"{C}/me/sessions", headers=_bearer(laptop["token"]))).json()) == 1


async def test_revoking_the_current_device_is_a_logout(client):
    laptop = await _signup(client)
    me = (await client.get(f"{C}/me/sessions", headers=_bearer(laptop["token"]))).json()[0]
    assert (
        await client.delete(f"{C}/me/sessions/{me['id']}", headers=_bearer(laptop["token"]))
    ).status_code == 204
    assert (await client.get(f"{C}/me", headers=_bearer(laptop["token"]))).status_code == 401


async def test_refresh_updates_last_use_and_dead_sessions_are_not_listed(client, db):
    laptop = await _signup(client)
    await db.execute(update(AuthSession).values(last_used_at=datetime.now(UTC) - timedelta(days=3)))
    fresh = (
        await client.post(f"{C}/refresh", json={"refresh_token": laptop["refresh_token"]})
    ).json()
    row = (await client.get(f"{C}/me/sessions", headers=_bearer(fresh["token"]))).json()[0]
    used = datetime.fromisoformat(row["last_used_at"])
    assert datetime.now(UTC) - (used if used.tzinfo else used.replace(tzinfo=UTC)) < timedelta(
        minutes=1
    )
    await db.execute(
        update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    assert (
        await client.get(f"{C}/me/sessions", headers=_bearer(fresh["token"]))
    ).status_code == 401


async def test_the_export_lists_the_devices(client):
    laptop = await _signup(client)
    await _login(client, laptop["email"], SAFARI_IPHONE)
    r = await client.post(
        f"{C}/me/export", json={"password": PASSWORD}, headers=_bearer(laptop["token"])
    )
    assert {d["device"] for d in r.json()["signed_in_devices"]} == {
        "Chrome on Windows",
        "Safari on iPhone",
    }


@pytest.mark.parametrize(
    ("agent", "label"),
    [
        (CHROME_WIN, "Chrome on Windows"),
        (SAFARI_IPHONE, "Safari on iPhone"),
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Gecko/20100101 Firefox/127.0",
            "Firefox on macOS",
        ),
        (
            "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126.0 Mobile Safari/537.36 EdgA/126.0",
            "Edge on Android",
        ),
        ("curl/8.5.0", "Unknown device"),
        (None, "Unknown device"),
    ],
)
def test_device_labels(agent, label):
    assert device_label(agent) == label


def test_production_refuses_the_test_email_sink():
    assert_notifier_safe({"ENV": "local"})  # fine for development
    with pytest.raises(ConfigError):
        assert_notifier_safe({"ENV": "production"})
    with pytest.raises(ConfigError):
        assert_notifier_safe({"ENV": "production", "NOTIFY_PROVIDER": "brevo"})
    with pytest.raises(ConfigError):
        assert_notifier_safe({"ENV": "production", "NOTIFY_PROVIDER": "sendgrid"})
    assert_notifier_safe(
        {
            "ENV": "production",
            "NOTIFY_PROVIDER": "brevo",
            "BREVO_API_KEY": "k",
            "BREVO_SENDER_EMAIL": "a@b.c",
        }
    )
