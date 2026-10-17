"""Sessions (access + rotating refresh tokens, logout), email confirmation, password reset and
the welcome email. Emails are read back from the task outbox, the way a worker would send them."""

import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from core.config import ConfigError, frontend_base_url
from core.security import Role, issue_token
from domains.customers.models import AuthSession, AuthToken, Customer
from domains.ops.models import TaskOutbox
from shared.notify_templates import render
from tests.support import register
from tests.test_cart_quote_checkout import _address, _cart, _checkout, _product

C = "/api/v1/customers"
PASSWORD = "correct-horse-12"


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _signup(client, email: str | None = None) -> dict:
    email = email or f"acct-{uuid.uuid4().hex[:8]}@example.com"
    r = await client.post(
        f"{C}/register",
        json={"email": email, "password": PASSWORD, "phone": "+14155550100", "first_name": "Ada"},
    )
    assert r.status_code == 201, r.text[:300]
    return r.json()


async def _mails(db, to_email: str) -> list[dict]:
    rows = (
        await db.execute(select(TaskOutbox).where(TaskOutbox.task_name == "notify.send_email"))
    ).scalars()
    return [r.payload for r in rows if r.payload["to_email"] == to_email]


def _token_in(mail: dict) -> str:
    found = re.search(r"token=([A-Za-z0-9_-]+)", mail["text"])
    assert found, mail["text"]
    return found.group(1)


# -- sessions ------------------------------------------------------------------------------


async def test_sign_up_and_sign_in_return_a_token_pair(client):
    data = await _signup(client)
    assert data["expires_in"] == 900 and len(data["refresh_token"]) > 20
    me = await client.get(f"{C}/me", headers=_bearer(data["token"]))
    assert me.status_code == 200
    login = await client.post(
        f"{C}/login", json={"email": data["customer"]["email"], "password": PASSWORD}
    )
    assert login.status_code == 200 and login.json()["refresh_token"] != data["refresh_token"]


async def test_refresh_rotates_and_the_spent_token_is_refused(client):
    data = await _signup(client)
    r = await client.post(f"{C}/refresh", json={"refresh_token": data["refresh_token"]})
    assert r.status_code == 200
    fresh = r.json()
    assert fresh["refresh_token"] != data["refresh_token"] and fresh["expires_in"] == 900
    assert (await client.get(f"{C}/me", headers=_bearer(fresh["token"]))).status_code == 200
    # An immediate second use is two tabs racing, not theft: refused, session untouched.
    again = await client.post(f"{C}/refresh", json={"refresh_token": data["refresh_token"]})
    assert again.status_code == 401 and again.json()["error"]["code"] == "invalid_refresh_token"
    assert (await client.get(f"{C}/me", headers=_bearer(fresh["token"]))).status_code == 200
    assert (
        await client.post(f"{C}/refresh", json={"refresh_token": fresh["refresh_token"]})
    ).status_code == 200


async def test_replaying_an_old_refresh_token_later_kills_the_session(client, db):
    data = await _signup(client)
    fresh = (
        await client.post(f"{C}/refresh", json={"refresh_token": data["refresh_token"]})
    ).json()
    await db.execute(
        update(AuthSession).values(rotated_at=datetime.now(UTC) - timedelta(minutes=5))
    )
    replay = await client.post(f"{C}/refresh", json={"refresh_token": data["refresh_token"]})
    assert replay.status_code == 401
    # The thief's replay ended the session for the honest holder too.
    assert (await client.get(f"{C}/me", headers=_bearer(fresh["token"]))).json()["error"][
        "code"
    ] == "session_ended"
    assert (
        await client.post(f"{C}/refresh", json={"refresh_token": fresh["refresh_token"]})
    ).status_code == 401


async def test_logout_ends_the_access_and_refresh_tokens_at_once(client):
    data = await _signup(client)
    assert (await client.post(f"{C}/logout", headers=_bearer(data["token"]))).status_code == 204
    gone = await client.get(f"{C}/me", headers=_bearer(data["token"]))
    assert gone.status_code == 401 and gone.json()["error"]["code"] == "session_ended"
    assert (
        await client.post(f"{C}/refresh", json={"refresh_token": data["refresh_token"]})
    ).status_code == 401


async def test_logout_all_ends_every_session(client):
    first = await _signup(client)
    second = (
        await client.post(
            f"{C}/login", json={"email": first["customer"]["email"], "password": PASSWORD}
        )
    ).json()
    assert (
        await client.post(f"{C}/logout-all", headers=_bearer(first["token"]))
    ).status_code == 204
    for token in (first["token"], second["token"]):
        assert (await client.get(f"{C}/me", headers=_bearer(token))).status_code == 401


async def test_garbage_and_sessionless_tokens_are_refused(client):
    assert (await client.post(f"{C}/refresh", json={"refresh_token": "x" * 40})).status_code == 401
    data = await _signup(client)
    sessionless = issue_token(data["customer"]["id"], Role.CUSTOMER)  # valid signature, no session
    r = await client.get(f"{C}/me", headers=_bearer(sessionless))
    assert r.status_code == 401 and r.json()["error"]["code"] == "session_ended"


async def test_expired_sessions_stop_refreshing(client, db):
    data = await _signup(client)
    await db.execute(
        update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    assert (
        await client.post(f"{C}/refresh", json={"refresh_token": data["refresh_token"]})
    ).status_code == 401


async def test_password_change_signs_out_other_devices_only(client, db):
    first = await _signup(client)
    second = (
        await client.post(
            f"{C}/login", json={"email": first["customer"]["email"], "password": PASSWORD}
        )
    ).json()
    r = await client.post(
        f"{C}/me/password",
        json={"current_password": PASSWORD, "new_password": "another-long-pass-9"},
        headers=_bearer(first["token"]),
    )
    assert r.status_code == 204
    assert (await client.get(f"{C}/me", headers=_bearer(first["token"]))).status_code == 200
    assert (await client.get(f"{C}/me", headers=_bearer(second["token"]))).status_code == 401
    notice = [
        m
        for m in await _mails(db, first["customer"]["email"])
        if "password was changed" in m["subject"]
    ]
    assert len(notice) == 1


# -- email confirmation and the welcome ----------------------------------------------------


async def test_sign_up_sends_one_welcome_email_that_confirms_the_address(client, db):
    data = await _signup(client)
    assert data["customer"]["email_verified"] is False
    mails = await _mails(db, data["customer"]["email"])
    assert len(mails) == 1 and mails[0]["subject"].startswith("Welcome to Paintacles")
    assert "/verify-email?token=" in mails[0]["text"] and "Welcome, Ada" in mails[0]["text"]
    token = _token_in(mails[0])
    ok = await client.post(f"{C}/verify-email", json={"token": token})  # no sign-in needed
    assert ok.status_code == 204
    me = (await client.get(f"{C}/me", headers=_bearer(data["token"]))).json()
    assert me["email_verified"] is True and me["onboarding"]["email_verified"] is True
    spent = await client.post(f"{C}/verify-email", json={"token": token})
    assert spent.status_code == 400 and spent.json()["error"]["code"] == "invalid_or_expired_token"


async def test_tokens_are_stored_as_hashes(client, db):
    data = await _signup(client)
    token = _token_in((await _mails(db, data["customer"]["email"]))[0])
    stored = (await db.execute(select(AuthToken.token_hash))).scalars().all()
    assert token not in stored and all(len(h) == 64 for h in stored)
    refresh = (await db.execute(select(AuthSession.refresh_hash))).scalars().all()
    assert data["refresh_token"] not in refresh


async def test_expired_or_invented_confirmation_links_fail(client, db):
    data = await _signup(client)
    token = _token_in((await _mails(db, data["customer"]["email"]))[0])
    await db.execute(update(AuthToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    for bad in (token, "n" * 43):
        r = await client.post(f"{C}/verify-email", json={"token": bad})
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_or_expired_token"


async def test_resend_is_throttled_and_replaces_the_old_link(client, db):
    data = await _signup(client)
    email = data["customer"]["email"]
    h = _bearer(data["token"])
    first = _token_in((await _mails(db, email))[0])
    early = await client.post(f"{C}/me/verify-email/resend", headers=h)
    assert early.status_code == 429 and early.json()["error"]["meta"]["retry_after_seconds"] == 60
    await db.execute(update(AuthToken).values(created_at=datetime.now(UTC) - timedelta(minutes=2)))
    assert (await client.post(f"{C}/me/verify-email/resend", headers=h)).status_code == 204
    mails = await _mails(db, email)
    assert len(mails) == 2 and mails[1]["subject"] == "Confirm your email"
    assert (await client.post(f"{C}/verify-email", json={"token": first})).status_code == 400
    assert (
        await client.post(f"{C}/verify-email", json={"token": _token_in(mails[1])})
    ).status_code == 204
    assert (
        await client.post(f"{C}/me/verify-email/resend", headers=h)
    ).status_code == 204  # quiet no-op
    assert len(await _mails(db, email)) == 2


async def test_changing_the_email_needs_proof_again_and_warns_the_old_address(client, db):
    data = await _signup(client)
    old = data["customer"]["email"]
    h = _bearer(data["token"])
    await client.post(f"{C}/verify-email", json={"token": _token_in((await _mails(db, old))[0])})
    new = f"moved-{uuid.uuid4().hex[:6]}@example.com"
    r = await client.patch(f"{C}/me", json={"email": new}, headers=h)
    assert r.status_code == 200 and r.json()["email_verified"] is False and r.json()["email"] == new
    assert (
        len(await _mails(db, new)) == 1
        and "/verify-email?token=" in (await _mails(db, new))[0]["text"]
    )
    warning = (await _mails(db, old))[-1]
    assert warning["subject"] == "Your account email was changed" and new in warning["text"]
    # The link sent to the old address no longer proves anything about the new one.
    stale = _token_in((await _mails(db, old))[0])
    assert (await client.post(f"{C}/verify-email", json={"token": stale})).status_code == 400
    assert (
        await client.post(
            f"{C}/verify-email", json={"token": _token_in((await _mails(db, new))[0])}
        )
    ).status_code == 204


async def test_checkout_waits_for_a_confirmed_email(client, db, admin_headers, monkeypatch):
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "true")
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    blocked = await _checkout(client, h, cart_id, address_id=addr)
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "email_not_verified"
    assert (await client.get(f"{C}/me", headers=h)).json()["onboarding"]["complete"] is False
    await db.execute(update(Customer).values(email_verified_at=datetime.now(UTC)))
    assert (await _checkout(client, h, cart_id, address_id=addr)).status_code == 201


# -- password reset ------------------------------------------------------------------------


async def test_forgot_password_answers_the_same_for_unknown_addresses(client, db):
    data = await _signup(client)
    known = await client.post(
        f"{C}/password/forgot", json={"email": data["customer"]["email"].upper()}
    )
    unknown = await client.post(f"{C}/password/forgot", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 204 and known.content == unknown.content
    assert await _mails(db, "nobody@example.com") == []
    resets = [
        m
        for m in await _mails(db, data["customer"]["email"])
        if m["subject"] == "Reset your password"
    ]
    assert len(resets) == 1 and "/reset-password?token=" in resets[0]["text"]
    await client.post(f"{C}/password/forgot", json={"email": data["customer"]["email"]})
    again = [
        m
        for m in await _mails(db, data["customer"]["email"])
        if m["subject"] == "Reset your password"
    ]
    assert len(again) == 1  # within a minute of the last one: dropped


async def test_reset_sets_the_password_once_and_signs_everyone_out(client, db):
    data = await _signup(client)
    email = data["customer"]["email"]
    await client.post(f"{C}/password/forgot", json={"email": email})
    token = _token_in(
        next(m for m in await _mails(db, email) if m["subject"] == "Reset your password")
    )
    weak = await client.post(f"{C}/password/reset", json={"token": token, "new_password": "short"})
    assert weak.status_code == 422  # and the link is still good
    new = "brand-new-pass-77"
    assert (
        await client.post(f"{C}/password/reset", json={"token": token, "new_password": new})
    ).status_code == 204
    assert (await client.get(f"{C}/me", headers=_bearer(data["token"]))).status_code == 401
    assert (
        await client.post(f"{C}/refresh", json={"refresh_token": data["refresh_token"]})
    ).status_code == 401
    assert (
        await client.post(f"{C}/login", json={"email": email, "password": PASSWORD})
    ).status_code == 401
    login = await client.post(f"{C}/login", json={"email": email, "password": new})
    assert login.status_code == 200 and login.json()["customer"]["email_verified"] is True
    spent = await client.post(
        f"{C}/password/reset", json={"token": token, "new_password": "yet-another-pass-1"}
    )
    assert spent.status_code == 400 and spent.json()["error"]["code"] == "invalid_or_expired_token"
    assert any("password was changed" in m["subject"] for m in await _mails(db, email))


async def test_a_confirmation_link_cannot_reset_a_password_and_expired_ones_fail(client, db):
    data = await _signup(client)
    email = data["customer"]["email"]
    verify_token = _token_in((await _mails(db, email))[0])
    r = await client.post(
        f"{C}/password/reset", json={"token": verify_token, "new_password": "brand-new-pass-77"}
    )
    assert r.status_code == 400
    await client.post(f"{C}/password/forgot", json={"email": email})
    reset_token = _token_in(
        next(m for m in await _mails(db, email) if m["subject"] == "Reset your password")
    )
    await db.execute(update(AuthToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    r = await client.post(
        f"{C}/password/reset", json={"token": reset_token, "new_password": "brand-new-pass-77"}
    )
    assert r.status_code == 400


# -- config and templates ------------------------------------------------------------------


def test_frontend_url_is_required_and_https_outside_local():
    assert frontend_base_url({"ENV": "local"}) == "http://localhost:3000"
    assert (
        frontend_base_url({"ENV": "production", "FRONTEND_BASE_URL": "https://shop.example.com/"})
        == "https://shop.example.com"
    )
    for env in (
        {"ENV": "production"},
        {"ENV": "production", "FRONTEND_BASE_URL": "http://shop.example.com"},
    ):
        with pytest.raises(ConfigError):
            frontend_base_url(env)


@pytest.mark.parametrize(
    ("template", "ctx", "needle"),
    [
        (
            "account_verify_email",
            {
                "name": "Ada",
                "link": "https://s.test/verify-email?token=abc",
                "valid_hours": 24,
                "welcome": True,
            },
            "Welcome",
        ),
        (
            "account_verify_email",
            {
                "name": "",
                "link": "https://s.test/verify-email?token=abc",
                "valid_hours": 24,
                "welcome": False,
            },
            "Confirm",
        ),
        (
            "account_password_reset",
            {"name": "Ada", "link": "https://s.test/reset-password?token=abc", "valid_minutes": 60},
            "Reset",
        ),
        ("account_password_changed", {"name": "Ada"}, "changed"),
        ("account_email_changed", {"name": "Ada", "new_email": "<b>x</b>@example.com"}, "changed"),
    ],
)
def test_account_templates_render_and_escape(template, ctx, needle):
    subject, page, text = render(template, ctx)
    assert needle in subject and "<b>" not in page and text.strip()
    if "link" in ctx:
        assert f'href="{ctx["link"]}"' in page and ctx["link"] in text
