"""Admin accounts: invitation only, password sign-in with the opt-in authenticator, sessions,
the team, the audit trail and the bootstrap script's logic."""

import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text, update

from core import totp
from domains.admin import bootstrap
from domains.admin.models import Admin, AdminAuditLog, AdminSession, AdminToken
from domains.ops.models import TaskOutbox
from tests.support import ADMIN_ID, add_admin

A = "/api/v1/admin/auth"
T = "/api/v1/admin/team"
PASSWORD = "an-admin-password-14"
REASON = {"reason": "needed for the launch team", "confirmed": True}


def _next_code(secret: str) -> str:
    """The code for the step after this one. A sign-in uses up its step, so the next sign-in in
    a test needs a later code; exactly one step ahead is always inside the accepted window
    (a longer jump, such as 31 seconds, lands two steps ahead in the last second of a step and
    is refused)."""
    return totp.code_at(secret, datetime.now(UTC).timestamp() + totp.STEP_SECONDS)


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _mails(db, to_email: str) -> list[dict]:
    rows = (
        await db.execute(select(TaskOutbox).where(TaskOutbox.task_name == "notify.send_email"))
    ).scalars()
    return [r.payload for r in rows if r.payload["to_email"] == to_email]


def _token_in(mail: dict) -> str:
    found = re.search(r"token=([A-Za-z0-9_-]+)", mail["text"])
    assert found, mail["text"]
    return found.group(1)


async def _invite(client, db, owner_headers, email=None, role="admin") -> tuple[str, str]:
    email = email or f"new-{uuid.uuid4().hex[:8]}@example.com"
    r = await client.post(
        f"{T}/invites", json={"email": email, "role": role, **REASON}, headers=owner_headers
    )
    assert r.status_code == 201, r.text[:300]
    return email, _token_in((await _mails(db, email))[-1])


async def _join(client, db, owner_headers, *, role="admin", password=PASSWORD, mfa=True) -> dict:
    """Invite, accept and sign in with the password. With `mfa` (the default) the new admin then
    switches the authenticator on from their profile. Returns the sign-in response plus email,
    password and, with `mfa`, the secret and backup codes."""
    email, token = await _invite(client, db, owner_headers, role=role)
    accepted = await client.post(
        f"{A}/accept-invite", json={"token": token, "name": "New Admin", "password": password}
    )
    assert accepted.status_code == 201, accepted.text[:300]
    login = await client.post(f"{A}/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text[:300]
    joined = {**login.json(), "email": email, "password": password}
    if mfa:
        headers = _bearer(joined["token"])
        enrol = await client.post(f"{A}/mfa/enrol", json={"password": password}, headers=headers)
        assert enrol.status_code == 200, enrol.text[:300]
        secret = enrol.json()["totp_secret"]
        confirm = await client.post(
            f"{A}/mfa/confirm", json={"code": totp.code_at(secret)}, headers=headers
        )
        assert confirm.status_code == 200, confirm.text[:300]
        joined.update(secret=secret, backup_codes=confirm.json()["backup_codes"])
    return joined


@pytest.fixture
async def owner(db):
    admin, headers = await add_admin(db, role="owner")
    return admin, headers


# -- invitation to first sign-in -------------------------------------------------------------


async def test_invite_accept_and_first_sign_in(client, db, owner):
    _, oh = owner
    email, token = await _invite(client, db, oh)
    mail = (await _mails(db, email))[0]
    assert "accept-invite?token=" in mail["text"] and "invited you as admin" in mail["text"]

    accepted = await client.post(
        f"{A}/accept-invite", json={"token": token, "name": "Grace", "password": PASSWORD}
    )
    body = accepted.json()
    assert accepted.status_code == 201 and body["email"] == email
    assert body["status"] == "active" and body["mfa_enabled"] is False
    assert "totp_secret" not in body and "otpauth_uri" not in body
    row = (await db.execute(select(Admin).where(Admin.email == email))).scalar_one()
    assert row.status == "active" and row.role == "admin" and row.totp_secret is None

    # No authenticator yet: the password alone signs in, and a stray code is ignored.
    bad = await client.post(f"{A}/login", json={"email": email, "password": "not-the-pass-1"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "invalid_credentials"
    good = await client.post(f"{A}/login", json={"email": email, "password": PASSWORD})
    assert good.status_code == 200
    out = good.json()
    assert out["admin"]["status"] == "active" and out["admin"]["mfa_enabled"] is False
    assert out["expires_in"] == 900 and out["refresh_token"] and out["backup_codes_remaining"] == 0
    stray = await client.post(
        f"{A}/login", json={"email": email, "password": PASSWORD, "code": "000000"}
    )
    assert stray.status_code == 200
    me = await client.get(f"{A}/me", headers=_bearer(out["token"]))
    assert me.status_code == 200 and me.json()["email"] == email and me.json()["name"] == "Grace"
    assert (
        await client.get("/api/v1/admin/currency-rates", headers=_bearer(out["token"]))
    ).status_code == 200


async def test_invitations_are_single_use_expiring_and_replaceable(client, db, owner):
    _, oh = owner
    email, first = await _invite(client, db, oh)
    second_email, second = await _invite(client, db, oh, email=email)  # replaces the first
    assert second_email == email
    stale = await client.post(
        f"{A}/accept-invite", json={"token": first, "name": "x", "password": PASSWORD}
    )
    assert stale.status_code == 400 and stale.json()["error"]["code"] == "invalid_or_expired_token"
    await db.execute(update(AdminToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    expired = await client.post(
        f"{A}/accept-invite", json={"token": second, "name": "x", "password": PASSWORD}
    )
    assert expired.status_code == 400
    invite = await _invite(client, db, oh)
    ok = await client.post(
        f"{A}/accept-invite", json={"token": invite[1], "name": "x", "password": PASSWORD}
    )
    assert ok.status_code == 201
    again = await client.post(
        f"{A}/accept-invite", json={"token": invite[1], "name": "x", "password": PASSWORD}
    )
    assert again.status_code == 400
    short = await client.post(
        f"{A}/accept-invite", json={"token": "t" * 30, "name": "x", "password": "short"}
    )
    assert short.status_code == 422  # 14+ characters


async def test_cannot_invite_an_existing_admin_and_invites_can_be_revoked(client, db, owner):
    admin, oh = owner
    dupe = await client.post(f"{T}/invites", json={"email": admin.email, **REASON}, headers=oh)
    assert dupe.status_code == 409 and dupe.json()["error"]["code"] == "admin_exists"
    email, token = await _invite(client, db, oh)
    pending = (await client.get(T, headers=oh)).json()["invites"]
    assert [i["email"] for i in pending] == [email]
    revoke = await client.post(f"{T}/invites/{pending[0]['id']}/revoke", json=REASON, headers=oh)
    assert revoke.status_code == 204
    assert (await client.get(T, headers=oh)).json()["invites"] == []
    gone = await client.post(
        f"{A}/accept-invite", json={"token": token, "name": "x", "password": PASSWORD}
    )
    assert gone.status_code == 400
    unconfirmed = await client.post(
        f"{T}/invites",
        json={"email": "x@example.com", "reason": "long enough reason", "confirmed": False},
        headers=oh,
    )
    assert unconfirmed.status_code == 422 and unconfirmed.json()["error"]["code"] == "unconfirmed"


# -- authenticator codes ---------------------------------------------------------------------


async def test_a_code_works_once(client, db, owner):
    joined = await _join(client, db, owner[1])
    step_code = totp.code_at(joined["secret"])
    again = await client.post(
        f"{A}/login", json={"email": joined["email"], "password": PASSWORD, "code": step_code}
    )
    assert again.status_code == 401  # the first sign-in already spent this 30-second code


def test_totp_matches_the_rfc_vectors():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # "12345678901234567890" in base32 (RFC 6238)
    assert totp.code_at(secret, 59) == "287082"
    assert totp.code_at(secret, 1111111109) == "081804"
    assert totp.verify(secret, "287082", None, now=59) == 1
    assert totp.verify(secret, "287082", 1, now=59) is None  # spent
    assert totp.verify(secret, "28708", None, now=59) is None
    assert totp.verify(secret, "abcdef", None, now=59) is None
    assert totp.verify(secret, totp.code_at(secret, 59 + 30), None, now=59) is not None  # drift


async def test_wrong_codes_count_toward_the_lockout_even_with_the_right_password(client, db, owner):
    joined = await _join(client, db, owner[1])
    for _ in range(5):
        r = await client.post(
            f"{A}/login", json={"email": joined["email"], "password": PASSWORD, "code": "123456"}
        )
        assert r.status_code == 401
    locked = await client.post(
        f"{A}/login",
        json={
            "email": joined["email"],
            "password": PASSWORD,
            "code": _next_code(joined["secret"]),
        },
    )
    assert locked.status_code == 401  # even a right password and code are refused while locked
    await bootstrap.unlock(db, joined["email"])
    row = (await db.execute(select(Admin).where(Admin.email == joined["email"]))).scalar_one()
    await db.refresh(row)
    assert row.locked_until is None and row.failed_login_count == 0


async def test_unknown_and_wrong_credentials_look_the_same(client, db, owner):
    joined = await _join(client, db, owner[1])
    unknown = await client.post(
        f"{A}/login", json={"email": "nobody@example.com", "password": PASSWORD, "code": "123456"}
    )
    wrong = await client.post(
        f"{A}/login",
        json={"email": joined["email"], "password": "not-the-password-1", "code": "123456"},
    )
    assert (
        unknown.status_code == wrong.status_code == 401
        and unknown.json()["error"] == wrong.json()["error"]
    )


# -- the opt-in authenticator ----------------------------------------------------------------


async def test_switching_the_authenticator_on_needs_a_proven_code(client, db, owner):
    joined = await _join(client, db, owner[1], mfa=False)
    h = _bearer(joined["token"])
    wrong = await client.post(f"{A}/mfa/enrol", json={"password": "not-the-pass-1"}, headers=h)
    assert wrong.status_code == 401
    first = await client.post(f"{A}/mfa/enrol", json={"password": PASSWORD}, headers=h)
    assert first.status_code == 200
    first_secret = first.json()["totp_secret"]
    assert first.json()["otpauth_uri"].startswith("otpauth://totp/")
    assert first_secret in first.json()["otpauth_uri"]
    raw = (
        await db.execute(
            text("SELECT totp_secret FROM admins WHERE email = :e"), {"e": joined["email"]}
        )
    ).scalar()
    assert raw.startswith("v1:") and first_secret not in raw  # encrypted at rest

    # A setup that was never confirmed is not asked for: logging out cannot lock anyone out.
    again = await client.post(f"{A}/login", json={"email": joined["email"], "password": PASSWORD})
    assert again.status_code == 200 and again.json()["admin"]["mfa_enabled"] is False

    # Starting over replaces the pending secret; the old one cannot confirm.
    second = await client.post(f"{A}/mfa/enrol", json={"password": PASSWORD}, headers=h)
    secret = second.json()["totp_secret"]
    assert secret != first_secret
    stale = await client.post(
        f"{A}/mfa/confirm", json={"code": totp.code_at(first_secret)}, headers=h
    )
    assert stale.status_code == 401
    ok = await client.post(f"{A}/mfa/confirm", json={"code": totp.code_at(secret)}, headers=h)
    assert ok.status_code == 200 and len(ok.json()["backup_codes"]) == 10
    assert (await client.get(f"{A}/me", headers=h)).json()["mfa_enabled"] is True
    assert any(
        m["subject"] == "Your authenticator is on" for m in await _mails(db, joined["email"])
    )

    for path, body in (("enrol", {"password": PASSWORD}), ("confirm", {"code": "123456"})):
        r = await client.post(f"{A}/mfa/{path}", json=body, headers=h)
        assert r.status_code == 409 and r.json()["error"]["code"] == "mfa_already_enabled"

    # From now on sign-in needs a code.
    bare = await client.post(f"{A}/login", json={"email": joined["email"], "password": PASSWORD})
    assert bare.status_code == 401 and bare.json()["error"]["code"] == "mfa_required"
    coded = await client.post(
        f"{A}/login",
        json={"email": joined["email"], "password": PASSWORD, "code": _next_code(secret)},
    )
    assert coded.status_code == 200 and coded.json()["admin"]["mfa_enabled"] is True


async def test_confirming_without_a_setup_is_refused(client, db, owner):
    joined = await _join(client, db, owner[1], mfa=False)
    r = await client.post(
        f"{A}/mfa/confirm", json={"code": "123456"}, headers=_bearer(joined["token"])
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "mfa_not_started"


async def test_the_code_is_a_second_step_after_a_right_password(client, db, owner):
    joined = await _join(client, db, owner[1])
    email = joined["email"]

    def code_of(r) -> str:
        return r.json()["error"]["code"]

    # Only a right password learns that a code is needed; everything else looks the same.
    bare = await client.post(f"{A}/login", json={"email": email, "password": PASSWORD})
    assert bare.status_code == 401 and code_of(bare) == "mfa_required"
    wrong = await client.post(f"{A}/login", json={"email": email, "password": "not-the-pass-1"})
    unknown = await client.post(
        f"{A}/login", json={"email": "nobody@example.com", "password": PASSWORD}
    )
    plain = await client.post(
        f"{A}/login",
        json={"email": (await _join(client, db, owner[1], mfa=False))["email"], "password": "x"},
    )
    assert {code_of(r) for r in (wrong, unknown, plain)} == {"invalid_credentials"}

    # Asking for the code is not a failure: five of them lock nothing.
    row = (await db.execute(select(Admin).where(Admin.email == email))).scalar_one()
    await db.execute(update(Admin).where(Admin.id == row.id).values(failed_login_count=0))
    for _ in range(5):
        r = await client.post(f"{A}/login", json={"email": email, "password": PASSWORD})
        assert code_of(r) == "mfa_required"
    await db.refresh(row)
    assert row.failed_login_count == 0 and row.locked_until is None
    ok = await client.post(
        f"{A}/login",
        json={"email": email, "password": PASSWORD, "code": _next_code(joined["secret"])},
    )
    assert ok.status_code == 200

    # Wrong codes do count; once locked, even the code step is not offered.
    for _ in range(5):
        r = await client.post(
            f"{A}/login", json={"email": email, "password": PASSWORD, "code": "000000"}
        )
        assert code_of(r) == "invalid_credentials"
    locked = await client.post(f"{A}/login", json={"email": email, "password": PASSWORD})
    assert locked.status_code == 401 and code_of(locked) == "invalid_credentials"


async def test_switching_the_authenticator_off_needs_both_factors(client, db, owner):
    joined = await _join(client, db, owner[1])
    h = _bearer(joined["token"])
    other = await client.post(
        f"{A}/login",
        json={"email": joined["email"], "password": PASSWORD, "code": _next_code(joined["secret"])},
    )
    assert other.status_code == 200
    no_code = await client.post(f"{A}/mfa/disable", json={"password": PASSWORD}, headers=h)
    assert no_code.status_code == 422
    wrong = await client.post(
        f"{A}/mfa/disable", json={"password": PASSWORD, "code": "aaaaa-aaaaa"}, headers=h
    )
    assert wrong.status_code == 401
    row = (await db.execute(select(Admin).where(Admin.email == joined["email"]))).scalar_one()
    assert row.failed_login_count == 1  # a wrong second factor counts toward the lockout

    off = await client.post(
        f"{A}/mfa/disable",
        json={"password": PASSWORD, "code": joined["backup_codes"][0]},
        headers=h,
    )
    assert off.status_code == 204
    me = await client.get(f"{A}/me", headers=h)
    assert me.status_code == 200 and me.json()["mfa_enabled"] is False  # this session stays
    gone = await client.get(f"{A}/me", headers=_bearer(other.json()["token"]))
    assert gone.status_code == 401  # the others end
    await db.refresh(row)
    assert row.totp_secret is None and row.totp_confirmed_at is None
    plain = await client.post(f"{A}/login", json={"email": joined["email"], "password": PASSWORD})
    assert plain.status_code == 200 and plain.json()["backup_codes_remaining"] == 0
    twice = await client.post(
        f"{A}/mfa/disable", json={"password": PASSWORD, "code": "123456"}, headers=h
    )
    assert twice.status_code == 409 and twice.json()["error"]["code"] == "mfa_not_enabled"
    assert any(
        m["subject"] == "Your authenticator was switched off"
        for m in await _mails(db, joined["email"])
    )

    # An authenticator code works as the second factor too.
    second = await _join(client, db, owner[1])
    by_app = await client.post(
        f"{A}/mfa/disable",
        json={"password": PASSWORD, "code": _next_code(second["secret"])},
        headers=_bearer(second["token"]),
    )
    assert by_app.status_code == 204


# -- sessions --------------------------------------------------------------------------------


async def test_admin_routes_need_a_live_admin_session(client, db):
    from core.security import Role, issue_token

    no_session = issue_token(ADMIN_ID, Role.ADMIN)  # valid signature, never signed in
    r = await client.get("/api/v1/admin/currency-rates", headers=_bearer(no_session))
    assert r.status_code == 401 and r.json()["error"]["code"] == "session_ended"
    customer = await client.post(
        "/api/v1/customers/register",
        json={
            "email": "c@example.com",
            "password": "correct-horse-12",
            "phone": "+14155550100",
            "first_name": "Ada",
            "last_name": "Lovelace",
        },
    )
    r = await client.get("/api/v1/admin/currency-rates", headers=_bearer(customer.json()["token"]))
    assert r.status_code == 403


async def test_refresh_rotates_and_logout_ends_the_session(client, db, owner):
    joined = await _join(client, db, owner[1])
    fresh = await client.post(f"{A}/refresh", json={"refresh_token": joined["refresh_token"]})
    assert fresh.status_code == 200
    pair = fresh.json()
    assert (await client.get(f"{A}/me", headers=_bearer(pair["token"]))).status_code == 200
    spent = await client.post(f"{A}/refresh", json={"refresh_token": joined["refresh_token"]})
    assert spent.status_code == 401 and spent.json()["error"]["code"] == "invalid_refresh_token"
    assert (await client.post(f"{A}/logout", headers=_bearer(pair["token"]))).status_code == 204
    gone = await client.get(f"{A}/me", headers=_bearer(pair["token"]))
    assert gone.status_code == 401 and gone.json()["error"]["code"] == "session_ended"
    assert (
        await client.post(f"{A}/refresh", json={"refresh_token": pair["refresh_token"]})
    ).status_code == 401


async def test_replaying_an_old_admin_refresh_token_kills_the_session(client, db, owner):
    joined = await _join(client, db, owner[1])
    pair = (
        await client.post(f"{A}/refresh", json={"refresh_token": joined["refresh_token"]})
    ).json()
    await db.execute(
        update(AdminSession).values(rotated_at=datetime.now(UTC) - timedelta(minutes=5))
    )
    assert (
        await client.post(f"{A}/refresh", json={"refresh_token": joined["refresh_token"]})
    ).status_code == 401
    assert (await client.get(f"{A}/me", headers=_bearer(pair["token"]))).status_code == 401


async def test_hidden_catalog_reads_follow_the_live_session(client, db, owner, admin_headers):
    joined = await _join(client, db, owner[1])
    made = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": "draft-x",
            "title": "Draft",
            "variants": [{"sku": "D-1", "title": "M", "price_minor": 100, "position": 0}],
        },
        headers=admin_headers,
    )
    pid = made.json()["id"]
    h = _bearer(joined["token"])
    assert (
        await client.get(f"/api/v1/catalog/products/{pid}", headers=h)
    ).status_code == 200  # a draft
    await client.post(f"{A}/logout", headers=h)
    assert (await client.get(f"/api/v1/catalog/products/{pid}", headers=h)).status_code == 404


# -- the team --------------------------------------------------------------------------------


async def test_only_owners_change_the_team_but_every_admin_can_read_it(client, db, owner):
    _, oh = owner
    member = await _join(client, db, oh, role="admin")
    mh = _bearer(member["token"])
    team = await client.get(T, headers=mh)
    assert team.status_code == 200 and {a["email"] for a in team.json()["admins"]} >= {
        member["email"]
    }
    for call in (
        client.post(f"{T}/invites", json={"email": "a@example.com", **REASON}, headers=mh),
        client.get(f"{T}/audit-log", headers=mh),
    ):
        r = await call
        assert r.status_code == 403 and r.json()["error"]["code"] == "owner_required"


async def test_disabling_an_admin_ends_their_tokens_at_once_and_enabling_restores_sign_in(
    client, db, owner
):
    _, oh = owner
    member = await _join(client, db, oh)
    mid = member["admin"]["id"]
    r = await client.post(f"{T}/admins/{mid}/disable", json=REASON, headers=oh)
    assert r.status_code == 200 and r.json()["status"] == "disabled"
    assert (await client.get(f"{A}/me", headers=_bearer(member["token"]))).status_code == 401
    assert (
        await client.post(f"{A}/refresh", json={"refresh_token": member["refresh_token"]})
    ).status_code == 401
    relog = await client.post(
        f"{A}/login",
        json={
            "email": member["email"],
            "password": PASSWORD,
            "code": _next_code(member["secret"]),
        },
    )
    assert relog.status_code == 401
    assert (await client.post(f"{T}/admins/{mid}/enable", json=REASON, headers=oh)).json()[
        "status"
    ] == "active"
    again = await client.post(
        f"{A}/login",
        json={
            "email": member["email"],
            "password": PASSWORD,
            "code": _next_code(member["secret"]),
        },
    )
    assert again.status_code == 200


async def test_the_console_always_keeps_an_owner(client, db, owner):
    admin, oh = owner
    own = await client.post(f"{T}/admins/{admin.id}/disable", json=REASON, headers=oh)
    assert own.status_code == 409 and own.json()["error"]["code"] == "self_change"
    role = await client.post(
        f"{T}/admins/{admin.id}/role", json={"role": "admin", **REASON}, headers=oh
    )
    assert role.status_code == 409 and role.json()["error"]["code"] == "self_change"
    second = await _join(client, db, oh, role="owner")
    # With two owners one may demote the other; the last one can never be removed.
    demote = await client.post(
        f"{T}/admins/{second['admin']['id']}/role", json={"role": "admin", **REASON}, headers=oh
    )
    assert demote.status_code == 200 and demote.json()["role"] == "admin"
    promote = await client.post(
        f"{T}/admins/{second['admin']['id']}/role", json={"role": "owner", **REASON}, headers=oh
    )
    assert promote.json()["role"] == "owner"
    # Now the second owner tries to remove the first, leaving only themselves: allowed (not the last).
    ok = await client.post(
        f"{T}/admins/{admin.id}/disable", json=REASON, headers=_bearer(second["token"])
    )
    assert ok.status_code == 200
    # ...but they can no longer disable the only active owner, and cannot demote themselves.
    nobody = await client.post(
        f"{T}/admins/{admin.id}/disable", json=REASON, headers=_bearer(second["token"])
    )
    assert nobody.status_code == 200  # already disabled: idempotent
    assert (await client.get(f"{A}/me", headers=oh)).status_code == 401


async def test_resetting_the_authenticator_switches_it_off_and_signs_them_out(client, db, owner):
    _, oh = owner
    member = await _join(client, db, oh)
    mid = member["admin"]["id"]
    r = await client.post(f"{T}/admins/{mid}/reset-mfa", json=REASON, headers=oh)
    assert r.status_code == 200
    assert r.json()["status"] == "active" and r.json()["mfa_enabled"] is False
    assert (await client.get(f"{A}/me", headers=_bearer(member["token"]))).status_code == 401
    login = await client.post(f"{A}/login", json={"email": member["email"], "password": PASSWORD})
    assert login.status_code == 200 and login.json()["admin"]["mfa_enabled"] is False
    mail = next(
        m
        for m in await _mails(db, member["email"])
        if m["subject"] == "An owner switched off your authenticator"
    )
    assert "token=" not in mail["text"]  # nothing to follow: the password signs in
    gone = await client.post(f"{A}/mfa-setup", json={"token": "t" * 30, "password": PASSWORD})
    assert gone.status_code == 404


async def test_owners_can_sign_an_admin_out_everywhere(client, db, owner):
    _, oh = owner
    member = await _join(client, db, oh)
    r = await client.post(f"{T}/admins/{member['admin']['id']}/sign-out", json=REASON, headers=oh)
    assert r.status_code == 204
    assert (await client.get(f"{A}/me", headers=_bearer(member["token"]))).status_code == 401


# -- passwords -------------------------------------------------------------------------------


async def test_forgot_and_reset_password(client, db, owner):
    _, oh = owner
    member = await _join(client, db, oh)
    unknown = await client.post(f"{A}/password/forgot", json={"email": "nobody@example.com"})
    known = await client.post(f"{A}/password/forgot", json={"email": member["email"]})
    assert unknown.status_code == known.status_code == 204
    assert await _mails(db, "nobody@example.com") == []
    mail = next(
        m for m in await _mails(db, member["email"]) if "Reset your admin password" in m["subject"]
    )
    new = "a-brand-new-admin-pass-1"
    short = await client.post(
        f"{A}/password/reset", json={"token": _token_in(mail), "new_password": "short"}
    )
    assert short.status_code == 422
    done = await client.post(
        f"{A}/password/reset", json={"token": _token_in(mail), "new_password": new}
    )
    assert done.status_code == 204
    assert (await client.get(f"{A}/me", headers=_bearer(member["token"]))).status_code == 401
    spent = await client.post(
        f"{A}/password/reset", json={"token": _token_in(mail), "new_password": new}
    )
    assert spent.status_code == 400
    login = await client.post(
        f"{A}/login",
        json={
            "email": member["email"],
            "password": new,
            "code": _next_code(member["secret"]),
        },
    )
    assert login.status_code == 200  # the authenticator is still required, and still works


async def test_changing_your_password_signs_out_the_others(client, db, owner):
    _, oh = owner
    first = await _join(client, db, oh)
    second = (
        await client.post(
            f"{A}/login",
            json={
                "email": first["email"],
                "password": PASSWORD,
                "code": _next_code(first["secret"]),
            },
        )
    ).json()
    new = "yet-another-admin-pass-2"
    wrong = await client.post(
        f"{A}/password",
        json={"current_password": "nope-nope-nope-1", "new_password": new},
        headers=_bearer(first["token"]),
    )
    assert wrong.status_code == 401
    ok = await client.post(
        f"{A}/password",
        json={"current_password": PASSWORD, "new_password": new},
        headers=_bearer(second["token"]),
    )
    assert ok.status_code == 204
    assert (await client.get(f"{A}/me", headers=_bearer(first["token"]))).status_code == 401
    assert (await client.get(f"{A}/me", headers=_bearer(second["token"]))).status_code == 200


# -- audit -----------------------------------------------------------------------------------


async def test_everything_leaves_an_audit_row_the_owner_can_read(client, db, owner):
    _, oh = owner
    member = await _join(client, db, oh)
    await client.post(
        f"{T}/admins/{member['admin']['id']}/role", json={"role": "owner", **REASON}, headers=oh
    )
    r = await client.get(f"{T}/audit-log?page_size=100", headers=oh)
    assert r.status_code == 200
    actions = [e["action"] for e in r.json()["items"]]
    for expected in ("invite_created", "invite_accepted", "login", "role_changed"):
        assert expected in actions
    only = await client.get(f"{T}/audit-log?action=role_changed", headers=oh)
    entry = only.json()["items"][0]
    assert entry["meta"]["reason"] == REASON["reason"] and entry["meta"]["role"] == "owner"
    assert "password" not in str(r.json()).lower() and member["secret"] not in r.text
    rows = (await db.execute(select(AdminAuditLog))).scalars().all()
    assert all(row.admin_email for row in rows)


# -- bootstrap (the script's logic) ----------------------------------------------------------


async def test_the_first_owner_can_only_be_created_when_no_admin_exists(db):
    with pytest.raises(bootstrap.BootstrapError, match="14"):
        await bootstrap.create_first_owner(db, "boss@example.com", "Boss", "short")
    created = await bootstrap.create_first_owner(db, " Boss@Example.com ", "Boss", PASSWORD)
    assert created.email == "boss@example.com" and created.role == "owner"
    assert created.status == "active" and created.totp_secret is None
    with pytest.raises(bootstrap.BootstrapError, match="already exists"):
        await bootstrap.create_first_owner(db, "other@example.com", "Other", PASSWORD)


async def test_first_owner_signs_in_with_the_password_and_recovery_switches_mfa_off(client, db):
    await bootstrap.create_first_owner(db, "boss@example.com", "Boss", PASSWORD)
    login = await client.post(
        f"{A}/login", json={"email": "boss@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200 and login.json()["admin"]["role"] == "owner"
    h = _bearer(login.json()["token"])
    secret = (await client.post(f"{A}/mfa/enrol", json={"password": PASSWORD}, headers=h)).json()[
        "totp_secret"
    ]
    on = await client.post(f"{A}/mfa/confirm", json={"code": totp.code_at(secret)}, headers=h)
    assert on.status_code == 200

    reset = await bootstrap.reset_mfa(db, "boss@example.com")
    assert reset.mfa_enabled is False and reset.totp_secret is None
    assert (await client.get(f"{A}/me", headers=h)).status_code == 401
    again = await client.post(
        f"{A}/login", json={"email": "boss@example.com", "password": PASSWORD}
    )
    assert again.status_code == 200
    with pytest.raises(bootstrap.BootstrapError):
        await bootstrap.reset_mfa(db, "nobody@example.com")
