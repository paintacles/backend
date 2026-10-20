"""Customer email controls, the public unsubscribe route, and the Brevo feedback webhook."""

import uuid

import pytest
from sqlalchemy import func, select

from domains.customers.models import Customer
from domains.notify import service, unsubscribe
from domains.notify.models import EmailSuppression, NotificationLog, SuppressionReason
from domains.webhooks.models import ProcessedEvent
from tests.support import register

C = "/api/v1/customers"
PREFS = f"{C}/me/email-preferences"
UNSUB = "/api/v1/email/unsubscribe"
HOOK = "/api/v1/webhooks/brevo"
JSON = {"Content-Type": "application/json"}


async def me(client, h) -> dict:
    return (await client.get(f"{C}/me", headers=h)).json()


# -- the preferences screen --------------------------------------------------------------------


async def test_defaults_and_what_can_never_be_switched_off(client):
    h = await register(client)
    r = await client.get(PREFS, headers=h)
    assert r.status_code == 200
    assert r.json() == {
        "order_updates": True,
        "marketing": False,
        "reviews": True,
        "wishlist_alerts": True,
        "always_sent": ["order_money", "account_security"],
    }


async def test_a_choice_is_kept_and_leaves_the_other_alone(client):
    h = await register(client)
    r = await client.patch(PREFS, json={"order_updates": False}, headers=h)
    assert r.status_code == 200 and r.json()["order_updates"] is False
    assert r.json()["marketing"] is False
    assert (await client.get(PREFS, headers=h)).json()["order_updates"] is False
    back = await client.patch(PREFS, json={"order_updates": True}, headers=h)
    assert back.json()["order_updates"] is True


async def test_marketing_here_and_on_the_profile_are_one_setting(client):
    h = await register(client)
    on = await client.patch(PREFS, json={"marketing": True}, headers=h)
    assert on.json()["marketing"] is True
    profile = await me(client, h)
    assert profile["marketing_emails"] is True
    legacy = await client.patch(f"{C}/me/preferences", json={"marketing_emails": False}, headers=h)
    assert legacy.status_code == 200
    assert (await client.get(PREFS, headers=h)).json()["marketing"] is False


async def test_marketing_consent_time_follows_the_setting(client, db):
    h = await register(client)
    await client.patch(PREFS, json={"marketing": True}, headers=h)
    customer = (await db.execute(select(Customer))).scalars().all()[-1]
    assert customer.marketing_consent_at is not None
    await client.patch(PREFS, json={"marketing": False}, headers=h)
    assert customer.marketing_consent_at is None


@pytest.mark.parametrize(
    "body",
    [
        {"order_money": False},
        {"account_security": False},
        {"receipts": False},
        {"admin": False},
        {"order_updates": "maybe"},
        {"order_updates": None, "nonsense": True},
    ],
)
async def test_naming_something_that_cannot_be_switched_is_refused_not_ignored(client, body):
    h = await register(client)
    r = await client.patch(PREFS, json=body, headers=h)
    assert r.status_code == 422
    assert (await client.get(PREFS, headers=h)).json()["order_updates"] is True


async def test_an_empty_change_is_a_no_op(client):
    h = await register(client)
    r = await client.patch(PREFS, json={}, headers=h)
    assert r.status_code == 200 and r.json()["order_updates"] is True


async def test_you_need_to_be_signed_in_and_only_ever_touch_your_own_choices(client):
    assert (await client.get(PREFS)).status_code == 401
    assert (await client.patch(PREFS, json={"order_updates": False})).status_code == 401
    mine, theirs = await register(client), await register(client)
    await client.patch(PREFS, json={"order_updates": False}, headers=mine)
    assert (await client.get(PREFS, headers=theirs)).json()["order_updates"] is True


# -- the public unsubscribe link ---------------------------------------------------------------


async def customer_id(client, h) -> uuid.UUID:
    return uuid.UUID((await me(client, h))["id"])


async def test_the_link_switches_the_category_off_and_is_safe_to_repeat(client):
    h = await register(client)
    token = unsubscribe.make_token(await customer_id(client, h), "order_updates")
    for _ in range(2):
        r = await client.post(f"{UNSUB}?token={token}")  # no sign-in: a mail client posts this
        assert r.status_code == 200 and r.json() == {"unsubscribed": "order_updates"}
    assert (await client.get(PREFS, headers=h)).json()["order_updates"] is False


async def test_the_wishlist_link_switches_off_wishlist_alerts_and_nothing_else(client):
    h = await register(client)
    await client.patch(PREFS, json={"marketing": True}, headers=h)
    token = unsubscribe.make_token(await customer_id(client, h), "wishlist_alerts")
    for _ in range(2):
        r = await client.post(f"{UNSUB}?token={token}")
        assert r.status_code == 200 and r.json() == {"unsubscribed": "wishlist_alerts"}
    assert (await client.get(PREFS, headers=h)).json() == {
        "order_updates": True,
        "marketing": True,
        "reviews": True,
        "wishlist_alerts": False,
        "always_sent": ["order_money", "account_security"],
    }


async def test_the_reviews_and_wishlist_switches_are_independent(client):
    h = await register(client)
    r = await client.patch(PREFS, json={"reviews": False}, headers=h)
    assert r.json()["reviews"] is False and r.json()["wishlist_alerts"] is True
    r = await client.patch(PREFS, json={"wishlist_alerts": False, "reviews": True}, headers=h)
    assert r.json()["reviews"] is True and r.json()["wishlist_alerts"] is False


async def test_a_compulsory_category_is_refused_not_ignored(client):
    h = await register(client)
    for body in ({"order_money": False}, {"account_security": False}, {"reviews_typo": True}):
        assert (await client.patch(PREFS, json=body, headers=h)).status_code == 422


async def test_the_link_can_stop_marketing_too(client):
    h = await register(client)
    await client.patch(PREFS, json={"marketing": True}, headers=h)
    token = unsubscribe.make_token(await customer_id(client, h), "marketing")
    assert (await client.post(f"{UNSUB}?token={token}")).status_code == 200
    assert (await me(client, h))["marketing_emails"] is False


async def test_a_link_never_switches_anything_on(client):
    h = await register(client)
    token = unsubscribe.make_token(await customer_id(client, h), "marketing")
    await client.post(f"{UNSUB}?token={token}")
    assert (await client.get(PREFS, headers=h)).json()["marketing"] is False


@pytest.mark.parametrize("token", ["", "garbage", "a.b", "e30.e30"])
async def test_a_link_we_did_not_sign_is_a_plain_400(client, token):
    r = await client.post(f"{UNSUB}?token={token}")
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_unsubscribe_link"


async def test_a_link_only_affects_the_customer_it_names(client):
    mine, theirs = await register(client), await register(client)
    token = unsubscribe.make_token(await customer_id(client, mine), "order_updates")
    await client.post(f"{UNSUB}?token={token}")
    assert (await client.get(PREFS, headers=theirs)).json()["order_updates"] is True


async def test_a_link_for_an_account_that_is_gone_is_a_quiet_success(client):
    token = unsubscribe.make_token(uuid.uuid4(), "order_updates")
    assert (await client.post(f"{UNSUB}?token={token}")).status_code == 200


async def test_a_get_does_nothing(client):
    h = await register(client)
    token = unsubscribe.make_token(await customer_id(client, h), "order_updates")
    assert (await client.get(f"{UNSUB}?token={token}")).status_code == 405
    assert (await client.get(PREFS, headers=h)).json()["order_updates"] is True


# -- the Brevo webhook -------------------------------------------------------------------------

SECRET = "brevo-pytest-secret-0123456789abcdef"
REF = "<202610171200.abc123@smtp-relay.mailin.fr>"


async def sent(db, key="evt"):
    await service.should_send(db, "email", key)
    await service.mark_sent(db, "email", key, REF)
    return (await db.execute(select(NotificationLog))).scalars().all()[-1]


def event(name, **extra):
    return {
        "event": name,
        "email": "Dead@Example.com",
        "message-id": REF,
        "subject": "Order PT-1 has shipped",
        "reason": "550 5.1.1 dead@example.com does not exist",
        **extra,
    }


async def test_without_a_secret_it_is_open_outside_production_and_closed_in_it(client, monkeypatch):
    monkeypatch.delenv("BREVO_WEBHOOK_SECRET", raising=False)
    monkeypatch.setenv("ENV", "local")
    assert (await client.post(HOOK, json=event("delivered"))).status_code == 200
    monkeypatch.setenv("ENV", "production")
    r = await client.post(HOOK, json=event("delivered"))
    assert r.status_code == 503 and r.json()["error"]["code"] == "provider_unconfigured"


async def test_a_wrong_or_missing_token_changes_nothing(client, db, monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("BREVO_WEBHOOK_SECRET", SECRET)
    await sent(db)
    for url in (f"{HOOK}/wrong", HOOK):
        r = await client.post(url, json=event("hard_bounce"))
        assert r.status_code == 401
    assert await db.scalar(select(func.count()).select_from(EmailSuppression)) == 0
    assert await db.scalar(select(func.count()).select_from(ProcessedEvent)) == 0


async def test_a_secret_can_be_rotated_with_two_values_live(client, monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("BREVO_WEBHOOK_SECRET", f"{SECRET},{SECRET}-next")
    for token in (SECRET, f"{SECRET}-next"):
        assert (await client.post(f"{HOOK}/{token}", json=event("opened"))).status_code == 200


async def test_a_hard_bounce_marks_the_message_and_stops_future_mail(client, db, monkeypatch):
    monkeypatch.setenv("BREVO_WEBHOOK_SECRET", SECRET)
    row = await sent(db)
    r = await client.post(f"{HOOK}/{SECRET}", json=event("hard_bounce"))
    assert r.status_code == 200 and r.json() == {"applied": 1, "received": 1}
    assert row.bounced_at is not None
    suppression = await service.get_suppression(db, "dead@example.com")
    assert suppression.reason == SuppressionReason.HARD_BOUNCE


async def test_delivered_marks_the_message_without_suppressing_anyone(client, db, monkeypatch):
    monkeypatch.setenv("BREVO_WEBHOOK_SECRET", SECRET)
    row = await sent(db)
    await client.post(f"{HOOK}/{SECRET}", json=event("delivered"))
    assert row.delivered_at is not None
    assert await db.scalar(select(func.count()).select_from(EmailSuppression)) == 0


async def test_a_replayed_event_is_acknowledged_and_changes_nothing(client, db, monkeypatch):
    monkeypatch.setenv("BREVO_WEBHOOK_SECRET", SECRET)
    await sent(db)
    first = await client.post(f"{HOOK}/{SECRET}", json=event("spam"))
    again = await client.post(f"{HOOK}/{SECRET}", json=event("spam"))
    assert first.json()["applied"] == 1 and again.json()["applied"] == 0
    assert again.status_code == 200
    assert await db.scalar(select(func.count()).select_from(EmailSuppression)) == 1


async def test_what_we_keep_of_an_event_holds_no_address_subject_or_reason(client, db, monkeypatch):
    monkeypatch.setenv("BREVO_WEBHOOK_SECRET", SECRET)
    await sent(db)
    await client.post(f"{HOOK}/{SECRET}", json=event("hard_bounce"))
    kept = (
        await db.execute(select(ProcessedEvent).where(ProcessedEvent.provider == "brevo"))
    ).scalar_one()
    dump = str(kept.raw) + str(kept.note) + kept.event_id
    assert "dead@example.com" not in dump.lower() and "shipped" not in dump
    assert kept.raw == {"event": "hard_bounce", "message_id": REF}


async def test_a_batch_is_applied_event_by_event(client, db, monkeypatch):
    monkeypatch.setenv("BREVO_WEBHOOK_SECRET", SECRET)
    await sent(db)
    batch = [event("delivered"), event("hard_bounce", email="b@example.com")]
    r = await client.post(f"{HOOK}/{SECRET}", json=batch)
    assert r.json() == {"applied": 2, "received": 2}


@pytest.mark.parametrize("content", [b"not json", b'"a string"', b"[]", b"[1, 2]", b"null", b"42"])
async def test_a_body_that_is_not_an_event_is_a_400(client, monkeypatch, content):
    monkeypatch.setenv("BREVO_WEBHOOK_SECRET", SECRET)
    r = await client.post(f"{HOOK}/{SECRET}", content=content, headers=JSON)
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_webhook_body"


async def test_an_oversized_batch_is_refused(client, monkeypatch):
    monkeypatch.setenv("BREVO_WEBHOOK_SECRET", SECRET)
    r = await client.post(f"{HOOK}/{SECRET}", json=[event("opened")] * 101)
    assert r.status_code == 400


async def test_an_event_we_cannot_read_is_recorded_not_applied(client, db, monkeypatch):
    monkeypatch.setenv("BREVO_WEBHOOK_SECRET", SECRET)
    r = await client.post(f"{HOOK}/{SECRET}", json={"hello": "world"})
    assert r.status_code == 200 and r.json()["applied"] == 0
    assert (await db.scalar(select(func.count()).select_from(ProcessedEvent))) == 1


async def test_the_secret_in_the_url_never_reaches_the_logs():
    from core.logging import redact

    assert SECRET not in redact(f"POST /api/v1/webhooks/brevo/{SECRET} 200")


# -- the account's own data: export and deletion -------------------------------------------------


async def test_the_data_export_includes_the_email_choices(client):
    h = await register(client)
    await client.patch(PREFS, json={"order_updates": False, "marketing": True}, headers=h)
    r = await client.post(f"{C}/me/export", json={"password": "correct-horse-12"}, headers=h)
    assert r.status_code == 200
    assert r.json()["email_preferences"] == {
        "order_updates": False,
        "marketing": True,
        "reviews": True,
        "wishlist_alerts": True,
    }


async def test_deleting_the_account_removes_its_stored_choices(client, db):
    from domains.notify.models import CustomerEmailPreference

    h = await register(client)
    await client.patch(PREFS, json={"order_updates": False}, headers=h)
    assert await db.scalar(select(func.count()).select_from(CustomerEmailPreference)) == 1
    done = await client.post(
        f"{C}/me/deletion", json={"password": "correct-horse-12", "confirm": True}, headers=h
    )
    assert done.status_code == 204
    assert await db.scalar(select(func.count()).select_from(CustomerEmailPreference)) == 0
