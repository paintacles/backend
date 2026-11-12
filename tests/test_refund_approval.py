"""Refunds need explicit intent: customers ask, an admin decides, nothing moves before."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from domains.ops.models import DeadLetter  # noqa: F401  (keeps model registry complete)
from domains.orders.models import OrderEvent
from domains.payments import service as payments_service
from domains.payments.models import PaymentTransaction, RefundRequest
from shared.providers import ProviderError
from tests.support import ADMIN_ACTOR, make_order, pay_body, register
from tests.test_payments_async import _paid, _txn

ASK = "/api/v1/payments/{}/refund-requests"
ADMIN = "/api/v1/payments/admin"
APPROVAL = {"reason": "Reviewed the photos and agree", "confirmed": True}


async def _ask(client, h, pay_id, amount, reason="defect", **extra):
    return await client.post(
        ASK.format(pay_id), json={"amount_minor": amount, "reason": reason, **extra}, headers=h
    )


async def _setup(client, db, admin_headers, qty=2):
    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers, qty=qty)
    return h, order, pay


async def _count(db, model, *where) -> int:
    return await db.scalar(select(func.count()).select_from(model).where(*where)) or 0


async def test_asking_for_a_refund_moves_no_money(client, db, admin_headers, scripted):
    h, order, pay = await _setup(client, db, admin_headers)
    r = await _ask(client, h, pay["id"], 1000, note="Print is blurry")
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "requested" and body["amount_minor"] == 1000
    assert body["note"] == "Print is blurry" and body["decided_at"] is None
    assert set(body) == {
        "id",
        "payment_id",
        "amount_minor",
        "reason",
        "note",
        "status",
        "decided_at",
        "created_at",
    }  # fmt: skip  (no internal identities leak to customers)

    assert scripted.refund_calls == []  # the provider was never contacted
    assert await _count(db, PaymentTransaction, PaymentTransaction.kind == "refund") == 0
    p = (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()
    assert p["status"] == "confirmed"
    events = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["events"]
    asked = [e for e in events if (e["meta"] or {}).get("refund_requested")]
    assert len(asked) == 1 and asked[0]["actor"].startswith("customer:")


@pytest.mark.parametrize("reason", ["preference", "cancel_pre_production", "bogus"])
async def test_a_customer_cannot_ask_for_a_change_of_mind_refund(
    client, db, admin_headers, scripted, reason
):
    """Made-to-order goods cannot be resold, and a refund involves no return, so a change of
    mind after printing is never a request a customer can file (cancelling in the hold is the
    free way out). Nothing is stored and no event is written."""
    h, order, pay = await _setup(client, db, admin_headers)
    r = await _ask(client, h, pay["id"], 1000, reason)
    assert r.status_code == 422
    assert await _count(db, RefundRequest, RefundRequest.payment_id == uuid.UUID(pay["id"])) == 0
    events = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["events"]
    assert not [e for e in events if (e["meta"] or {}).get("refund_requested")]


async def test_an_admin_can_still_refund_a_change_of_mind_as_goodwill(
    client, db, admin_headers, scripted
):
    _h, _order, pay = await _setup(client, db, admin_headers)
    direct = {"amount_minor": 100, "refund_reason": "preference", **APPROVAL}
    r = await client.post(f"{ADMIN}/{pay['id']}/refunds", json=direct, headers=admin_headers)
    assert r.status_code == 201 and r.json()["reason"] == "preference"


async def test_only_an_admin_can_decide_and_the_old_route_is_gone(
    client, db, admin_headers, scripted
):
    h, _order, pay = await _setup(client, db, admin_headers)
    req = (await _ask(client, h, pay["id"], 500)).json()
    for verb in ("approve", "reject"):
        url = f"{ADMIN}/refund-requests/{req['id']}/{verb}"
        assert (await client.post(url, json=APPROVAL, headers=h)).status_code == 403
        assert (await client.post(url, json=APPROVAL)).status_code == 401
    direct = {"amount_minor": 100, "refund_reason": "lost", **APPROVAL}
    assert (
        await client.post(f"{ADMIN}/{pay['id']}/refunds", json=direct, headers=h)
    ).status_code == 403
    assert (await client.get(f"{ADMIN}/refund-requests", headers=h)).status_code == 403
    old = await client.post(
        f"/api/v1/payments/{pay['id']}/refund",
        json={"amount_minor": 1, "reason": "lost"},
        headers=h,
    )
    assert old.status_code in (404, 405)  # the customer-executes-immediately route no longer exists
    assert scripted.refund_calls == []


async def test_approval_needs_reason_and_explicit_confirmation(client, db, admin_headers, scripted):
    h, _order, pay = await _setup(client, db, admin_headers)
    req = (await _ask(client, h, pay["id"], 500)).json()
    url = f"{ADMIN}/refund-requests/{req['id']}/approve"
    r = await client.post(
        url, json={"reason": "Reviewed the photos", "confirmed": False}, headers=admin_headers
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "unconfirmed"
    r = await client.post(url, json={"reason": "short", "confirmed": True}, headers=admin_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"
    r = await client.post(url, json={"reason": "long enough reason"}, headers=admin_headers)
    assert r.status_code == 422
    r = await client.post(url, json={**APPROVAL, "amount_minor": 99999}, headers=admin_headers)
    assert r.status_code == 422  # an approver cannot change the amount
    assert scripted.refund_calls == []
    status = await db.scalar(
        select(RefundRequest.status).where(RefundRequest.id == uuid.UUID(req["id"]))
    )
    assert status.value == "requested"


async def test_approval_calls_the_provider_once_and_records_who_and_why(
    client, db, admin_headers, scripted
):
    h, order, pay = await _setup(client, db, admin_headers)
    req = (await _ask(client, h, pay["id"], 1000, "defect")).json()
    r = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/approve", json=APPROVAL, headers=admin_headers
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "approved" and out["decided_by"] == ADMIN_ACTOR
    assert out["decision_reason"] == APPROVAL["reason"] and out["decided_at"]
    assert out["payment_status"] == "confirmed" and out["order_id"] == order["id"]
    assert out["requested_by"].startswith("customer:") and out["payment_transaction_id"]

    txn = await _txn(db, "refund")
    assert txn.amount_minor == 1000 and txn.reason == "defect"
    assert str(txn.id) == out["payment_transaction_id"]
    assert [c["ref"] for c in scripted.refund_calls] == [str(txn.id)]
    # The audit ledger names the admin and keeps the reason...
    ledger = (
        await db.scalars(select(OrderEvent).where(OrderEvent.order_id == uuid.UUID(order["id"])))
    ).all()
    approved = [e for e in ledger if (e.meta or {}).get("refund_approved")]
    assert len(approved) == 1 and approved[0].actor == ADMIN_ACTOR
    assert approved[0].meta["decision_reason"] == APPROVAL["reason"]
    # ...while the customer sees the outcome only, never who decided or why.
    events = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["events"]
    shown = [e for e in events if (e["meta"] or {}).get("refund_approved")]
    assert len(shown) == 1 and shown[0]["actor"] == "staff"
    assert set(shown[0]["meta"]) == {"refund_approved", "amount_minor"}


async def test_decisions_are_final(client, db, admin_headers, scripted):
    h, _order, pay = await _setup(client, db, admin_headers)
    a = (await _ask(client, h, pay["id"], 500)).json()
    b = (await _ask(client, h, pay["id"], 500)).json()
    approve = lambda rid: client.post(
        f"{ADMIN}/refund-requests/{rid}/approve", json=APPROVAL, headers=admin_headers
    )
    reject = lambda rid: client.post(
        f"{ADMIN}/refund-requests/{rid}/reject", json=APPROVAL, headers=admin_headers
    )
    assert (await approve(a["id"])).status_code == 200
    again = await approve(a["id"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "refund_request_not_open"
    assert (await reject(a["id"])).status_code == 409
    assert len(scripted.refund_calls) == 1  # never sent twice

    assert (await reject(b["id"])).status_code == 200
    assert (await approve(b["id"])).status_code == 409
    assert len(scripted.refund_calls) == 1
    assert (await approve(str(uuid.uuid4()))).status_code == 404


async def test_rejection_sends_nothing_and_is_visible_to_the_customer(
    client, db, admin_headers, scripted
):
    h, order, pay = await _setup(client, db, admin_headers)
    req = (await _ask(client, h, pay["id"], 500)).json()
    r = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/reject", json=APPROVAL, headers=admin_headers
    )
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert r.json()["decision_reason"] == APPROVAL["reason"]
    assert scripted.refund_calls == []
    mine = (await client.get(ASK.format(pay["id"]), headers=h)).json()
    assert mine["total"] == 1 and mine["items"][0]["status"] == "rejected"
    assert "decision_reason" not in mine["items"][0]
    events = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["events"]
    assert any((e["meta"] or {}).get("refund_rejected") for e in events)
    # the customer may ask again after a rejection
    assert (await _ask(client, h, pay["id"], 500)).status_code == 201


async def test_customer_can_withdraw_only_their_own_open_request(
    client, db, admin_headers, scripted
):
    h, _order, pay = await _setup(client, db, admin_headers)
    other = await register(client)
    req = (await _ask(client, h, pay["id"], 500)).json()
    cancel = f"{ASK.format(pay['id'])}/{req['id']}/cancel"
    assert (await client.post(cancel, headers=other)).status_code == 404
    assert (
        await client.post(f"{ASK.format(uuid.uuid4())}/{req['id']}/cancel", headers=h)
    ).status_code == 404
    r = await client.post(cancel, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert (await client.post(cancel, headers=h)).status_code == 409
    r = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/approve", json=APPROVAL, headers=admin_headers
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "refund_request_not_open"
    assert scripted.refund_calls == []

    approved = (await _ask(client, h, pay["id"], 500)).json()
    await client.post(
        f"{ADMIN}/refund-requests/{approved['id']}/approve", json=APPROVAL, headers=admin_headers
    )
    late = await client.post(f"{ASK.format(pay['id'])}/{approved['id']}/cancel", headers=h)
    assert late.status_code == 409 and late.json()["error"]["code"] == "refund_request_not_open"


async def test_request_rules(client, db, admin_headers, scripted):
    h, order, pay = await _setup(client, db, admin_headers)
    total = order["total_minor"]
    other = await register(client)
    assert (await _ask(client, other, pay["id"], 100)).status_code == 404  # not yours
    assert (await _ask(client, h, str(uuid.uuid4()), 100)).status_code == 404
    over = await _ask(client, h, pay["id"], total + 1)
    assert over.status_code == 409 and over.json()["error"]["code"] == "over_refund"
    assert (await _ask(client, h, pay["id"], 100, reason="whim")).status_code == 422
    assert (await _ask(client, h, pay["id"], 0)).status_code == 422
    assert (await _ask(client, h, pay["id"], 100, note="x" * 501)).status_code == 422
    assert (
        await _ask(client, h, pay["id"], 100, status="approved")
    ).status_code == 422  # extra field
    # open requests reserve room in the ask, so overlapping asks are refused up front
    assert (await _ask(client, h, pay["id"], total * 7 // 10)).status_code == 201
    dup = await _ask(client, h, pay["id"], total * 7 // 10)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "over_refund"
    # a payment that was never captured cannot be refunded
    unpaid = await make_order(client, h, admin_headers)
    scripted.next_charge = []
    from domains.payments.providers import ChargeResult

    scripted.next_charge = [ChargeResult(status="failed", failure="declined")]
    failed = (await client.post(
        f"/api/v1/payments/orders/{unpaid['id']}/pay", json=pay_body(), headers=h
    )).json()  # fmt: skip
    r = await _ask(client, h, failed["id"], 100)
    assert r.status_code == 409 and r.json()["error"]["code"] == "refund_not_allowed"


async def test_open_request_limit(client, db, admin_headers):
    h, _order, pay = await _setup(client, db, admin_headers)
    for _ in range(5):
        assert (await _ask(client, h, pay["id"], 100)).status_code == 201
    r = await _ask(client, h, pay["id"], 100)
    assert r.status_code == 409 and r.json()["error"]["code"] == "too_many_refund_requests"


async def test_approval_rechecks_the_cap_and_leaves_the_request_open(
    client, db, admin_headers, scripted
):
    h, order, pay = await _setup(client, db, admin_headers)
    total = order["total_minor"]
    req = (await _ask(client, h, pay["id"], total * 7 // 10)).json()
    direct = {"amount_minor": total * 5 // 10, "refund_reason": "preference", **APPROVAL}
    assert (
        await client.post(f"{ADMIN}/{pay['id']}/refunds", json=direct, headers=admin_headers)
    ).status_code == 201
    r = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/approve", json=APPROVAL, headers=admin_headers
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "over_refund"
    assert len(scripted.refund_calls) == 1  # only the direct refund went out
    still = await client.get(f"{ADMIN}/refund-requests?status=requested", headers=admin_headers)
    assert [i["id"] for i in still.json()["items"]] == [req["id"]]  # the admin can still reject it
    assert (
        await client.post(
            f"{ADMIN}/refund-requests/{req['id']}/reject", json=APPROVAL, headers=admin_headers
        )
    ).status_code == 200


async def test_admin_direct_refund_has_the_same_safeguards(client, db, admin_headers, scripted):
    h, order, pay = await _setup(client, db, admin_headers)
    url = f"{ADMIN}/{pay['id']}/refunds"
    body = {"amount_minor": 700, "refund_reason": "lost", **APPROVAL}
    r = await client.post(url, json={**body, "confirmed": False}, headers=admin_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "unconfirmed"
    assert (
        await client.post(url, json={**body, "reason": "nope"}, headers=admin_headers)
    ).status_code == 422
    assert (
        await client.post(url, json={**body, "amount_minor": 10**9}, headers=admin_headers)
    ).status_code == 409
    assert (
        await client.post(f"{ADMIN}/{uuid.uuid4()}/refunds", json=body, headers=admin_headers)
    ).status_code == 404
    assert scripted.refund_calls == []

    r = await client.post(url, json=body, headers=admin_headers)
    assert r.status_code == 201 and r.json()["status"] == "approved"
    assert r.json()["requested_by"] == r.json()["decided_by"] == ADMIN_ACTOR
    assert len(scripted.refund_calls) == 1 and scripted.refund_calls[0]["amount_minor"] == 700
    events = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["events"]
    assert any((e["meta"] or {}).get("refund_approved") for e in events)


async def test_provider_outage_after_approval_is_durable_and_replayed(
    client, db, admin_headers, scripted
):
    h, _order, pay = await _setup(client, db, admin_headers)
    req = (await _ask(client, h, pay["id"], 900)).json()
    scripted.next_refund = [ProviderError("timeout")]
    r = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/approve", json=APPROVAL, headers=admin_headers
    )
    assert r.status_code == 503 and r.json()["error"]["code"] == "payment_provider_unavailable"
    row = (
        await db.execute(select(RefundRequest).where(RefundRequest.id == uuid.UUID(req["id"])))
    ).scalar_one()
    assert row.status.value == "approved" and row.payment_transaction_id  # decision is not lost
    assert (await _txn(db, "refund")).status == "initiated"
    again = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/approve", json=APPROVAL, headers=admin_headers
    )
    assert again.status_code == 409  # no second decision
    report = await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(minutes=3))
    assert report["refunds_waiting"] == 1
    assert (await _txn(db, "refund")).status == "pending" and len(scripted.refund_calls) == 2
    assert scripted.refund_calls[0]["ref"] == scripted.refund_calls[1]["ref"]


async def test_admin_queue_filters_and_review_queue_shows_pending_requests(
    client, db, admin_headers, scripted
):
    h, order, pay = await _setup(client, db, admin_headers)
    a = (await _ask(client, h, pay["id"], 100)).json()
    b = (await _ask(client, h, pay["id"], 200)).json()
    await client.post(
        f"{ADMIN}/refund-requests/{b['id']}/reject", json=APPROVAL, headers=admin_headers
    )

    open_ = (await client.get(f"{ADMIN}/refund-requests", headers=admin_headers)).json()
    assert [i["id"] for i in open_["items"]] == [a["id"]] and open_["total"] == 1
    item = open_["items"][0]
    assert item["order_id"] == order["id"] and item["payment_status"] == "confirmed"
    assert item["requested_by"].startswith("customer:")
    rejected = (
        await client.get(f"{ADMIN}/refund-requests?status=rejected", headers=admin_headers)
    ).json()
    assert [i["id"] for i in rejected["items"]] == [b["id"]]
    assert (
        await client.get(f"{ADMIN}/refund-requests?status=bogus", headers=admin_headers)
    ).status_code == 422
    assert (
        await client.get(f"{ADMIN}/refund-requests?page=0", headers=admin_headers)
    ).status_code == 422

    queue = (await client.get("/api/v1/admin/review-queue", headers=admin_headers)).json()["items"]
    mine = [i for i in queue if i["kind"] == "refund_requested"]
    assert len(mine) == 1 and mine[0]["order_id"] == order["id"]


async def test_full_flow_settles_credit_note_and_order(client, db, admin_headers, scripted):
    from domains.billing.models import CreditNote

    h, order, pay = await _setup(client, db, admin_headers)
    req = (await _ask(client, h, pay["id"], order["total_minor"], "defect")).json()
    r = await client.post(
        f"{ADMIN}/refund-requests/{req['id']}/approve", json=APPROVAL, headers=admin_headers
    )
    assert r.json()["payment_status"] == "confirmed"  # still pending at the provider
    t = await _txn(db, "refund")
    scripted.settle_refund(t.provider_ref)
    await payments_service.apply_refund_event(
        db, provider_ref=t.provider_ref, actor="provider:flutterwave"
    )
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "refunded"
    note = (await db.execute(select(CreditNote))).scalar_one()
    assert note.amount_minor == order["total_minor"]
    assert await _count(db, OrderEvent, OrderEvent.order_id == uuid.UUID(order["id"])) >= 5
