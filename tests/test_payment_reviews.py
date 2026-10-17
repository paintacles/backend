"""The payment review desk: charges that must not count as an order's payment (a provider
mismatch, a duplicate charge) wait for an admin who refunds them or attests they were handled.

Guards under test: admin-only, reason + explicit confirmation, one decision at a time, a look at
the provider before any refund, refunds kept out of the order's own cap, the frozen customer
released only when the money is dealt with, customer-safe emails and timeline, and a sweep that
finishes what a dead request left."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select

from domains.billing.models import CreditNote, Invoice
from domains.ops.models import TaskOutbox
from domains.orders.models import OrderEvent
from domains.payments import service as payments_service
from domains.payments.models import Payment, PaymentReview, PaymentTransaction
from domains.payments.providers import ChargeResult, RefundResult
from shared.providers import ProviderError
from tests.support import ADMIN_ACTOR, ADMIN_ID, make_order, register
from tests.test_payments_async import _alerts, _paid, _pay, _pending_3ds, _txn

ACTOR = "provider:flutterwave"
ADMIN = "/api/v1/payments/admin"
WHY = "Checked the charge in the provider dashboard"
SECRET = "INTERNAL: ring of stolen cards, ticket 9911"
DECISION = {"reason": WHY, "confirmed": True}


async def _review_for(db, charge_txn_id) -> PaymentReview:
    return (
        await db.scalars(select(PaymentReview).where(PaymentReview.charge_txn_id == charge_txn_id))
    ).one()


async def _flag_mismatch(client, db, scripted, h, admin_headers, **change):
    """A 3DS charge whose provider read disagrees with the order: frozen, review opened."""
    order, pay, txn = await _pending_3ds(client, db, scripted, h, admin_headers)
    scripted.settle(txn.provider_ref, **change)
    await payments_service.apply_charge_event(db, provider_ref=txn.provider_ref, actor=ACTOR)
    return order, pay, txn, await _review_for(db, txn.id)


async def _flag_duplicate(client, db, scripted, h, admin_headers):
    """Attempt 1 is reported failed, attempt 2 pays, then attempt 1 turns out to have captured."""
    order = await make_order(client, h, admin_headers)
    scripted.next_charge = [ChargeResult(status="failed", failure="timeout_unknown")]
    first = (await _pay(client, h, order["id"])).json()
    first_txn = await _txn(db, reference=f"{first['id']}-1")
    second = (await _pay(client, h, order["id"])).json()
    assert second["status"] == "confirmed"
    scripted.settle(first_txn.provider_ref, "succeeded")
    await payments_service.apply_charge_event(db, provider_ref=first_txn.provider_ref, actor=ACTOR)
    assert first_txn.status == "duplicate"
    return order, second, first_txn, await _review_for(db, first_txn.id)


async def _decide(client, admin_headers, review_id, verb="refund", body=None):
    return await client.post(
        f"{ADMIN}/reviews/{review_id}/{verb}", json=body or DECISION, headers=admin_headers
    )


async def _emails(db) -> list[TaskOutbox]:
    rows = await db.execute(
        select(TaskOutbox).where(TaskOutbox.dedupe_key.like("payment-review:%"))
    )
    return list(rows.scalars())


async def _paid_charge_ref(db, payment_id) -> str:
    """The provider charge that paid the order. The customer API does not expose it."""
    payment = await db.get(Payment, UUID(str(payment_id)))
    return payment.provider_ref


async def _refund_txns(db, payment_id) -> list[PaymentTransaction]:
    rows = await db.execute(
        select(PaymentTransaction).where(
            PaymentTransaction.payment_id == UUID(str(payment_id)),
            PaymentTransaction.kind == "refund",
        )
    )
    return list(rows.scalars())


async def _ledger(db, order_id, key) -> list[OrderEvent]:
    rows = await db.scalars(select(OrderEvent).where(OrderEvent.order_id == UUID(order_id)))
    return [e for e in rows if key in (e.meta or {})]


# -- opening ---------------------------------------------------------------------------------


async def test_a_mismatch_opens_one_review_with_the_evidence(client, db, admin_headers, scripted):
    h = await register(client)
    order, pay, txn, review = await _flag_mismatch(
        client, db, scripted, h, admin_headers, amount_minor=1
    )
    assert review.kind.value == "mismatch" and review.status.value == "open"
    assert review.charged_minor == 1 and review.charged_currency == "USD"
    assert "amount" in review.why and review.payment_id == UUID(pay["id"])
    assert review.decided_by is None and review.refund_txn_id is None

    for _ in range(3):  # redeliveries and sweeps add nothing and do not re-alert
        await payments_service.apply_charge_event(db, provider_ref=txn.provider_ref, actor=ACTOR)
        await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(hours=2))
    assert await db.scalar(select(func.count()).select_from(PaymentReview)) == 1
    (alert,) = await _alerts(db, "charge_mismatch")
    assert alert.attempts == 1
    (opened,) = await _ledger(db, order["id"], "payment_review_opened")
    assert opened.actor == ACTOR and opened.meta["kind"] == "mismatch"
    # internal: the customer's timeline never shows it
    seen = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).text
    assert "payment_review" not in seen


async def test_a_duplicate_opens_one_review_and_leaves_the_paid_order_alone(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay, dup, review = await _flag_duplicate(client, db, scripted, h, admin_headers)
    assert review.kind.value == "duplicate" and review.status.value == "open"
    assert review.charged_minor == pay["amount_minor"]
    await payments_service.apply_charge_event(db, provider_ref=dup.provider_ref, actor=ACTOR)
    assert await db.scalar(select(func.count()).select_from(PaymentReview)) == 1
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"


# -- who may decide, and how -------------------------------------------------------------------


async def test_review_routes_are_admin_only_and_denied_calls_change_nothing(
    client, db, admin_headers, scripted
):
    h = await register(client)
    _order, _pay_row, _txn_row, review = await _flag_mismatch(
        client, db, scripted, h, admin_headers, amount_minor=1
    )
    routes = [
        ("GET", f"{ADMIN}/reviews", None),
        ("GET", f"{ADMIN}/reviews/{review.id}", None),
        ("POST", f"{ADMIN}/reviews/{review.id}/refund", DECISION),
        ("POST", f"{ADMIN}/reviews/{review.id}/close-external", DECISION),
    ]
    for method, url, body in routes:
        anon = await client.request(method, url, json=body)
        assert anon.status_code == 401, url
        cust = await client.request(method, url, json=body, headers=h)
        assert cust.status_code == 403 and cust.json()["error"]["code"] == "forbidden_role", url
    assert scripted.refund_calls == []
    await db.refresh(review)
    assert review.status.value == "open" and review.decided_by is None


async def test_a_decision_needs_a_written_reason_and_explicit_confirmation(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay, _t, review = await _flag_mismatch(
        client, db, scripted, h, admin_headers, amount_minor=1
    )
    for verb in ("refund", "close-external"):
        r = await _decide(
            client, admin_headers, review.id, verb, {"reason": WHY, "confirmed": False}
        )
        assert r.status_code == 422 and r.json()["error"]["code"] == "unconfirmed"
        r = await _decide(client, admin_headers, review.id, verb, {"reason": WHY})
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"
        r = await _decide(
            client, admin_headers, review.id, verb, {"reason": "short", "confirmed": True}
        )
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"
        # the amount is never the caller's to choose
        r = await _decide(client, admin_headers, review.id, verb, {**DECISION, "amount_minor": 1})
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"
    assert (await client.get(f"{ADMIN}/reviews/{review.id}", headers=admin_headers)).json()[
        "status"
    ] == "open"
    assert scripted.refund_calls == [] and await _refund_txns(db, pay["id"]) == []
    assert await _ledger(db, order["id"], "payment_review_refund") == []
    bad = await client.post(
        f"{ADMIN}/reviews/not-a-uuid/refund", json=DECISION, headers=admin_headers
    )
    assert bad.status_code == 422
    missing = await _decide(client, admin_headers, "00000000-0000-4000-8000-000000000000")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "review_not_found"


# -- refunding a duplicate -----------------------------------------------------------------------


async def test_refunding_a_duplicate_returns_that_charge_and_leaves_the_order_payment_alone(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay, dup, review = await _flag_duplicate(client, db, scripted, h, admin_headers)
    r = await _decide(client, admin_headers, review.id, body={"reason": SECRET, "confirmed": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "refunding" and out["refund_status"] == "pending"
    assert out["decided_by"] == ADMIN_ACTOR and out["decision_reason"] == SECRET
    assert (
        out["charged_minor"] == pay["amount_minor"]
        and out["provider_charge_ref"] == dup.provider_ref
    )

    (call,) = scripted.refund_calls  # exactly one provider refund, aimed at the DUPLICATE
    assert call["charge_id"] == dup.provider_ref != await _paid_charge_ref(db, pay["id"])
    assert call["amount_minor"] == pay["amount_minor"]
    (refund,) = await _refund_txns(db, pay["id"])
    assert refund.refund_of_id == dup.id and refund.reason == "duplicate_charge"
    assert refund.status == "pending" and str(refund.id) == out["refund_transaction_id"]
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"
    assert (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "confirmed"

    # the provider finishes it (webhook or sweep): only the review resolves
    scripted.settle_refund(refund.provider_ref)
    await payments_service.apply_refund_event(db, provider_ref=refund.provider_ref, actor=ACTOR)
    done = (await client.get(f"{ADMIN}/reviews/{review.id}", headers=admin_headers)).json()
    assert (
        done["status"] == "refunded"
        and done["resolved_at"]
        and done["refund_status"] == "succeeded"
    )
    assert (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "confirmed"  # still wholly paid
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"
    assert (
        await db.scalar(select(func.count()).select_from(CreditNote)) == 0
    )  # not an invoice credit
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 1
    assert await _alerts(db, "refund_mismatch") == []  # checked against the duplicate's charge
    (settled,) = await _ledger(db, order["id"], "payment_review_refunded")
    assert settled.meta["amount_minor"] == pay["amount_minor"]

    # the duplicate's refund never counted against the order's own refund cap
    full = await client.post(
        f"{ADMIN}/{pay['id']}/refunds",
        json={"amount_minor": pay["amount_minor"], "refund_reason": "lost", **DECISION},
        headers=admin_headers,
    )
    assert full.status_code == 201, full.text


async def test_the_customer_is_told_once_and_never_sees_the_operator_reason(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay, _dup, review = await _flag_duplicate(client, db, scripted, h, admin_headers)
    assert await _emails(db) == []  # flagging alone sends nothing
    await _decide(client, admin_headers, review.id, body={"reason": SECRET, "confirmed": True})
    (mail,) = await _emails(db)
    refund = (await _refund_txns(db, pay["id"]))[0]
    assert mail.dedupe_key == f"payment-review:{review.id}:{refund.id}"
    p = mail.payload
    assert order["order_number"] in p["subject"] and "$" in p["subject"]
    assert "charged twice" in p["html"] and "3 to 15 days" in p["html"]
    for leaked in (SECRET, "9911", str(ADMIN_ID), _dup.provider_ref):
        assert leaked not in p["html"] and leaked not in p["text"] and leaked not in p["subject"]
    # the customer's timeline hides every review event and the admin's identity
    body = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).text
    assert "payment_review" not in body and SECRET not in body and str(ADMIN_ID) not in body
    # the customer's ledger shows their money coming back
    ledger = (await client.get(f"/api/v1/payments/{pay['id']}/transactions", headers=h)).json()
    assert any(t["kind"] == "refund" and t["reason"] == "duplicate_charge" for t in ledger["items"])


# -- refunding a mismatch, then paying again ------------------------------------------------------------


async def test_refunding_a_mismatch_unfreezes_the_customer_only_when_the_money_is_back(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    scripted.next_charge = [
        ChargeResult(status="requires_action", next_action={"type": "requires_pin"})
    ]
    pay = (await _pay(client, h, order["id"])).json()
    txn = await _txn(db, payment_id=UUID(pay["id"]))
    over = pay["amount_minor"] + 700  # the bank captured more than the order total
    scripted.settle(txn.provider_ref, amount_minor=over)
    await payments_service.apply_charge_event(db, provider_ref=txn.provider_ref, actor=ACTOR)
    review = await _review_for(db, txn.id)
    assert (await _pay(client, h, order["id"])).json()["error"]["code"] == "payment_under_review"

    r = await _decide(client, admin_headers, review.id)
    assert r.status_code == 200 and r.json()["status"] == "refunding"
    assert (
        scripted.refund_calls[0]["amount_minor"] == over
    )  # what was captured, not the order total
    # the refund is still pending: retries stay blocked
    assert (await _pay(client, h, order["id"])).json()["error"]["code"] == "payment_under_review"

    refund = (await _refund_txns(db, pay["id"]))[0]
    scripted.settle_refund(refund.provider_ref)
    await payments_service.apply_refund_event(db, provider_ref=refund.provider_ref, actor=ACTOR)
    released = (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()
    assert released["status"] == "failed" and released["failure_code"] == "review_resolved"
    assert released["next_action"] is None
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "pending_payment"

    again = await _pay(client, h, order["id"])  # a fresh attempt, server-owned amount
    assert again.status_code == 201 and again.json()["status"] == "confirmed"
    assert again.json()["attempt"] == 2 and again.json()["amount_minor"] == pay["amount_minor"]
    assert scripted.charge_calls[-1].amount_minor == pay["amount_minor"]
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 1
    assert txn.status == "mismatch"  # the evidence row is never rewritten


async def test_a_synchronous_provider_refund_resolves_the_review_immediately(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _pay_row, _t, review = await _flag_mismatch(
        client, db, scripted, h, admin_headers, amount_minor=1
    )
    scripted.next_refund = [RefundResult(status="succeeded")]
    r = await _decide(client, admin_headers, review.id)
    assert r.status_code == 200 and r.json()["status"] == "refunded"
    assert r.json()["refund_status"] == "succeeded"
    assert (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "failed"


async def test_a_failed_refund_reopens_the_review_and_it_can_be_decided_again(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay, _dup, review = await _flag_duplicate(client, db, scripted, h, admin_headers)
    scripted.next_refund = [RefundResult(status="failed", failure="declined_by_bank")]
    r = await _decide(client, admin_headers, review.id)
    assert r.status_code == 200 and r.json()["status"] == "open"  # the money is still out
    assert r.json()["refund_status"] == "failed"
    (alert,) = await _alerts(db, "refund_failed")
    assert "refund of" in alert.last_error
    assert len(await _ledger(db, order["id"], "payment_review_refund_failed")) == 1

    r = await _decide(client, admin_headers, review.id)  # decide again: a NEW refund
    assert r.status_code == 200 and r.json()["status"] == "refunding"
    rows = await _refund_txns(db, pay["id"])
    assert sorted(t.status for t in rows) == ["failed", "pending"]
    assert len(scripted.refund_calls) == 2
    assert scripted.refund_calls[0]["ref"] != scripted.refund_calls[1]["ref"]
    assert len(await _emails(db)) == 2  # one per decision, each with its own key


async def test_a_refund_rejected_for_good_reopens_it_without_a_retry_loop(
    client, db, admin_headers, scripted
):
    from shared.providers import ProviderRequestRejected

    h = await register(client)
    _order, _pay_row, _dup, review = await _flag_duplicate(client, db, scripted, h, admin_headers)
    scripted.next_refund = [ProviderRequestRejected("refused", 422, "9999")]
    r = await _decide(client, admin_headers, review.id)
    assert r.status_code == 200 and r.json()["status"] == "open"
    for hours in (1, 2):
        report = await payments_service.reconcile(
            db, now=datetime.now(UTC) + timedelta(hours=hours)
        )
        assert report["errors"] == 0
    assert len(scripted.refund_calls) == 1


# -- look before refunding ---------------------------------------------------------------------------------


async def test_the_provider_is_asked_first_and_a_changed_charge_is_never_refunded(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay, dup, review = await _flag_duplicate(client, db, scripted, h, admin_headers)
    ref = dup.provider_ref
    original = scripted.charges[ref]

    def untouched():
        assert scripted.refund_calls == []

    for change, expected in (
        ({"status": "failed"}, "failed"),  # nothing was captured any more
        ({"status": "voided"}, "voided"),
        ({"amount_minor": original.amount_minor - 100}, "succeeded"),  # partly returned already
        ({"currency": "EUR"}, "succeeded"),
    ):
        scripted.charges[ref] = original.model_copy(update=change)
        r = await _decide(client, admin_headers, review.id)
        assert r.status_code == 409 and r.json()["error"]["code"] == "charge_not_refundable", change
        assert r.json()["error"]["meta"] == {"provider_status": expected}
        untouched()
        await db.refresh(review)
        assert review.status.value == "open" and review.refund_txn_id is None
        assert await _refund_txns(db, pay["id"]) == []

    del scripted.charges[ref]  # the provider has never heard of it
    r = await _decide(client, admin_headers, review.id)
    assert r.status_code == 409 and r.json()["error"]["meta"] == {"provider_status": "not_found"}

    scripted.charges[ref] = original
    scripted.fetch_fails = True  # an outage before anything is recorded: a clean, free retry
    r = await _decide(client, admin_headers, review.id)
    assert r.status_code == 503 and "Nothing was changed" in r.json()["error"]["message"]
    untouched()
    await db.refresh(review)
    assert review.status.value == "open" and await _refund_txns(db, pay["id"]) == []
    assert await _emails(db) == [] and await _ledger(db, order["id"], "payment_review_refund") == []
    scripted.fetch_fails = False
    assert (await _decide(client, admin_headers, review.id)).status_code == 200
    assert len(scripted.refund_calls) == 1


async def test_a_charge_paintacles_cannot_refund_itself_is_closed_externally(
    client, db, admin_headers, scripted
):
    h = await register(client)
    _o, _p, _t, wrong_currency = await _flag_mismatch(
        client, db, scripted, h, admin_headers, currency="EUR"
    )
    _o, _p, _t, zero = await _flag_mismatch(client, db, scripted, h, admin_headers, amount_minor=0)
    for review in (wrong_currency, zero):
        r = await _decide(client, admin_headers, review.id)
        assert r.status_code == 409 and r.json()["error"]["code"] == "refund_not_supported"
        assert "dashboard" in r.json()["error"]["message"]
    assert scripted.refund_calls == []
    r = await _decide(client, admin_headers, wrong_currency.id, "close-external")
    assert r.status_code == 200 and r.json()["status"] == "closed_external"


# -- closing externally ----------------------------------------------------------------------------------------


async def test_closing_externally_records_the_attestation_and_frees_the_customer(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay, _t, review = await _flag_mismatch(
        client, db, scripted, h, admin_headers, amount_minor=1
    )
    reason = "Refunded in the Flutterwave dashboard, refund id rfd_manual_1"
    r = await _decide(
        client, admin_headers, review.id, "close-external", {"reason": reason, "confirmed": True}
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "closed_external" and out["decision_reason"] == reason
    assert out["decided_by"] == ADMIN_ACTOR and out["resolved_at"]
    assert scripted.refund_calls == [] and await _refund_txns(db, pay["id"]) == []  # no money moved
    (event,) = await _ledger(db, order["id"], "payment_review_closed_external")
    assert event.actor == ADMIN_ACTOR and event.meta["decision_reason"] == reason
    assert (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()[
        "failure_code"
    ] == "review_resolved"
    assert (await _pay(client, h, order["id"])).json()["status"] == "confirmed"  # may pay again
    assert await _emails(db) == []  # we do not know what the customer was told, so we say nothing


async def test_a_review_is_decided_once_at_a_time(client, db, admin_headers, scripted):
    h = await register(client)
    _o, _p, _t, review = await _flag_duplicate(client, db, scripted, h, admin_headers)
    assert (await _decide(client, admin_headers, review.id)).status_code == 200
    for verb in ("refund", "close-external"):  # a refund is in flight
        r = await _decide(client, admin_headers, review.id, verb)
        assert r.status_code == 409 and r.json()["error"]["code"] == "review_not_open"
        assert r.json()["error"]["meta"] == {"status": "refunding"}
    assert len(scripted.refund_calls) == 1  # one provider refund, never two

    _o, _p, _t, other = await _flag_mismatch(client, db, scripted, h, admin_headers, amount_minor=1)
    assert (await _decide(client, admin_headers, other.id, "close-external")).status_code == 200
    for verb in ("refund", "close-external"):
        r = await _decide(client, admin_headers, other.id, verb)
        assert r.status_code == 409 and r.json()["error"]["meta"] == {"status": "closed_external"}
    assert len(scripted.refund_calls) == 1


# -- a request that died mid-decision ----------------------------------------------------------------------------


async def test_the_sweep_finishes_a_review_refund_the_request_could_not_send(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay, dup, review = await _flag_duplicate(client, db, scripted, h, admin_headers)
    scripted.next_refund = [ProviderError("timeout")]
    r = await _decide(client, admin_headers, review.id)
    assert r.status_code == 503 and "recorded" in r.json()["error"]["message"]
    got = (await client.get(f"{ADMIN}/reviews/{review.id}", headers=admin_headers)).json()
    assert (
        got["status"] == "refunding" and got["refund_status"] == "initiated"
    )  # decision is durable
    assert len(await _emails(db)) == 1

    report = await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(minutes=5))
    assert report["errors"] == 0 and report["refunds_waiting"] == 1
    assert scripted.refund_calls[-1]["charge_id"] == dup.provider_ref  # replayed at the duplicate
    assert (
        scripted.refund_calls[0]["ref"] == scripted.refund_calls[1]["ref"]
    )  # same idempotency key
    refund = (await _refund_txns(db, pay["id"]))[0]
    scripted.settle_refund(refund.provider_ref)
    report = await payments_service.reconcile(db, now=datetime.now(UTC) + timedelta(minutes=10))
    assert report["refunds_settled"] == 1
    assert (await client.get(f"{ADMIN}/reviews/{review.id}", headers=admin_headers)).json()[
        "status"
    ] == "refunded"
    assert await _alerts(db, "refund_mismatch") == []
    assert (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["status"] == "paid"


# -- reading the queue ---------------------------------------------------------------------------------------------


async def test_the_desk_lists_filters_and_feeds_the_admin_review_queue(
    client, db, admin_headers, scripted
):
    h = await register(client)
    mo, _p, _t, mismatch = await _flag_mismatch(
        client, db, scripted, h, admin_headers, amount_minor=1
    )
    do, _p2, _t2, duplicate = await _flag_duplicate(client, db, scripted, h, admin_headers)

    listed = (await client.get(f"{ADMIN}/reviews", headers=admin_headers)).json()
    assert listed["total"] == 2 and {i["id"] for i in listed["items"]} == {
        str(mismatch.id),
        str(duplicate.id),
    }
    row = next(i for i in listed["items"] if i["id"] == str(mismatch.id))
    assert row["order_id"] == mo["id"] and row["kind"] == "mismatch" and row["status"] == "open"
    assert (
        row["expected_minor"] > row["charged_minor"] == 1
        and row["payment_status"] == "requires_action"
    )
    assert row["provider_charge_ref"] and row["refund_status"] is None and row["decided_by"] is None

    only = (await client.get(f"{ADMIN}/reviews?kind=duplicate", headers=admin_headers)).json()
    assert [i["id"] for i in only["items"]] == [str(duplicate.id)]
    page = (await client.get(f"{ADMIN}/reviews?page=2&page_size=1", headers=admin_headers)).json()
    assert page["total"] == 2 and page["pages"] == 2 and len(page["items"]) == 1
    assert (await client.get(f"{ADMIN}/reviews?page=0", headers=admin_headers)).status_code == 422
    assert (
        await client.get(f"{ADMIN}/reviews?status=bogus", headers=admin_headers)
    ).status_code == 422
    one = (await client.get(f"{ADMIN}/reviews/{duplicate.id}", headers=admin_headers)).json()
    assert one["order_id"] == do["id"] and one["why"]

    queue = (await client.get("/api/v1/admin/review-queue", headers=admin_headers)).json()["items"]
    kinds = {
        i["kind"]: i for i in queue if i["kind"] in ("payment_under_review", "duplicate_charge")
    }
    assert kinds["payment_under_review"]["order_id"] == mo["id"]
    assert kinds["duplicate_charge"]["order_id"] == do["id"]
    assert "captured" in kinds["duplicate_charge"]["detail"]

    await _decide(client, admin_headers, mismatch.id, "close-external")
    done = (
        await client.get(f"{ADMIN}/reviews?status=closed_external", headers=admin_headers)
    ).json()
    assert [i["id"] for i in done["items"]] == [str(mismatch.id)]
    still = (await client.get(f"{ADMIN}/reviews", headers=admin_headers)).json()
    assert [i["id"] for i in still["items"]] == [str(duplicate.id)]
    queue = (await client.get("/api/v1/admin/review-queue", headers=admin_headers)).json()["items"]
    assert [i["kind"] for i in queue if i["order_id"] == mo["id"]] == []  # resolved: off the queue


# -- the money paths that surround it ---------------------------------------------------------------------------------


async def test_an_ordinary_refund_is_untouched_by_the_review_changes(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers)
    r = await client.post(
        f"{ADMIN}/{pay['id']}/refunds",
        json={"amount_minor": 1000, "refund_reason": "lost", **DECISION},
        headers=admin_headers,
    )
    assert r.status_code == 201
    (refund,) = await _refund_txns(db, pay["id"])
    assert refund.refund_of_id is None
    assert scripted.refund_calls[0]["charge_id"] == await _paid_charge_ref(db, pay["id"])
    scripted.settle_refund(refund.provider_ref)
    await payments_service.apply_refund_event(db, provider_ref=refund.provider_ref, actor=ACTOR)
    assert (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()[
        "status"
    ] == "partially_refunded"
    assert await db.scalar(select(func.count()).select_from(CreditNote)) == 1
    assert await db.scalar(select(func.count()).select_from(PaymentReview)) == 0
