"""Refund decision emails, and cancelling a paid order opening a refund REQUEST."""

import inspect
import uuid

from sqlalchemy import func, select

from domains.ops.models import DeadLetter, TaskOutbox
from domains.payments import service as payments_service
from domains.payments.models import PaymentTransaction, RefundRequest
from domains.payments.providers import ChargeResult
from shared.notify_templates import render
from tests.support import make_order, register
from tests.test_payments_async import REDIRECT, _paid, _pay, _txn
from workers.tasks.notify import run_send_email

ADMIN = "/api/v1/payments/admin"
SECRET_NOTE = "INTERNAL: customer flagged by fraud team, see ticket 4411"
DECISION = {"reason": SECRET_NOTE, "confirmed": True}


async def _emails(db, kind: str) -> list[TaskOutbox]:
    rows = await db.execute(
        select(TaskOutbox).where(TaskOutbox.dedupe_key.like(f"refund-request:%:{kind}"))
    )
    return list(rows.scalars())


async def _ask(client, h, pay_id, amount=1000):
    r = await client.post(
        f"/api/v1/payments/{pay_id}/refund-requests",
        json={"amount_minor": amount, "reason": "defect"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    return r.json()


# -- emails ------------------------------------------------------------------------------


async def test_approval_queues_one_email_in_the_decision_transaction(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers)
    req = await _ask(client, h, pay["id"], 1250)
    assert await _emails(db, "approved") == []  # asking sends nothing to the customer
    r = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/approve", json=DECISION, headers=admin_headers
    )
    assert r.status_code == 200
    (row,) = await _emails(db, "approved")
    assert row.dedupe_key == f"refund-request:{req['id']}:approved"
    assert row.task_name == "notify.send_email" and row.status.value == "pending"
    p = row.payload
    assert p["to_email"].endswith("@example.com") and p["to_name"] == "Ada"
    assert order["order_number"] in p["subject"] and "approved" in p["subject"]
    assert "$12.50" in p["html"] and "3 to 15 days" in p["html"] and "<table" in p["html"]
    inspect.signature(run_send_email).bind(**p)  # runs unchanged under taskiq and the route pull
    assert (
        SECRET_NOTE not in p["html"] and SECRET_NOTE not in p["text"] and "4411" not in p["subject"]
    )
    assert await _emails(db, "declined") == []


async def test_rejection_emails_the_customer_without_the_internal_reason(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers)
    req = await _ask(client, h, pay["id"], 800)
    r = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/reject", json=DECISION, headers=admin_headers
    )
    assert r.status_code == 200
    (row,) = await _emails(db, "declined")
    p = row.payload
    assert row.dedupe_key == f"refund-request:{req['id']}:declined"
    assert order["order_number"] in p["subject"] and "$8.00" in p["html"]
    assert "reply to this email" in p["html"].lower()
    assert (
        SECRET_NOTE not in p["html"] and SECRET_NOTE not in p["text"] and "fraud" not in p["html"]
    )
    assert scripted.refund_calls == [] and await _emails(db, "approved") == []


async def test_direct_admin_refund_also_tells_the_customer(client, db, admin_headers, scripted):
    h = await register(client)
    _order, pay = await _paid(client, db, h, admin_headers)
    body = {"amount_minor": 500, "refund_reason": "lost", **DECISION}
    assert (
        await client.post(f"{ADMIN}/{pay['id']}/refunds", json=body, headers=admin_headers)
    ).status_code == 201
    (row,) = await _emails(db, "approved")
    assert row.payload["to_email"].endswith("@example.com") and "$5.00" in row.payload["html"]


async def test_failed_decision_sends_no_email(client, db, admin_headers, scripted):
    h = await register(client)
    _order, pay = await _paid(client, db, h, admin_headers)
    req = await _ask(client, h, pay["id"], 500)
    unconfirmed = {"reason": "long enough reason", "confirmed": False}
    r = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/approve", json=unconfirmed, headers=admin_headers
    )
    assert r.status_code == 422
    assert await _emails(db, "approved") == [] and await _emails(db, "declined") == []
    # a decided request cannot be decided (or emailed) again
    await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/reject", json=DECISION, headers=admin_headers
    )
    again = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/approve", json=DECISION, headers=admin_headers
    )
    assert again.status_code == 409
    assert len(await _emails(db, "declined")) == 1 and await _emails(db, "approved") == []


def test_templates_escape_html_and_stay_generic():
    ctx = {"order_number": "P-<b>1", "amount": "$1.00", "requested_on": "2026-10-14"}
    for name in ("refund_approved", "refund_declined"):
        subject, html, text = render(name, ctx)
        assert "<b>" not in html and "&lt;b&gt;" in html
        assert "{amount}" not in html and "{order_number}" not in html  # no unfilled tokens
        assert subject and text


# -- cancel link ---------------------------------------------------------------------------


async def test_cancelling_a_paid_order_opens_a_refund_request_not_a_refund(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _pay_row = await _paid(client, db, h, admin_headers)
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"

    assert scripted.refund_calls == []  # nothing is refunded automatically
    assert (
        await db.scalar(
            select(func.count())
            .select_from(PaymentTransaction)
            .where(PaymentTransaction.kind == "refund")
        )
        == 0
    )
    payment = (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()
    assert payment["status"] == "confirmed"
    (req,) = (await db.execute(select(RefundRequest))).scalars().all()
    assert req.status.value == "requested" and req.amount_minor == order["total_minor"]
    assert req.reason == "cancel_pre_production" and req.requested_by.startswith("customer:")
    assert req.note == "Order cancelled by the customer"
    events = r.json()["events"]
    assert any((e["meta"] or {}).get("refund_requested") == str(req.id) for e in events)

    queue = (await client.get(f"{ADMIN}/refund-requests", headers=admin_headers)).json()["items"]
    assert [i["id"] for i in queue] == [str(req.id)] and queue[0]["order_id"] == order["id"]

    # an admin approves it like any other request, and the usual machinery finishes it
    ok = await client.post(
        f"{ADMIN}/refund-requests/{req.id}/approve", json=DECISION, headers=admin_headers
    )
    assert ok.status_code == 200 and len(scripted.refund_calls) == 1
    assert scripted.refund_calls[0]["amount_minor"] == order["total_minor"]
    (mail,) = await _emails(db, "approved")
    assert "$" in mail.payload["html"]
    t = await _txn(db, "refund")
    scripted.settle_refund(t.provider_ref)
    done = await payments_service.apply_refund_event(
        db, provider_ref=t.provider_ref, actor="provider:flutterwave"
    )
    assert done.status.value == "refunded"
    # the order stays cancelled (it is already terminal); the refund still settles
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "cancelled"


async def test_cancelling_an_unpaid_order_opens_nothing(client, db, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    assert (await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)).status_code == 200
    assert await db.scalar(select(func.count()).select_from(RefundRequest)) == 0


async def test_cancelling_twice_or_after_a_failed_payment_opens_nothing_extra(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _pay_row = await _paid(client, db, h, admin_headers)
    assert (await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)).status_code == 200
    again = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)
    assert again.status_code == 409
    assert await db.scalar(select(func.count()).select_from(RefundRequest)) == 1

    failed_order = await make_order(client, h, admin_headers)
    scripted.next_charge = [ChargeResult(status="failed", failure="declined")]
    await _pay(client, h, failed_order["id"])
    assert (
        await client.post(f"/api/v1/orders/{failed_order['id']}/cancel", headers=h)
    ).status_code == 200
    assert (
        await db.scalar(select(func.count()).select_from(RefundRequest)) == 1
    )  # still just the first


async def test_other_customers_cannot_cancel_and_open_requests(client, db, admin_headers):
    h, other = await register(client), await register(client)
    order, _pay_row = await _paid(client, db, h, admin_headers)
    assert (
        await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=other)
    ).status_code == 404
    assert await db.scalar(select(func.count()).select_from(RefundRequest)) == 0


async def test_routed_orders_still_cannot_be_cancelled_by_the_customer(client, db, admin_headers):
    from domains.orders import service as orders_service

    h = await register(client)
    order, _pay_row = await _paid(client, db, h, admin_headers)
    await orders_service.mark_routed(db, uuid.UUID(order["id"]), "system:test")
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)
    assert r.status_code == 409
    assert await db.scalar(select(func.count()).select_from(RefundRequest)) == 0


async def test_money_captured_after_cancellation_opens_a_request_and_alerts(
    client, db, admin_headers, scripted
):
    h = await register(client)
    scripted.next_charge = [ChargeResult(status="requires_action", next_action=REDIRECT)]
    order = await make_order(client, h, admin_headers)
    await _pay(client, h, order["id"])
    txn = await _txn(db)
    assert (await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)).status_code == 200
    assert (
        await db.scalar(select(func.count()).select_from(RefundRequest)) == 0
    )  # nothing was paid yet

    scripted.settle(txn.provider_ref)  # the customer finishes 3DS after the cancel
    result = await payments_service.apply_charge_event(
        db, provider_ref=txn.provider_ref, actor="provider:flutterwave"
    )
    assert result.status.value == "confirmed"
    (req,) = (await db.execute(select(RefundRequest))).scalars().all()
    assert req.status.value == "requested" and req.amount_minor == order["total_minor"]
    assert req.requested_by == "provider:flutterwave" and "cancelled" in (req.note or "")
    assert scripted.refund_calls == []
    alerts = (
        (
            await db.execute(
                select(DeadLetter).where(DeadLetter.task_name == "payments.paid_order_not_payable")
            )
        )
        .scalars()
        .all()
    )
    assert len(alerts) == 1
    # re-delivering the same event does not open a second request
    await payments_service.apply_charge_event(
        db, provider_ref=txn.provider_ref, actor="provider:flutterwave"
    )
    assert await db.scalar(select(func.count()).select_from(RefundRequest)) == 1
