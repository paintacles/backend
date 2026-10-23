"""Admin hardening: every write is audited, backup codes, the admin's own device list,
new-device alerts and the optional network allowlist."""

import uuid

import pytest
from sqlalchemy import func, select, update

from core import totp
from domains.admin import bootstrap
from domains.admin.models import Admin, AdminAuditLog, AdminBackupCode
from tests.support import add_admin
from tests.test_admin_accounts import PASSWORD, REASON, A, T, _bearer, _join, _mails

SAFARI_IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)


@pytest.fixture
async def owner(db):
    return await add_admin(db, role="owner")


async def _sign_in(client, db, joined, *, code=None, agent=None, headers=None):
    await db.execute(
        update(Admin).where(Admin.email == joined["email"]).values(totp_last_step=None)
    )
    await db.commit()
    return await client.post(
        f"{A}/login",
        json={
            "email": joined["email"],
            "password": joined["password"],
            "code": code or totp.code_at(joined["secret"]),
        },
        headers={**({"user-agent": agent} if agent else {}), **(headers or {})},
    )


# -- every write is audited ------------------------------------------------------------------


async def test_successful_writes_are_audited_and_reads_are_not(client, db, owner):
    admin, headers = owner
    assert (await client.get(f"{T}", headers=headers)).status_code == 200
    r = await client.post(
        f"{T}/invites",
        json={"email": "audited@example.com", "role": "admin", **REASON},
        headers=headers,
    )
    assert r.status_code == 201
    rows = (
        (await db.execute(select(AdminAuditLog).where(AdminAuditLog.action == "request")))
        .scalars()
        .all()
    )
    assert [(x.meta["method"], x.meta["route"]) for x in rows] == [
        ("POST", "/api/v1/admin/team/invites")
    ]
    assert rows[0].admin_id == admin.id and rows[0].admin_email == admin.email
    assert "audited@example.com" not in str(rows[0].meta)  # never the body


async def test_failed_write_leaves_no_request_row_and_params_are_templated(client, db, owner):
    _, headers = owner
    missing = uuid.uuid4()
    bad = await client.post(f"{T}/admins/{missing}/disable", json=REASON, headers=headers)
    assert bad.status_code == 404
    count = await db.scalar(
        select(func.count()).select_from(AdminAuditLog).where(AdminAuditLog.action == "request")
    )
    assert count == 0


# -- backup codes ----------------------------------------------------------------------------


async def test_switching_the_authenticator_on_returns_backup_codes_once(client, db, owner):
    _, oh = owner
    joined = await _join(client, db, oh)
    assert len(joined["backup_codes"]) == 10
    again = await _sign_in(client, db, joined)
    assert again.status_code == 200 and again.json()["backup_codes_remaining"] == 10
    assert "backup_codes" not in again.json()


async def test_backup_codes_need_the_authenticator_on(client, db, owner):
    _, oh = owner
    joined = await _join(client, db, oh, mfa=False)
    r = await client.post(
        f"{A}/backup-codes",
        json={"password": "wrong-password-xx", "code": "123456"},
        headers=_bearer(joined["token"]),
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "mfa_not_enabled"
    row = (await db.execute(select(Admin).where(Admin.email == joined["email"]))).scalar_one()
    assert row.failed_login_count == 0  # refused before the password is checked


async def test_backup_code_signs_in_once_and_sends_an_alert(client, db, owner):
    _, oh = owner
    joined = await _join(client, db, oh)
    code = joined["backup_codes"][0]
    first = await _sign_in(client, db, joined, code=code.upper().replace("-", " "))
    assert first.status_code == 200 and first.json()["backup_codes_remaining"] == 9
    assert (await _sign_in(client, db, joined, code=code)).status_code == 401  # spent
    mails = [m for m in await _mails(db, joined["email"]) if "backup code" in m["subject"].lower()]
    assert len(mails) == 1 and "9 left" in mails[0]["text"]
    assert (
        await db.scalar(
            select(func.count())
            .select_from(AdminAuditLog)
            .where(AdminAuditLog.action == "login_backup_code")
        )
        == 1
    )


async def test_wrong_backup_code_counts_toward_lockout(client, db, owner):
    _, oh = owner
    joined = await _join(client, db, oh)
    for _ in range(5):
        r = await _sign_in(client, db, joined, code="aaaaa-aaaaa")
        assert r.status_code == 401
    good = await _sign_in(client, db, joined, code=joined["backup_codes"][0])
    assert good.status_code == 401  # locked, and sign-in does not say so


async def test_regenerate_backup_codes_replaces_the_set(client, db, owner):
    _, oh = owner
    joined = await _join(client, db, oh)
    token = joined["token"]
    await db.execute(
        update(Admin).where(Admin.email == joined["email"]).values(totp_last_step=None)
    )
    await db.commit()
    bad = await client.post(
        f"{A}/backup-codes",
        json={"password": "wrong-password-xx", "code": totp.code_at(joined["secret"])},
        headers=_bearer(token),
    )
    assert bad.status_code == 401
    await db.execute(
        update(Admin)
        .where(Admin.email == joined["email"])
        .values(totp_last_step=None, failed_login_count=0)
    )
    await db.commit()
    r = await client.post(
        f"{A}/backup-codes",
        json={"password": PASSWORD, "code": totp.code_at(joined["secret"])},
        headers=_bearer(token),
    )
    assert r.status_code == 200 and len(r.json()["backup_codes"]) == 10
    assert set(r.json()["backup_codes"]).isdisjoint(joined["backup_codes"])
    assert (await _sign_in(client, db, joined, code=joined["backup_codes"][0])).status_code == 401


async def test_resetting_the_authenticator_removes_backup_codes(client, db, owner):
    _, oh = owner
    joined = await _join(client, db, oh)
    admin = (await db.execute(select(Admin).where(Admin.email == joined["email"]))).scalar_one()
    await bootstrap.reset_mfa(db, joined["email"])
    assert (
        await db.scalar(
            select(func.count())
            .select_from(AdminBackupCode)
            .where(AdminBackupCode.admin_id == admin.id)
        )
        == 0
    )


# -- device list -----------------------------------------------------------------------------


async def test_admin_sees_and_revokes_own_devices(client, db, owner):
    _, oh = owner
    joined = await _join(client, db, oh)
    other = await _sign_in(client, db, joined, agent=SAFARI_IPHONE)
    assert other.status_code == 200
    listed = await client.get(f"{A}/sessions", headers=_bearer(joined["token"]))
    assert listed.status_code == 200 and len(listed.json()) == 2
    assert sum(1 for s in listed.json() if s["current"]) == 1
    target = next(s for s in listed.json() if not s["current"])
    gone = await client.delete(f"{A}/sessions/{target['id']}", headers=_bearer(joined["token"]))
    assert gone.status_code == 204
    assert (await client.get(f"{A}/me", headers=_bearer(other.json()["token"]))).status_code == 401
    assert (await client.get(f"{A}/me", headers=_bearer(joined["token"]))).status_code == 200
    assert (
        await client.delete(f"{A}/sessions/{target['id']}", headers=_bearer(joined["token"]))
    ).status_code == 404


async def test_cannot_revoke_someone_elses_device(client, db, owner):
    _, oh = owner
    a = await _join(client, db, oh)
    b = await _join(client, db, oh)
    theirs = (await client.get(f"{A}/sessions", headers=_bearer(b["token"]))).json()[0]
    r = await client.delete(f"{A}/sessions/{theirs['id']}", headers=_bearer(a["token"]))
    assert r.status_code == 404
    assert (await client.get(f"{A}/me", headers=_bearer(b["token"]))).status_code == 200


# -- new device alert ------------------------------------------------------------------------


def _alerts(mails):
    return [m for m in mails if m["subject"] == "New sign-in to the admin console"]


async def test_new_device_alerts_but_known_device_and_first_sign_in_do_not(client, db, owner):
    _, oh = owner
    joined = await _join(client, db, oh)
    assert _alerts(await _mails(db, joined["email"])) == []  # first ever sign-in
    await _sign_in(client, db, joined)  # same device and network
    assert _alerts(await _mails(db, joined["email"])) == []
    await _sign_in(client, db, joined, agent=SAFARI_IPHONE)
    alerts = _alerts(await _mails(db, joined["email"]))
    assert len(alerts) == 1 and "iPhone" in alerts[0]["text"]
    await _sign_in(client, db, joined, agent=SAFARI_IPHONE)
    assert len(_alerts(await _mails(db, joined["email"]))) == 1


async def test_new_network_alerts_and_same_slash24_does_not(client, db, owner, monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Forwarded-For")
    _, oh = owner
    joined = await _join(client, db, oh)
    await _sign_in(client, db, joined, headers={"X-Forwarded-For": "203.0.113.5"})
    base = len(_alerts(await _mails(db, joined["email"])))
    await _sign_in(client, db, joined, headers={"X-Forwarded-For": "203.0.113.77"})
    assert len(_alerts(await _mails(db, joined["email"]))) == base
    await _sign_in(client, db, joined, headers={"X-Forwarded-For": "198.51.100.9"})
    assert len(_alerts(await _mails(db, joined["email"]))) == base + 1


# -- network allowlist -----------------------------------------------------------------------


async def test_allowlist_blocks_other_networks_everywhere(client, db, owner, monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Forwarded-For")
    monkeypatch.setenv("ADMIN_ALLOWED_IPS", "203.0.113.0/24, 2001:db8::/32")
    _, oh = owner
    inside = {"X-Forwarded-For": "203.0.113.9"}
    outside = {"X-Forwarded-For": "198.51.100.9"}
    blocked = await client.get(f"{T}", headers={**oh, **outside})
    assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "network_not_allowed"
    assert (await client.get(f"{T}", headers={**oh, **inside})).status_code == 200
    login = await client.post(
        f"{A}/login",
        json={"email": "x@example.com", "password": "whatever-password", "code": "123456"},
        headers=outside,
    )
    assert login.status_code == 403
    assert (
        await client.post(f"{A}/password/forgot", json={"email": "x@example.com"}, headers=outside)
    ).status_code == 403
    v6 = {"X-Forwarded-For": "2001:db8::1"}
    assert (await client.get(f"{T}", headers={**oh, **v6})).status_code == 200


async def test_unset_allowlist_is_open_and_bad_entries_fail_startup(client, owner, monkeypatch):
    _, oh = owner
    assert (await client.get(f"{T}", headers=oh)).status_code == 200
    from core.admin_network import assert_admin_networks_valid
    from core.config import ConfigError

    monkeypatch.setenv("ADMIN_ALLOWED_IPS", "10.0.0.0/8, not-an-ip")
    with pytest.raises(ConfigError):
        assert_admin_networks_valid()


async def test_audit_row_templates_the_route_and_keeps_path_params(client, db, owner):
    _, oh = owner
    other, _ = await add_admin(db, role="admin")
    r = await client.post(f"{T}/admins/{other.id}/disable", json=REASON, headers=oh)
    assert r.status_code == 200, r.text[:200]
    row = (
        await db.execute(select(AdminAuditLog).where(AdminAuditLog.action == "request"))
    ).scalar_one()
    assert row.meta["route"] == "/api/v1/admin/team/admins/{admin_id}/disable"
    assert row.meta["params"] == {"admin_id": str(other.id)}
