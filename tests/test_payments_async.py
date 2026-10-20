import pytest

"""Asynchronous payment paths on a scripted PSP: 3DS/PIN/OTP, outages, mismatches,
the reconcile sweep, and asynchronous refunds with credit notes."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select

from domains.billing.models import CreditNote, Invoice
from domains.ops.models import DeadLetter
from domains.orders.models import Order
from domains.payments import service as payments_service
from domains.payments.models import PaymentTransaction
from domains.payments.providers import ChargeResult
from domains.webhooks.models import ProviderClaim
from shared.providers import ProviderError, ProviderRequestRejected
from tests.support import make_order, pay_body, register

REDIRECT = {"type": "redirect_url", "url": "https://bank.example/3ds?t=abc"}
ACTOR = "provider:flutterwave"


async def _pay(client, headers, order_id, body=None):
    return await client.post(
        f"/api/v1/payments/orders/{order_id}/pay", json=body or pay_body(), headers=headers
    )


async def _txn(db, kind="charge", **where) -> PaymentTransaction:
    """The newest matching ledger row. created_at is the DB's now(), which on Postgres is
    constant inside the test's outer transaction, so callers disambiguate with filters
    (payment_id / status / reference) whenever a test creates several rows of one kind."""
    stmt = select(PaymentTransaction).where(PaymentTransaction.kind == kind)
    for k, v in where.items():
        stmt = stmt.where(getattr(PaymentTransaction, k) == v)
    return (await db.execute(stmt.order_by(PaymentTransaction.created_at))).scalars().all()[-1]


async def _alerts(db, kind) -> list[DeadLetter]:
    rows = await db.execute(select(DeadLetter).where(DeadLetter.task_name == f"payments.{kind}"))
    return list(rows.scalars())


async def _pending_3ds(client, db, scripted, headers, admin_headers):
    scripted.next_charge = [ChargeResult(status="requires_action", next_action=REDIRECT)]
    order = await make_order(client, headers, admin_headers)
    r = await _pay(client, headers, order["id"])
    assert r.status_code == 201 and r.json()["status"] == "requires_action", r.text
    return order, r.json(), await _txn(db, payment_id=UUID(r.json()["id"]))


# -- 3DS / PIN / OTP -------------------------------------------------------------------


async def test_3ds_requires_action_then_event_confirms_once(client, db, admin_headers, scripted):
    h = await register(client)
    order, pay, txn = await _pending_3ds(client, db, scripted, h, admin_headers)
    assert pay["next_action"] == REDIRECT and txn.status == "requires_action"
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "pending_payment"

    again = await _pay(client, h, order["id"])  # replay returns the same pending action
    assert again.json()["id"] == pay["id"] and again.json()["next_action"] == REDIRECT
    assert len(scripted.charge_calls) == 1

    scripted.settle(txn.provider_ref)
    first = await payments_service.apply_charge_event(
        db, provider_ref=txn.provider_ref, actor=ACTOR
    )
    assert first.status.value == "confirmed" and first.next_action is None
    second = await payments_service.apply_charge_event(db, reference=txn.reference, actor=ACTOR)
    assert second.status.value == "confirmed"
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 1


async def test_event_for_unknown_charge_is_ignored(db, scripted):
    assert (
        await payments_service.apply_charge_event(db, provider_ref="chg_nope", actor=ACTOR) is None
    )
    assert await payments_service.apply_charge_event(db, reference="x-1", actor=ACTOR) is None


async def test_pin_then_otp_authorization(client, db, admin_headers, scripted):
    h = await register(client)
    scripted.next_charge = [
        ChargeResult(status="requires_action", next_action={"type": "requires_pin"})
    ]
    order = await make_order(client, h, admin_headers)
    pay = (await _pay(client, h, order["id"])).json()
    url = f"/api/v1/payments/{pay['id']}/authorize"

    wrong = await client.post(url, json={"type": "otp", "otp": "123456"}, headers=h)
    assert (
        wrong.status_code == 409 and wrong.json()["error"]["code"] == "authorization_type_mismatch"
    )
    assert wrong.json()["error"]["meta"] == {"expected": "pin"}
    assert scripted.continue_calls == []

    scripted.next_continue = [
        ChargeResult(status="requires_action", next_action={"type": "requires_otp"})
    ]
    r = await client.post(url, json={"type": "pin", "pin": "1234"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "requires_action"
    assert r.json()["next_action"] == {"type": "requires_otp"}
    assert "1234" not in r.text

    scripted.next_continue = [ProviderRequestRejected("bad otp", 422, "1001422")]
    r = await client.post(url, json={"type": "otp", "otp": "000000"}, headers=h)
    assert r.status_code == 422 and r.json()["error"]["code"] == "authorization_rejected"
    assert (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "requires_action"

    scripted.next_continue = []  # default: provider accepts and charge succeeds
    r = await client.post(url, json={"type": "otp", "otp": "123456"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "confirmed"
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"
    assert [a.type for a in scripted.continue_calls] == ["pin", "otp", "otp"]


async def test_authorize_guards(client, db, admin_headers, scripted):
    h, other = await register(client), await register(client)
    scripted.next_charge = [
        ChargeResult(status="requires_action", next_action={"type": "requires_otp"})
    ]
    order = await make_order(client, h, admin_headers)
    pay = (await _pay(client, h, order["id"])).json()
    url = f"/api/v1/payments/{pay['id']}/authorize"
    body = {"type": "otp", "otp": "123456"}

    assert (await client.post(url, json=body, headers=other)).status_code == 404  # cross-owner
    assert (await client.post(url, json=body)).status_code == 401
    assert (await client.post(url, json={"type": "otp", "otp": "12"}, headers=h)).status_code == 422
    assert (
        await client.post(url, json={"type": "otp", "otp": "123456", "x": 1}, headers=h)
    ).status_code == 422

    for _ in range(6):  # the provider keeps refusing
        scripted.next_continue = [ProviderRequestRejected("bad", 422, "c")]
        assert (await client.post(url, json=body, headers=h)).status_code == 422
    r = await client.post(url, json=body, headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "too_many_attempts"

    # a confirmed payment cannot be authorized again
    order2 = await make_order(client, h, admin_headers)
    done = (await _pay(client, h, order2["id"])).json()
    r = await client.post(f"/api/v1/payments/{done['id']}/authorize", json=body, headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "payment_not_awaiting_action"


# -- mismatches and odd outcomes ----------------------------------------------------------


async def test_amount_currency_and_reference_mismatch_never_confirm(
    client, db, admin_headers, scripted
):
    h = await register(client)
    for change in ({"amount_minor": 1}, {"currency": "EUR"}, {"reference": "someone-elses-1"}):
        order, pay_row, txn = await _pending_3ds(client, db, scripted, h, admin_headers)
        scripted.settle(txn.provider_ref, **change)
        result = await payments_service.apply_charge_event(
            db, provider_ref=txn.provider_ref, actor=ACTOR
        )
        assert result.status.value == "requires_action"
        assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
            "status"
        ] == "pending_payment"
        evidence = (await _txn(db, status="mismatch", payment_id=UUID(pay_row["id"]))).raw
        assert (evidence.get("mismatch") or evidence)["reason"]
    assert len(await _alerts(db, "charge_mismatch")) == 3
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 0


async def test_confirm_read_failure_keeps_payment_open_then_sweep_confirms(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    scripted.fetch_fails = True
    r = await _pay(client, h, order["id"])
    assert r.status_code == 201 and r.json()["status"] == "pending"  # charged, not yet confirmed
    scripted.fetch_fails = False
    report = await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(minutes=16))
    assert report["charges_confirmed"] == 1 and report["errors"] == 0
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"


async def test_paid_after_order_cancelled_is_kept_and_alerted(client, db, admin_headers, scripted):
    h = await register(client)
    order, _pay_row, txn = await _pending_3ds(client, db, scripted, h, admin_headers)
    assert (await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)).status_code == 200
    scripted.settle(txn.provider_ref)
    result = await payments_service.apply_charge_event(
        db, provider_ref=txn.provider_ref, actor=ACTOR
    )
    assert result.status.value == "confirmed"  # the money is real: refundable
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "cancelled"
    assert len(await _alerts(db, "paid_order_not_payable")) == 1
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 0


async def test_invoice_failure_never_undoes_a_captured_payment_and_sweep_backfills(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    row = (await db.execute(select(Order).where(Order.id == UUID(order["id"])))).scalar_one()
    good = dict(row.price_breakdown)
    row.price_breakdown = {**good, "subtotal_minor": good["subtotal_minor"] + 7}
    await db.flush()
    r = await _pay(client, h, order["id"])
    assert r.json()["status"] == "confirmed"
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 0
    assert len(await _alerts(db, "invoice_failed")) == 1

    row.price_breakdown = good
    await db.flush()
    report = await payments_service.reconcile(db)
    assert report["invoices_backfilled"] == 1
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 1


# -- provider outages and the sweep --------------------------------------------------------


async def test_outage_leaves_durable_intent_and_blocks_double_charge(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    scripted.next_charge = [ProviderError("timeout")]
    r = await _pay(client, h, order["id"])
    assert r.status_code == 503 and r.json()["error"]["code"] == "payment_provider_unavailable"
    txn = await _txn(db)
    assert txn.status == "initiated"  # committed before the provider was called

    r = await _pay(client, h, order["id"])  # unknown outcome: do NOT charge again
    assert r.status_code == 409 and r.json()["error"]["code"] == "payment_in_progress"
    assert len(scripted.charge_calls) == 1

    soon = datetime.now(UTC) + timedelta(minutes=3)  # stale but not yet abandonable
    assert (await payments_service.reconcile(db, now=soon))["charges_waiting"] == 1
    late = datetime.now(UTC) + timedelta(minutes=11)
    assert (await payments_service.reconcile(db, now=late))["charges_failed"] == 1
    assert (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()[
        "failure_code"
    ] == "abandoned"

    again = await _pay(client, h, order["id"])  # the abandoned attempt freed the order
    assert again.json()["status"] == "confirmed" and again.json()["attempt"] == 2


async def test_lost_response_is_recovered_by_reference_lookup(client, db, admin_headers, scripted):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    scripted.next_charge = [ProviderError("timeout")]
    assert (await _pay(client, h, order["id"])).status_code == 503
    txn = await _txn(db)
    # The charge DID go through at the provider; only our response was lost.
    from domains.payments.providers import ChargeSnapshot

    scripted.charges["chg_lost"] = ChargeSnapshot(
        provider_ref="chg_lost", status="succeeded", amount_minor=order["total_minor"],
        currency="USD", reference=txn.reference, fee_minor=99,
    )  # fmt: skip
    report = await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(minutes=3))
    assert report["charges_confirmed"] == 1
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"
    assert (await _txn(db)).fee_minor == 99


async def test_sweep_expires_abandoned_3ds_and_late_success_still_confirms(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _pay_row, txn = await _pending_3ds(client, db, scripted, h, admin_headers)
    assert (await payments_service.reconcile(db))["charges_waiting"] == 0  # too fresh to touch
    report = await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(hours=25))
    assert report["charges_failed"] == 1
    p = (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()
    assert p["status"] == "failed" and p["failure_code"] == "expired"
    # the customer finishes 3DS after we gave up: the money must still land
    scripted.settle(txn.provider_ref)
    result = await payments_service.apply_charge_event(
        db, provider_ref=txn.provider_ref, actor=ACTOR
    )
    assert result.status.value == "confirmed"
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"


async def test_sweep_is_idempotent_and_survives_one_bad_row(client, db, admin_headers, scripted):
    h = await register(client)
    await _pending_3ds(client, db, scripted, h, admin_headers)
    scripted.fetch_fails = True
    later = datetime.now(UTC) + timedelta(minutes=16)
    report = await payments_service.reconcile(db, now=later)
    assert report["errors"] == 1
    assert len(await _alerts(db, "reconcile_charge")) == 1
    scripted.fetch_fails = False
    assert (await payments_service.reconcile(db, now=later))["errors"] == 0


# -- refunds ---------------------------------------------------------------------------------


async def _paid(client, db, headers, admin_headers, qty=2):
    order = await make_order(client, headers, admin_headers, qty=qty)
    pay = (await _pay(client, headers, order["id"])).json()
    assert pay["status"] == "confirmed"
    return order, pay


_ADMIN: dict = {}


def bind_admin(headers: dict) -> None:
    """The refund helpers below build their own requests as the fixture's admin."""
    _ADMIN.clear()
    _ADMIN.update(headers)


@pytest.fixture(autouse=True)
def _bind_admin(admin_headers):
    bind_admin(admin_headers)


def _admin() -> dict:
    return dict(_ADMIN)


async def _refund(client, headers, pay_id, amount, reason="preference"):
    """The full human flow: the customer asks, an admin approves. Returns the first
    failing response (so rule tests still see the 4xx), else the approval response."""
    asked = await client.post(
        f"/api/v1/payments/{pay_id}/refund-requests",
        json={"amount_minor": amount, "reason": reason},
        headers=headers,
    )
    if asked.status_code != 201:
        return asked
    return await client.post(
        f"/api/v1/payments/admin/refund-requests/{asked.json()['id']}/approve",
        json={"reason": "Approved after review", "confirmed": True},
        headers=_admin(),
    )


async def test_async_refund_reserves_cap_and_settles_on_event(client, db, admin_headers, scripted):
    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers)
    total = order["total_minor"]
    first = total * 4 // 10

    r = await _refund(client, h, pay["id"], first, "defect")
    assert (
        r.status_code == 200 and r.json()["payment_status"] == "confirmed"
    )  # pending: nothing settled yet
    t1 = await _txn(db, "refund")
    assert t1.status == "pending" and t1.provider_ref
    assert await db.scalar(select(func.count()).select_from(CreditNote)) == 0

    over = await _refund(client, h, pay["id"], total * 7 // 10)  # first is reserved
    assert over.status_code == 409 and over.json()["error"]["code"] == "over_refund"

    scripted.settle_refund(t1.provider_ref)
    done = await payments_service.apply_refund_event(db, provider_ref=t1.provider_ref, actor=ACTOR)
    assert done.status.value == "partially_refunded"
    again = await payments_service.apply_refund_event(db, provider_ref=t1.provider_ref, actor=ACTOR)
    assert again.status.value == "partially_refunded"  # idempotent
    notes = (await db.execute(select(CreditNote))).scalars().all()
    assert len(notes) == 1 and notes[0].amount_minor == first and notes[0].reason == "defect"
    assert (
        await db.scalar(select(func.count()).select_from(ProviderClaim)) == 1
    )  # defect opens a claim
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"

    rest = total - first
    r = await _refund(client, h, pay["id"], rest)
    t2 = await _txn(db, "refund", status="pending")
    scripted.settle_refund(t2.provider_ref)
    final = await payments_service.apply_refund_event(db, provider_ref=t2.provider_ref, actor=ACTOR)
    assert final.status.value == "refunded"
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "refunded"

    invoice = (await db.execute(select(Invoice))).scalar_one()
    notes = (await db.execute(select(CreditNote))).scalars().all()
    assert sum(n.amount_minor for n in notes) == invoice.total_minor
    assert sum(n.tax_minor for n in notes) == invoice.tax_minor  # remainder lands on the last note
    assert len({n.number for n in notes}) == 2 and all(n.number.startswith("CN-") for n in notes)
    assert r.status_code == 200


async def test_failed_refund_frees_cap_and_alerts(client, db, admin_headers, scripted):
    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers)
    total = order["total_minor"]
    await _refund(client, h, pay["id"], total)
    t = await _txn(db, "refund")
    assert (await _refund(client, h, pay["id"], 1)).status_code == 409  # fully reserved
    scripted.settle_refund(t.provider_ref, "failed")
    result = await payments_service.apply_refund_event(db, provider_ref=t.provider_ref, actor=ACTOR)
    assert result.status.value == "confirmed"
    assert (await _txn(db, "refund")).status == "failed"
    assert len(await _alerts(db, "refund_failed")) == 1
    assert await db.scalar(select(func.count()).select_from(CreditNote)) == 0
    assert (await _refund(client, h, pay["id"], total)).status_code == 200  # cap is free again


async def test_refund_amount_mismatch_is_not_settled(client, db, admin_headers, scripted):
    h = await register(client)
    _order, pay = await _paid(client, db, h, admin_headers)
    await _refund(client, h, pay["id"], 1000)
    t = await _txn(db, "refund")
    scripted.settle_refund(t.provider_ref, amount_minor=999)
    result = await payments_service.apply_refund_event(db, provider_ref=t.provider_ref, actor=ACTOR)
    assert result.status.value == "confirmed" and (await _txn(db, "refund")).status == "pending"
    assert len(await _alerts(db, "refund_mismatch")) == 1


async def test_refund_outage_is_replayed_with_the_same_idempotency_key(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers)
    scripted.next_refund = [ProviderError("timeout")]
    r = await _refund(client, h, pay["id"], 1000)
    assert r.status_code == 503 and r.json()["error"]["code"] == "payment_provider_unavailable"
    assert (await _txn(db, "refund")).status == "initiated"
    assert (
        await _refund(client, h, pay["id"], order["total_minor"])
    ).status_code == 409  # reserved

    report = await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(minutes=3))
    assert report["refunds_waiting"] == 1  # replayed; now pending at the provider
    t = await _txn(db, "refund")
    assert t.status == "pending"
    assert len(scripted.refund_calls) == 2
    assert scripted.refund_calls[0]["ref"] == scripted.refund_calls[1]["ref"] == str(t.id)

    scripted.settle_refund(t.provider_ref)
    report = await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(minutes=5))
    assert report["refunds_settled"] == 1
    assert (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "partially_refunded"


async def test_refund_rules_still_hold(client, db, admin_headers, scripted):
    h, other = await register(client), await register(client)
    _order, pay = await _paid(client, db, h, admin_headers)
    assert (await _refund(client, other, pay["id"], 100)).status_code == 404
    assert (await _refund(client, h, pay["id"], 10**9)).status_code == 409
    bad = await client.post(
        f"/api/v1/payments/{pay['id']}/refund-requests",
        json={"amount_minor": 1, "reason": "whim"},
        headers=h,
    )
    assert bad.status_code == 422
    unpaid = await make_order(client, h, admin_headers)
    scripted.next_charge = [ChargeResult(status="failed", failure="declined")]
    failed = (await _pay(client, h, unpaid["id"])).json()
    r = await _refund(client, h, failed["id"], 100)
    assert r.status_code == 409 and r.json()["error"]["code"] == "refund_not_allowed"


async def test_test_provider_refunds_settle_synchronously(client, db, admin_headers):
    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers)
    r = await _refund(client, h, pay["id"], 1000)
    assert r.json()["payment_status"] == "partially_refunded"
    r = await _refund(client, h, pay["id"], order["total_minor"] - 1000)
    assert r.json()["payment_status"] == "refunded"
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "refunded"
    notes = (await db.execute(select(CreditNote))).scalars().all()
    assert sum(n.amount_minor for n in notes) == order["total_minor"]


async def test_webhook_beating_the_charge_response_still_honours_save_card(
    client, db, admin_headers, scripted
):
    """The confirm can land before the originating request records its response; the
    card the customer opted to save must not be lost in that race."""
    from domains.billing.models import SavedCard

    original = scripted.charge

    async def charge_then_webhook(*, request):
        result = await original(request=request)
        # Flutterwave's webhook is processed before our response handling resumes.
        await payments_service.apply_charge_event(
            db, provider_ref=result.provider_ref, reference=request.reference, actor=ACTOR
        )
        return result

    scripted.charge = charge_then_webhook
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    r = await _pay(client, h, order["id"], pay_body(save_card=True))
    assert r.status_code == 201 and r.json()["status"] == "confirmed"
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 1
    card = (await db.execute(select(SavedCard))).scalar_one()
    assert card.last4 == "4242" and card.status.value == "active"
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"


async def test_mismatch_freezes_the_payment_and_the_sweep_does_not_pile_up_rows(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _pay_row, txn = await _pending_3ds(client, db, scripted, h, admin_headers)
    scripted.settle(txn.provider_ref, amount_minor=1)
    for _ in range(3):
        await payments_service.apply_charge_event(db, provider_ref=txn.provider_ref, actor=ACTOR)
        await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(hours=2))
    rows = await db.scalar(
        select(func.count())
        .select_from(PaymentTransaction)
        .where(PaymentTransaction.kind == "charge")
    )
    assert rows == 1  # the attempt itself was frozen as `mismatch`; nothing accumulates
    assert (await _txn(db)).status == "mismatch"
    # money may have moved: the customer cannot start another attempt
    r = await _pay(client, h, order["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "payment_under_review"
    assert len(scripted.charge_calls) == 1
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "pending_payment"


async def test_second_successful_charge_for_a_paid_order_is_flagged_as_duplicate(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    scripted.next_charge = [ChargeResult(status="failed", failure="timeout_unknown")]
    first = (await _pay(client, h, order["id"])).json()  # attempt 1 reported failed...
    assert first["status"] == "failed"
    first_txn = await _txn(db, payment_id=UUID(first["id"]))
    second = (await _pay(client, h, order["id"])).json()  # attempt 2 succeeds
    assert second["status"] == "confirmed"
    # ...but the provider later reveals attempt 1 DID capture money
    scripted.settle(first_txn.provider_ref, "succeeded")
    result = await payments_service.apply_charge_event(
        db, provider_ref=first_txn.provider_ref, actor=ACTOR
    )
    assert result.status.value == "confirmed"
    assert (await _txn(db, status="duplicate", payment_id=UUID(first["id"]))).raw["duplicate_of"]
    alerts = await _alerts(db, "duplicate_charge")
    assert len(alerts) == 1 and "refund" in alerts[0].last_error
    # replaying the same event does not alert again
    await payments_service.apply_charge_event(db, provider_ref=first_txn.provider_ref, actor=ACTOR)
    assert (await _alerts(db, "duplicate_charge"))[0].attempts == 1
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 1


async def test_leftover_attempt_on_a_paid_order_is_closed_by_the_sweep(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    scripted.next_charge = [ChargeResult(status="pending")]
    first = (await _pay(client, h, order["id"])).json()
    assert first["status"] == "pending"
    leftover = await _txn(db, payment_id=UUID(first["id"]))
    scripted.settle(leftover.provider_ref, "succeeded")  # the pending attempt really succeeded
    assert (await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(minutes=16)))[
        "charges_confirmed"
    ] == 1
    # a stray second attempt row, as an old retry would leave behind
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"
