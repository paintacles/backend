"""Carts built before sign-in, preferences, the confirmed email change, login lockout, data
export and account deletion."""

import json
import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update

from domains.billing.models import SavedCard, SavedCardStatus
from domains.catalog.models import Variant
from domains.customers.models import (
    Address,
    AuthSession,
    AuthToken,
    Customer,
    CustomerAccessLog,
)
from domains.ops import service as ops_service
from domains.ops.models import OutboxStatus, TaskOutbox
from domains.orders.models import Cart, Order, OrderStatus
from tests.support import make_order, pay_body, register
from tests.test_cart_quote_checkout import _address, _product, _set_rate

C = "/api/v1/customers"
O = "/api/v1/orders"
PASSWORD = "correct-horse-12"


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _signup(client, **over) -> dict:
    body = {
        "email": f"ctl-{uuid.uuid4().hex[:8]}@example.com",
        "password": PASSWORD,
        "phone": "+14155550100",
        "first_name": "Ada",
        "last_name": "Lovelace",
        **over,
    }
    r = await client.post(f"{C}/register", json=body)
    assert r.status_code == 201, r.text[:300]
    return {**r.json(), "password": body["password"], "email": body["email"]}


async def _mails(db, to_email: str) -> list[dict]:
    rows = (
        await db.execute(select(TaskOutbox).where(TaskOutbox.task_name == "notify.send_email"))
    ).scalars()
    return [r.payload for r in rows if r.payload["to_email"] == to_email]


def _token_in(mail: dict) -> str:
    found = re.search(r"token=([A-Za-z0-9_-]+)", mail["text"])
    assert found, mail["text"]
    return found.group(1)


# -- a cart built before sign-in -----------------------------------------------------------


async def test_a_signed_out_cart_can_be_priced_then_merged_after_sign_in(client, admin_headers):
    _, (v1, v2) = await _product(client, admin_headers, price=2500, variants=2)
    lines = [{"variant_id": v1, "quantity": 2}, {"variant_id": v2, "quantity": 1}]
    preview = await client.post(f"{O}/cart-preview", json={"items": lines})  # no sign-in
    assert preview.status_code == 200
    body = preview.json()
    assert body["subtotal_minor"] == 7500 and body["has_unavailable"] is False
    assert {i["sku"] for i in body["items"]} and all(i["available"] for i in body["items"])

    user = await _signup(client)
    h = _bearer(user["token"])
    merged = await client.post(f"{O}/carts/merge", json={"items": lines}, headers=h)
    assert merged.status_code == 200 and merged.json()["skipped"] == []
    cart = merged.json()["cart"]
    assert cart["subtotal_minor"] == body["subtotal_minor"]  # the preview told the truth
    again = await client.post(f"{O}/carts/merge", json={"items": lines}, headers=h)
    assert again.json()["cart"]["id"] == cart["id"]
    assert {i["quantity"] for i in again.json()["cart"]["items"]} == {1, 2}  # a retry adds nothing
    bigger = await client.post(
        f"{O}/carts/merge", json={"items": [{"variant_id": v1, "quantity": 5}]}, headers=h
    )
    quantities = {i["variant_id"]: i["quantity"] for i in bigger.json()["cart"]["items"]}
    assert quantities[v1] == 5 and quantities[v2] == 1


async def test_merge_skips_what_cannot_be_bought_and_keeps_the_rest(client, db, admin_headers):
    _, (ok,) = await _product(client, admin_headers)
    _, (gone,) = await _product(client, admin_headers)
    await db.execute(
        update(Variant)
        .where(Variant.id == uuid.UUID(gone))
        .values(attributes={"provider_enabled": False})
    )
    ghost = str(uuid.uuid4())
    user = await _signup(client)
    items = [{"variant_id": v, "quantity": 1} for v in (ok, gone, ghost)]
    r = await client.post(f"{O}/carts/merge", json={"items": items}, headers=_bearer(user["token"]))
    assert r.status_code == 200
    assert [i["variant_id"] for i in r.json()["cart"]["items"]] == [ok]
    assert {s["variant_id"]: s["reason"] for s in r.json()["skipped"]} == {
        gone: "retired",  # the provider stopped offering it
        ghost: "retired",  # unknown to us
    }
    preview = await client.post(f"{O}/cart-preview", json={"items": items})
    assert preview.json()["has_unavailable"] is True


async def test_preview_converts_currency_and_refuses_unknown_ones(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers, price=2500)
    await _set_rate(client, admin_headers, "EUR", "0.74", 50)
    eur = await client.post(
        f"{O}/cart-preview", json={"items": [{"variant_id": vid, "quantity": 2}], "currency": "eur"}
    )
    assert eur.status_code == 200 and eur.json()["currency"] == "EUR"
    assert eur.json()["subtotal_minor"] == 2 * eur.json()["items"][0]["unit_minor"] > 0
    bad = await client.post(
        f"{O}/cart-preview", json={"items": [{"variant_id": vid, "quantity": 1}], "currency": "JPY"}
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "unsupported_currency"
    assert (await client.post(f"{O}/cart-preview", json={"items": []})).status_code == 422
    assert (await client.post(f"{O}/carts/merge", json={"items": []})).status_code == 401


# -- preferences ---------------------------------------------------------------------------


async def test_marketing_email_is_opt_in_and_the_consent_is_dated(client, db):
    user = await _signup(client)
    h = _bearer(user["token"])
    assert user["customer"]["marketing_emails"] is False
    on = await client.patch(f"{C}/me/preferences", json={"marketing_emails": True}, headers=h)
    assert on.status_code == 200 and on.json()["marketing_emails"] is True
    stored = (
        await db.execute(select(Customer).where(Customer.email == user["email"]))
    ).scalar_one()
    assert stored.marketing_consent_at is not None
    off = await client.patch(f"{C}/me/preferences", json={"marketing_emails": False}, headers=h)
    assert off.json()["marketing_emails"] is False
    await db.refresh(stored)
    assert stored.marketing_consent_at is None
    joined = await _signup(client, marketing_emails=True)
    assert joined["customer"]["marketing_emails"] is True


async def test_preferences_and_profile_routes_do_not_overlap(client):
    user = await _signup(client)
    h = _bearer(user["token"])
    for body in (
        {"preferred_currency": "EUR"},
        {"email": "x@example.com"},
        {"marketing_emails": True},
    ):
        assert (await client.patch(f"{C}/me", json=body, headers=h)).status_code == 422
    assert (
        await client.patch(f"{C}/me/preferences", json={"first_name": "x"}, headers=h)
    ).status_code == 422


# -- changing the email --------------------------------------------------------------------


async def test_email_changes_only_after_the_new_address_confirms(client, db):
    user = await _signup(client)
    h = _bearer(user["token"])
    new = f"moved-{uuid.uuid4().hex[:6]}@example.com"
    wrong = await client.post(
        f"{C}/me/email", json={"new_email": new, "password": "nope-nope-nope"}, headers=h
    )
    assert wrong.status_code == 401 and wrong.json()["error"]["code"] == "invalid_credentials"
    same = await client.post(
        f"{C}/me/email", json={"new_email": user["email"].upper(), "password": PASSWORD}, headers=h
    )
    assert same.status_code == 422 and same.json()["error"]["code"] == "email_unchanged"
    other = await _signup(client)
    taken = await client.post(
        f"{C}/me/email", json={"new_email": other["email"], "password": PASSWORD}, headers=h
    )
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "email_taken"

    ok = await client.post(
        f"{C}/me/email", json={"new_email": new, "password": PASSWORD}, headers=h
    )
    assert ok.status_code == 202 and ok.json() == {"pending_email": new}
    assert (await client.get(f"{C}/me", headers=h)).json()["email"] == user["email"]  # not yet
    link = (await _mails(db, new))[0]
    assert "/confirm-email-change?token=" in link["text"]
    assert any("change requested" in m["subject"] for m in await _mails(db, user["email"]))
    again = await client.post(
        f"{C}/me/email", json={"new_email": new, "password": PASSWORD}, headers=h
    )
    assert again.status_code == 429 and again.json()["error"]["code"] == "resend_too_soon"

    done = await client.post(f"{C}/confirm-email-change", json={"token": _token_in(link)})
    assert (
        done.status_code == 200
        and done.json()["email"] == new
        and done.json()["email_verified"] is True
    )
    assert any(
        m["subject"] == "Your account email was changed" for m in await _mails(db, user["email"])
    )
    spent = await client.post(f"{C}/confirm-email-change", json={"token": _token_in(link)})
    assert spent.status_code == 400
    assert (
        await client.post(f"{C}/login", json={"email": new, "password": PASSWORD})
    ).status_code == 200
    assert (
        await client.post(f"{C}/login", json={"email": user["email"], "password": PASSWORD})
    ).status_code == 401


async def test_a_link_for_an_address_taken_in_the_meantime_fails(client, db):
    user = await _signup(client)
    new = f"race-{uuid.uuid4().hex[:6]}@example.com"
    await client.post(
        f"{C}/me/email",
        json={"new_email": new, "password": PASSWORD},
        headers=_bearer(user["token"]),
    )
    await _signup(client, email=new)  # someone else registers it first
    r = await client.post(
        f"{C}/confirm-email-change", json={"token": _token_in((await _mails(db, new))[0])}
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_taken"


# -- lockout -------------------------------------------------------------------------------


async def test_five_wrong_passwords_lock_sign_in_until_a_reset(client, db):
    user = await _signup(client)
    login = {"email": user["email"]}
    for _ in range(5):
        r = await client.post(f"{C}/login", json={**login, "password": "wrong-wrong-wrong"})
        assert r.status_code == 401
    # Locked: even the right password is refused, with the same answer as any other failure.
    locked = await client.post(f"{C}/login", json={**login, "password": PASSWORD})
    assert locked.status_code == 401 and locked.json()["error"]["code"] == "invalid_credentials"
    assert any(
        m["subject"] == "Too many failed sign-in attempts" for m in await _mails(db, user["email"])
    )

    await client.post(f"{C}/password/forgot", json=login)
    mail = next(m for m in await _mails(db, user["email"]) if m["subject"] == "Reset your password")
    new = "brand-new-pass-77"
    reset = await client.post(
        f"{C}/password/reset", json={"token": _token_in(mail), "new_password": new}
    )
    assert reset.status_code == 204
    assert (await client.post(f"{C}/login", json={**login, "password": new})).status_code == 200


async def test_failures_expire_and_success_resets_the_count(client, db):
    user = await _signup(client)
    login = {"email": user["email"]}
    for _ in range(4):
        await client.post(f"{C}/login", json={**login, "password": "wrong-wrong-wrong"})
    assert (
        await client.post(f"{C}/login", json={**login, "password": PASSWORD})
    ).status_code == 200
    for _ in range(4):  # the count started over
        await client.post(f"{C}/login", json={**login, "password": "wrong-wrong-wrong"})
    await db.execute(
        update(Customer).values(failed_login_at=datetime.now(UTC) - timedelta(hours=1))
    )
    await client.post(
        f"{C}/login", json={**login, "password": "wrong-wrong-wrong"}
    )  # old failures lapsed
    assert (
        await client.post(f"{C}/login", json={**login, "password": PASSWORD})
    ).status_code == 200


async def test_reconfirming_with_a_password_is_throttled_too(client):
    user = await _signup(client)
    h = _bearer(user["token"])
    for _ in range(5):
        r = await client.post(f"{C}/me/export", json={"password": "wrong-wrong-wrong"}, headers=h)
        assert r.status_code == 401
    locked = await client.post(f"{C}/me/export", json={"password": PASSWORD}, headers=h)
    assert locked.status_code == 429 and locked.json()["error"]["code"] == "too_many_attempts"
    assert locked.json()["error"]["meta"]["retry_after_seconds"] > 0


async def test_unknown_and_wrong_credentials_look_the_same(client):
    user = await _signup(client)
    a = await client.post(
        f"{C}/login", json={"email": user["email"], "password": "wrong-wrong-wrong"}
    )
    b = await client.post(
        f"{C}/login", json={"email": "nobody@example.com", "password": "wrong-wrong-wrong"}
    )
    assert a.status_code == b.status_code == 401 and a.json()["error"] == b.json()["error"]


# -- export --------------------------------------------------------------------------------


async def test_export_has_everything_and_none_of_the_internals(client, db, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    me = (await client.get(f"{C}/me", headers=h)).json()
    await db.execute(update(Customer).where(Customer.id == uuid.UUID(me["id"])).values())
    db.add(
        CustomerAccessLog(
            customer_id=uuid.UUID(me["id"]), admin_actor="admin:secret-id", field="phone"
        )
    )
    await db.flush()

    assert (
        await client.post(f"{C}/me/export", json={"password": "wrong-wrong-wrong"}, headers=h)
    ).status_code == 401
    r = await client.post(f"{C}/me/export", json={"password": PASSWORD}, headers=h)
    assert r.status_code == 200
    assert (
        "attachment" in r.headers["content-disposition"]
        and r.headers["cache-control"] == "no-store"
    )
    doc = json.loads(r.text)
    assert doc["profile"]["email"] == me["email"] and doc["profile"]["phone"] == "+14155550100"
    assert [o["order_number"] for o in doc["orders"]] == [order["order_number"]]
    assert doc["orders"][0]["provider"] is None and "provider_rationale" not in r.text
    assert doc["staff_access_to_personal_data"][0]["field"] == "phone"
    assert "admin:secret-id" not in r.text and "password" not in doc["profile"]
    assert any(m["subject"] == "Your data was downloaded" for m in await _mails(db, me["email"]))


# -- deletion ------------------------------------------------------------------------------


async def test_deletion_asks_for_the_password_and_a_confirmation(client):
    user = await _signup(client)
    h = _bearer(user["token"])
    assert (
        await client.post(
            f"{C}/me/deletion", json={"password": PASSWORD, "confirm": False}, headers=h
        )
    ).status_code == 422
    wrong = await client.post(
        f"{C}/me/deletion", json={"password": "wrong-wrong-wrong", "confirm": True}, headers=h
    )
    assert wrong.status_code == 401
    assert (await client.get(f"{C}/me", headers=h)).status_code == 200  # nothing happened


async def test_an_order_in_production_blocks_deletion(client, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    paid = await client.post(
        f"/api/v1/payments/orders/{order['id']}/pay", json=pay_body(), headers=h
    )
    assert paid.status_code == 201, paid.text[:300]
    r = await client.post(
        f"{C}/me/deletion", json={"password": PASSWORD, "confirm": True}, headers=h
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "account_has_open_orders"
    assert r.json()["error"]["meta"]["order_numbers"] == [order["order_number"]]


async def test_deletion_strips_the_account_but_keeps_the_books(client, db, admin_headers):
    h = await register(client)
    me = (await client.get(f"{C}/me", headers=h)).json()
    cid = uuid.UUID(me["id"])
    order = await make_order(client, h, admin_headers)  # left unpaid: cancelled by the deletion
    await _address(client, h)
    db.add(
        SavedCard(
            customer_id=cid,
            provider="test",
            provider_payment_method_id="pm_secret",
            last4="4242",
            expiry_month=9,
            expiry_year=2099,
        )
    )
    done = await ops_service.enqueue(
        db, "notify.send_email", {"to_email": me["email"], "subject": "old"}
    )
    done.status = OutboxStatus.DONE
    done_id = done.id
    await db.flush()

    r = await client.post(
        f"{C}/me/deletion", json={"password": PASSWORD, "confirm": True}, headers=h
    )
    assert r.status_code == 204, r.text[:300]

    gone = await client.get(f"{C}/me", headers=h)
    assert gone.status_code == 401 and gone.json()["error"]["code"] == "session_ended"
    assert (
        await client.post(f"{C}/login", json={"email": me["email"], "password": PASSWORD})
    ).status_code == 401

    row = (await db.execute(select(Customer).where(Customer.id == cid))).scalar_one()
    await db.refresh(row)
    assert row.email == f"deleted-{cid.hex}@deleted.invalid" and row.deleted_at is not None
    assert row.first_name is None and row.phone == "-" and row.password_hash == "!"
    for model in (Address, AuthSession, AuthToken, Cart):
        assert (
            await db.scalar(select(func.count()).select_from(model).where(model.customer_id == cid))
            == 0
        )
    card = (await db.execute(select(SavedCard).where(SavedCard.customer_id == cid))).scalar_one()
    assert card.status == SavedCardStatus.DELETED and card.provider_payment_method_id.startswith(
        "deleted:"
    )
    kept = (await db.execute(select(Order).where(Order.customer_id == cid))).scalar_one()
    await db.refresh(kept)
    assert kept.order_number == order["order_number"] and kept.status == OrderStatus.CANCELLED
    assert set(kept.shipping_address) == {"country", "province", "deleted"}
    assert (
        await db.scalar(
            select(func.count())
            .select_from(TaskOutbox)
            .where(TaskOutbox.status == OutboxStatus.DONE, TaskOutbox.id == done_id)
        )
        == 0
    )
    assert any("deleted" in m["subject"] for m in await _mails(db, me["email"]))
    # The address is free again.
    again = await client.post(
        f"{C}/register",
        json={
            "email": me["email"],
            "password": PASSWORD,
            "phone": "+14155550100",
            "first_name": "Ada",
            "last_name": "Lovelace",
        },
    )
    assert again.status_code == 201


async def test_nothing_is_sent_to_a_deleted_account(client, db):
    from workers import dispatch

    before = await db.scalar(select(func.count()).select_from(TaskOutbox))
    await dispatch.enqueue_account_email(
        db, kind="password_changed", dedupe="x", to_email="deleted-abc@deleted.invalid", to_name=""
    )
    assert await db.scalar(select(func.count()).select_from(TaskOutbox)) == before


# -- outbox retention ----------------------------------------------------------------------


async def test_finished_outbox_rows_are_purged_after_retention(client, db):
    rows = [
        await ops_service.enqueue(db, "notify.send_email", {"to_email": f"{n}@example.com"})
        for n in "abc"
    ]
    old, fresh, pending = (r.id for r in rows)
    for row in rows[:2]:
        row.status = OutboxStatus.DONE
    await db.flush()
    await db.execute(
        update(TaskOutbox)
        .where(TaskOutbox.id == old)
        .values(updated_at=datetime.now(UTC) - timedelta(days=30))
    )
    assert await ops_service.purge_finished(db, timedelta(days=14)) == 1
    left = set((await db.execute(select(TaskOutbox.id))).scalars())
    assert old not in left and fresh in left and pending in left
