"""The admin console across domains: finding and inspecting orders, cancelling, helping a
customer, the dashboard and background-job health."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from domains.admin.models import AdminAuditLog
from domains.customers.models import Customer, CustomerAccessLog
from domains.ops.models import DeadLetter, OutboxStatus, TaskOutbox
from domains.orders.models import Order, OrderStatus
from tests.support import ADMIN_ACTOR, make_order, pay_body, register

AD = "/api/v1/admin"
C = "/api/v1/customers"
REASON = {"reason": "customer asked us by phone", "confirmed": True}


async def _audit(db, action) -> list[AdminAuditLog]:
    rows = await db.execute(select(AdminAuditLog).where(AdminAuditLog.action == action))
    return list(rows.scalars())


async def _pay(client, h, order_id):
    r = await client.post(f"/api/v1/payments/orders/{order_id}/pay", json=pay_body(), headers=h)
    assert r.status_code == 201, r.text[:300]
    return r.json()


# -- orders ---------------------------------------------------------------------------------


async def test_find_orders_by_status_email_number_and_date(client, admin_headers):
    h1 = await register(client, "alpha")
    h2 = await register(client, "bravo")
    o1 = await make_order(client, h1, admin_headers)
    o2 = await make_order(client, h2, admin_headers)
    await _pay(client, h2, o2["id"])

    everything = (await client.get(f"{AD}/orders", headers=admin_headers)).json()
    assert everything["total"] == 2 and {i["order_number"] for i in everything["items"]} == {
        o1["order_number"],
        o2["order_number"],
    }
    paid = (await client.get(f"{AD}/orders?status_filter=paid", headers=admin_headers)).json()
    assert [i["order_number"] for i in paid["items"]] == [o2["order_number"]]
    by_email = (await client.get(f"{AD}/orders?email=alpha", headers=admin_headers)).json()
    assert [i["order_number"] for i in by_email["items"]] == [o1["order_number"]]
    assert by_email["items"][0]["customer_email"].startswith("alpha-")
    by_number = (
        await client.get(
            f"{AD}/orders?number={o2['order_number'][:6].lower()}", headers=admin_headers
        )
    ).json()
    assert o2["order_number"] in {i["order_number"] for i in by_number["items"]}
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat().replace("+00:00", "Z")
    assert (
        await client.get(f"{AD}/orders", params={"since": future}, headers=admin_headers)
    ).json()["total"] == 0
    page = (await client.get(f"{AD}/orders?page_size=1", headers=admin_headers)).json()
    assert len(page["items"]) == 1 and page["pages"] == 2
    bad = await client.get(f"{AD}/orders?status_filter=bogus", headers=admin_headers)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_status"


async def test_console_routes_need_an_admin(client):
    h = await register(client)
    assert (await client.get(f"{AD}/orders")).status_code == 401
    assert (await client.get(f"{AD}/orders", headers=h)).status_code == 403
    assert (await client.get(f"{AD}/dashboard", headers=h)).status_code == 403


async def test_order_detail_shows_everything_and_logs_the_phone_read(client, db, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    await _pay(client, h, order["id"])
    r = await client.get(f"{AD}/orders/{order['id']}", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["provider"] and "provider_rationale" in body["price_breakdown"]
    assert (
        body["shipping_address"]["phone"] == "+14155550100"
        and "phone_enc" not in body["shipping_address"]
    )
    assert [p["status"] for p in body["payments"]] == ["confirmed"]
    assert {e["kind"] for e in body["events"]} >= {"created", "paid"}
    assert body["customer_email"] and body["items"][0]["sku"] and body["refund_requests"] == []
    logs = (await db.execute(select(CustomerAccessLog))).scalars().all()
    assert len(logs) == 1 and logs[0].field == "order_phone" and logs[0].admin_actor == ADMIN_ACTOR
    assert (
        await client.get(f"{AD}/orders/{uuid.uuid4()}", headers=admin_headers)
    ).status_code == 404


async def test_admin_cancels_an_unpaid_order_and_refunds_a_paid_one(client, db, admin_headers):
    h = await register(client)
    unpaid = await make_order(client, h, admin_headers)
    r = await client.post(f"{AD}/orders/{unpaid['id']}/cancel", json=REASON, headers=admin_headers)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"

    paid = await make_order(client, h, admin_headers)
    await _pay(client, h, paid["id"])
    r = await client.post(f"{AD}/orders/{paid['id']}/cancel", json=REASON, headers=admin_headers)
    assert r.status_code == 200
    detail = (await client.get(f"{AD}/orders/{paid['id']}", headers=admin_headers)).json()
    assert detail["status"] == "cancelled" and detail["payments"][0]["status"] == "refunded"
    assert any(e["meta"].get("admin_cancel_reason") == REASON["reason"] for e in detail["events"])
    assert len(await _audit(db, "order_cancelled")) == 2

    unconfirmed = await client.post(
        f"{AD}/orders/{paid['id']}/cancel",
        json={**REASON, "confirmed": False},
        headers=admin_headers,
    )
    assert unconfirmed.status_code == 422 and unconfirmed.json()["error"]["code"] == "unconfirmed"


async def test_an_order_in_production_cannot_be_cancelled_here(client, db, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    await _pay(client, h, order["id"])
    await db.execute(
        update(Order).where(Order.id == uuid.UUID(order["id"])).values(status=OrderStatus.ROUTED)
    )
    r = await client.post(f"{AD}/orders/{order['id']}/cancel", json=REASON, headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "order_in_production"


# -- customer support -----------------------------------------------------------------------


async def _customer_id(client, h) -> uuid.UUID:
    return uuid.UUID((await client.get(f"{C}/me", headers=h)).json()["id"])


async def test_sign_a_customer_out(client, db, admin_headers):
    h = await register(client)
    cid = await _customer_id(client, h)
    r = await client.post(f"{AD}/customers/{cid}/sign-out", json=REASON, headers=admin_headers)
    assert r.status_code == 204
    gone = await client.get(f"{C}/me", headers=h)
    assert gone.status_code == 401 and gone.json()["error"]["code"] == "session_ended"
    entry = (await _audit(db, "customer_signed_out"))[0]
    assert entry.target_id == str(cid) and entry.meta["reason"] == REASON["reason"]


async def test_unlock_a_locked_customer(client, db, admin_headers):
    email = f"lock-{uuid.uuid4().hex[:6]}@example.com"
    await client.post(
        f"{C}/register",
        json={
            "email": email,
            "password": "correct-horse-12",
            "phone": "+14155550100",
            "first_name": "Ada",
            "last_name": "Lovelace",
        },
    )
    for _ in range(5):
        await client.post(f"{C}/login", json={"email": email, "password": "wrong-wrong-wrong"})
    assert (
        await client.post(f"{C}/login", json={"email": email, "password": "correct-horse-12"})
    ).status_code == 401
    cid = (await db.execute(select(Customer.id).where(Customer.email == email))).scalar_one()
    assert (
        await client.post(f"{AD}/customers/{cid}/unlock", json=REASON, headers=admin_headers)
    ).status_code == 204
    assert (
        await client.post(f"{C}/login", json={"email": email, "password": "correct-horse-12"})
    ).status_code == 200
    assert len(await _audit(db, "customer_unlocked")) == 1


async def test_confirming_an_email_by_hand_lets_the_customer_check_out(
    client, db, admin_headers, monkeypatch
):
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "true")
    h = await register(client)
    cid = await _customer_id(client, h)
    assert (await client.get(f"{C}/me", headers=h)).json()["email_verified"] is False
    r = await client.post(f"{AD}/customers/{cid}/confirm-email", json=REASON, headers=admin_headers)
    assert r.status_code == 204
    assert (await client.get(f"{C}/me", headers=h)).json()["email_verified"] is True
    assert len(await _audit(db, "customer_email_confirmed")) == 1


async def test_customer_actions_need_confirmation_and_a_real_customer(client, admin_headers):
    for path in ("sign-out", "unlock", "confirm-email"):
        ghost = await client.post(
            f"{AD}/customers/{uuid.uuid4()}/{path}", json=REASON, headers=admin_headers
        )
        assert ghost.status_code == 404 and ghost.json()["error"]["code"] == "customer_not_found"
        bad = await client.post(
            f"{AD}/customers/{uuid.uuid4()}/{path}",
            json={**REASON, "confirmed": False},
            headers=admin_headers,
        )
        assert bad.status_code == 422


# -- dashboard and jobs ---------------------------------------------------------------------


async def test_dashboard_counts_what_needs_attention(client, db, admin_headers):
    h = await register(client)
    await make_order(client, h, admin_headers)  # stays pending
    paid = await make_order(client, h, admin_headers)
    await _pay(client, h, paid["id"])
    await db.execute(
        update(Order)
        .where(Order.id == uuid.UUID(paid["id"]))
        .values(fulfillment_release_at=datetime.now(UTC) + timedelta(minutes=30))
    )
    db.add(
        DeadLetter(
            task_name="notify.send_email",
            dedupe_key="k1",
            last_error="boom",
            payload={"secret": "x"},
        )
    )
    await db.flush()
    r = await client.get(f"{AD}/dashboard?days=7", headers=admin_headers)
    assert r.status_code == 200
    d = r.json()
    assert d["window_days"] == 7 and d["orders_by_status"] == {"pending_payment": 1, "paid": 1}
    assert d["paid_total_minor_by_currency"] == {"USD": paid["total_minor"]}
    assert d["held_orders"] == 1 and d["paid_awaiting_release"] == 0 and d["dead_letters"] == 1
    assert d["new_customers"] == 1 and d["pending_tasks"] >= 1
    bad = await client.get(f"{AD}/dashboard?days=0", headers=admin_headers)
    assert bad.status_code == 422


async def test_dead_letters_list_without_payloads_and_can_be_dismissed(client, db, admin_headers):
    row = DeadLetter(
        task_name="shipping.sync", dedupe_key="k2", last_error="timeout", payload={"to": "a@b.c"}
    )
    db.add(row)
    await db.flush()
    rid = str(row.id)
    listing = await client.get(f"{AD}/ops/dead-letters", headers=admin_headers)
    assert listing.status_code == 200 and listing.json()["items"][0]["task_name"] == "shipping.sync"
    assert "a@b.c" not in listing.text and "payload" not in listing.text
    only = await client.get(f"{AD}/ops/dead-letters?task=other", headers=admin_headers)
    assert only.json()["total"] == 0
    assert (
        await client.post(
            f"{AD}/ops/dead-letters/{rid}/dismiss", json=REASON, headers=admin_headers
        )
    ).status_code == 204
    assert (await client.get(f"{AD}/ops/dead-letters", headers=admin_headers)).json()["total"] == 0
    assert (
        await client.post(
            f"{AD}/ops/dead-letters/{rid}/dismiss", json=REASON, headers=admin_headers
        )
    ).status_code == 404
    assert (await _audit(db, "dead_letter_dismissed"))[0].meta["task"] == "shipping.sync"


async def test_outbox_summary(client, db, admin_headers):
    pending = TaskOutbox(task_name="notify.send_email", payload={})
    done = TaskOutbox(task_name="notify.send_email", payload={})
    done.status = OutboxStatus.DONE
    db.add_all([pending, done])
    await db.flush()
    r = await client.get(f"{AD}/ops/outbox", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["by_status"]["done"] == 1 and r.json()["by_status"]["pending"] >= 1
    assert r.json()["oldest_pending_at"]
