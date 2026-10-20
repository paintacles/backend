"""Guards found while validating the review desk: a frozen mismatch stays frozen, a
permanently rejected refund fails instead of replaying forever, and customers never see
internal order events (admin identity, decision reasons, provider detail)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select

from domains.ops.models import DeadLetter
from domains.payments import service as payments_service
from domains.payments.models import PaymentTransaction
from domains.payments.providers import ChargeResult
from shared.providers import ProviderNotFound, ProviderRequestRejected
from tests.support import make_order, pay_body, register

ACTOR = "provider:flutterwave"
ADMIN = "/api/v1/payments/admin"
REDIRECT = {"type": "redirect_url", "url": "https://bank.example/3ds?t=abc"}
REASON = "Checked against the provider dashboard"


async def _paid(client, headers, admin_headers):
    order = await make_order(client, headers, admin_headers)
    r = await client.post(
        f"/api/v1/payments/orders/{order['id']}/pay", json=pay_body(), headers=headers
    )
    assert r.status_code == 201 and r.json()["status"] == "confirmed", r.text
    return order, r.json()


async def _direct_refund(client, admin_headers, payment_id, amount=500):
    return await client.post(
        f"{ADMIN}/{payment_id}/refunds",
        json={"amount_minor": amount, "refund_reason": "lost", "reason": REASON, "confirmed": True},
        headers=admin_headers,
    )


# -- a frozen mismatch is evidence: a webhook redelivery must not release it -----------


async def test_frozen_mismatch_is_not_unfrozen_by_a_later_agreeing_read(
    client, db, admin_headers, scripted
):
    h = await register(client)
    scripted.next_charge = [ChargeResult(status="requires_action", next_action=REDIRECT)]
    order = await make_order(client, h, admin_headers)
    pay = (
        await client.post(f"/api/v1/payments/orders/{order['id']}/pay", json=pay_body(), headers=h)
    ).json()
    txn = (
        (
            await db.execute(
                select(PaymentTransaction).where(PaymentTransaction.payment_id == UUID(pay["id"]))
            )
        )
        .scalars()
        .one()
    )
    scripted.settle(txn.provider_ref, amount_minor=1)
    await payments_service.apply_charge_event(db, provider_ref=txn.provider_ref, actor=ACTOR)
    assert txn.status == "mismatch"

    scripted.settle(txn.provider_ref, amount_minor=pay["amount_minor"])  # the read now agrees
    result = await payments_service.apply_charge_event(
        db, provider_ref=txn.provider_ref, actor=ACTOR
    )
    assert result.status.value == "requires_action" and txn.status == "mismatch"
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "pending_payment"
    alerts = (
        await db.scalars(
            select(DeadLetter).where(DeadLetter.task_name == "payments.charge_mismatch")
        )
    ).all()
    assert len(alerts) == 1 and alerts[0].attempts == 1  # and it does not re-alert


# -- a refund the provider refuses for good is a failed refund, not a retry loop -------


async def test_permanently_rejected_refund_fails_once_and_frees_the_cap(
    client, db, admin_headers, scripted
):
    h = await register(client)
    _order, pay = await _paid(client, h, admin_headers)
    scripted.next_refund = [ProviderRequestRejected("refused", 422, "9999999")]
    r = await _direct_refund(client, admin_headers, pay["id"])
    assert r.status_code == 201 and r.json()["status"] == "approved"  # the decision stands
    txn = (
        await db.scalars(select(PaymentTransaction).where(PaymentTransaction.kind == "refund"))
    ).one()
    assert txn.status == "failed" and txn.raw["failure"] == "rejected"
    alerts = (
        await db.scalars(select(DeadLetter).where(DeadLetter.task_name == "payments.refund_failed"))
    ).all()
    assert len(alerts) == 1

    for hours in (1, 2, 3):  # the sweep has nothing left to replay
        report = await payments_service.reconcile(
            db, now=datetime.now(UTC) + timedelta(hours=hours)
        )
        assert report["errors"] == 0 and report["refunds_settled"] == 0
    assert len(scripted.refund_calls) == 1

    again = await _direct_refund(client, admin_headers, pay["id"], amount=2500)  # cap is free
    assert again.status_code == 201


async def test_refund_for_a_charge_the_provider_does_not_know_fails_definitively(
    client, db, admin_headers, scripted
):
    h = await register(client)
    _order, pay = await _paid(client, h, admin_headers)
    scripted.next_refund = [ProviderNotFound("no such charge")]
    r = await _direct_refund(client, admin_headers, pay["id"])
    assert r.status_code == 201
    txn = (
        await db.scalars(select(PaymentTransaction).where(PaymentTransaction.kind == "refund"))
    ).one()
    assert txn.status == "failed"


async def test_idempotency_conflict_on_refund_stays_unknown_and_retryable(
    client, db, admin_headers, scripted
):
    h = await register(client)
    _order, pay = await _paid(client, h, admin_headers)
    scripted.next_refund = [ProviderRequestRejected("conflict", 409, "1409")]
    r = await _direct_refund(client, admin_headers, pay["id"])
    assert r.status_code == 503 and r.json()["error"]["code"] == "payment_provider_unavailable"
    txn = (
        await db.scalars(select(PaymentTransaction).where(PaymentTransaction.kind == "refund"))
    ).one()
    assert txn.status == "initiated"  # a refund may exist at the provider: the sweep resolves it
    assert await db.scalar(select(func.count()).select_from(DeadLetter)) == 0


# -- customers never see internal order events ----------------------------------------


async def test_customer_order_events_hide_admin_identity_and_internal_reasons(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay = await _paid(client, h, admin_headers)
    ask = await client.post(
        f"/api/v1/payments/{pay['id']}/refund-requests",
        json={"amount_minor": 500, "reason": "defect", "note": "blurry"},
        headers=h,
    )
    secret = "INTERNAL fraud ring, see ticket 42"
    r = await client.post(
        f"{ADMIN}/refund-requests/{ask.json()['id']}/reject",
        json={"reason": secret, "confirmed": True},
        headers=admin_headers,
    )
    assert r.status_code == 200
    # an unrelated internal adjustment (admin override reason) must stay hidden too
    from domains.orders import service as orders_service

    await orders_service.record_adjustment(
        db, UUID(order["id"]), "admin:ops-7", {"force_fulfilled": True, "reason": "customer called"}
    )
    await orders_service.record_adjustment(
        db, UUID(order["id"]), "provider:printify", {"unmapped_status": "weird_internal_state"}
    )

    for url in (f"/api/v1/orders/{order['id']}", "/api/v1/orders"):
        body = (await client.get(url, headers=h)).text
        for leaked in (secret, "admin:", "ops-7", "customer called", "weird_internal_state"):
            assert leaked not in body, (url, leaked)

    events = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["events"]
    shown = {k for e in events for k in e["meta"]}
    assert {"refund_requested", "refund_rejected"} <= shown  # the customer still sees outcomes
    rejected = next(e for e in events if "refund_rejected" in e["meta"])
    assert rejected["actor"] == "staff" and set(rejected["meta"]) == {"refund_rejected"}
    asked = next(e for e in events if "refund_requested" in e["meta"])
    assert asked["actor"].startswith("customer:")  # their own action keeps their own id


async def test_admin_still_sees_the_full_event_ledger(client, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)  # unpaid: override is allowed
    r = await client.post(
        f"/api/v1/admin/orders/{order['id']}/override-total",
        json={"new_total_minor": 1000, "reason": "goodwill discount", "confirmed": True},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    note = next(e for e in r.json()["events"] if "override" in e["meta"])
    assert note["actor"].startswith("admin:") and note["meta"]["override"]["reason"]
    mine = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["events"]
    assert not any("override" in e["meta"] for e in mine)  # the customer's view hides it
