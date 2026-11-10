"""Paying an admin-created order: by card as the buyer, or offline as the owner; and returning an
offline payment by hand. An offline payment never reaches the card provider, not to charge and
not to refund."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from domains.admin.models import AdminAuditLog
from domains.billing.models import CreditNote, Invoice
from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.adapters.printify import PRINTIFY_STANDARD_SHIPPING
from domains.fulfillment.models import Fulfillment
from domains.ops.models import TaskOutbox
from domains.orders.models import Order, OrderStatus
from domains.payments import repository
from domains.payments import service as payments_service
from domains.payments.models import Payment, PaymentStatus, PaymentTransaction
from tests.support import add_admin, make_order, pay_body, register
from tests.test_bulk_orders import (  # noqa: F401  (the autouse shipping fixture comes too)
    ADMIN,
    _provider_shipping,
    body,
    buyer,
    create,
    event_product,
)

PAY = "/api/v1/payments/admin"
OFFLINE = {
    "reason": "Bank transfer arrived in the account",
    "confirmed": True,
    "method": "bank_transfer",
    "reference": "TRF-88231",
}
SENT = {
    "reason": "Sent the money back by bank transfer",
    "confirmed": True,
    "method": "bank_transfer",
    "reference": "OUT-5521",
}


async def _unpaid(client, db, admin_headers) -> tuple[dict, dict, str]:
    """(buyer headers, created order, buyer id) for a 20 unit order waiting for payment."""
    headers, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    created = (await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))).json()
    return headers, created, cid


async def _record(client, admin_headers, order_id, **over):
    return await client.post(
        f"{PAY}/orders/{order_id}/offline", json={**OFFLINE, **over}, headers=admin_headers
    )


async def _count(db, model, *where) -> int:
    return await db.scalar(select(func.count()).select_from(model).where(*where)) or 0


# -- the buyer pays by card ------------------------------------------------------------------


async def test_the_buyer_pays_by_card_and_the_order_is_sent_to_print_with_standard_shipping(
    client, db, admin_headers, scripted
):
    headers, created, _ = await _unpaid(client, db, admin_headers)
    paid = await client.post(
        f"/api/v1/payments/orders/{created['id']}/pay", json=pay_body(), headers=headers
    )
    assert paid.status_code == 201 and paid.json()["status"] == "confirmed"
    assert paid.json()["amount_minor"] == created["total_minor"] == 52424
    order = await db.get(Order, uuid.UUID(created["id"]))
    assert order.status == OrderStatus.PAID and order.fulfillment_release_at is not None

    assert await fulfillment_service.release_order(db, order.id) == "routed"
    await db.refresh(order)
    assert order.status in (OrderStatus.ROUTED, OrderStatus.FULFILLED)
    fulfillment = (
        await db.execute(select(Fulfillment).where(Fulfillment.order_id == order.id))
    ).scalar_one()
    # Printify orders are always sent with Standard shipping, the method bulk discounts need.
    assert fulfillment.raw["shipping_method"] == PRINTIFY_STANDARD_SHIPPING == 1
    assert order.bulk_meta["observed"].keys() == {
        "shipping_quoted",
        "shipping_charged",
        "shipping_discount_applied",
        "product_cost_catalog",
        "product_cost_charged",
        "product_discount_applied",
        "tax_charged",
    }


async def test_only_the_buyer_can_card_pay_an_admin_created_order(
    client, db, admin_headers, scripted
):
    _, created, _ = await _unpaid(client, db, admin_headers)
    stranger = await register(client, "stranger")
    r = await client.post(
        f"/api/v1/payments/orders/{created['id']}/pay", json=pay_body(), headers=stranger
    )
    assert r.status_code in (404, 409)
    assert scripted.charge_calls == []
    assert (
        await client.post(
            f"/api/v1/payments/orders/{created['id']}/pay", json=pay_body(), headers=admin_headers
        )
    ).status_code in (401, 403)


async def test_observed_charges_say_whether_the_provider_discounts_reached_the_order(
    client, db, admin_headers, scripted
):
    _headers, created, _ = await _unpaid(client, db, admin_headers)
    order = await db.get(Order, uuid.UUID(created["id"]))
    await db.refresh(order, attribute_names=["items"])
    fulfillment = Fulfillment(
        order_id=order.id, provider="test", provider_order_id="x", status="created", raw={}
    )
    db.add(fulfillment)
    await db.flush()
    # The provider charged less shipping than the quote, the catalog cost, and 2000 tax.
    await fulfillment_service._reconcile_shipping(
        db,
        order,
        fulfillment,
        {"total_shipping": 1800, "total_price": 38260 + 1800 + 2000, "total_tax": 2000},
    )
    seen = order.bulk_meta["observed"]
    assert seen == {
        "shipping_quoted": 2020,
        "shipping_charged": 1800,
        "shipping_discount_applied": True,
        "product_cost_catalog": 38260,
        "product_cost_charged": 38260,
        "product_discount_applied": False,
        "tax_charged": 2000,
    }
    assert fulfillment.raw["cost"] == {
        "total_price": 42060,
        "total_tax": 2000,
        "total_shipping": 1800,
    }
    # More shipping than quoted, a product discount, and nothing known about tax.
    await fulfillment_service._reconcile_shipping(
        db,
        order,
        fulfillment,
        {"total_shipping": 2500, "total_price": 30000 + 2500 + 1000, "total_tax": 1000},
    )
    seen = order.bulk_meta["observed"]
    assert seen["shipping_discount_applied"] is False
    assert seen["product_discount_applied"] is True and seen["product_cost_charged"] == 30000
    await fulfillment_service._reconcile_shipping(db, order, fulfillment, {})
    assert all(
        order.bulk_meta["observed"][k] is None
        for k in ("shipping_charged", "shipping_discount_applied", "tax_charged")
    )


# -- the owner records an offline payment --------------------------------------------------------


async def test_an_offline_payment_pays_the_order_exactly_like_a_card_payment(
    client, db, admin_headers, scripted
):
    headers, created, _ = await _unpaid(client, db, admin_headers)
    r = await _record(client, admin_headers, created["id"])
    assert r.status_code == 200, r.text[:300]
    pay = r.json()
    assert pay["provider"] == "offline" and pay["status"] == "confirmed"
    assert pay["amount_minor"] == 52424 and pay["provider_ref"] == "TRF-88231"
    assert pay["manual_refunds"] == []

    oid = uuid.UUID(created["id"])
    order = await db.get(Order, oid)
    assert order.status == OrderStatus.PAID and order.fulfillment_release_at is not None
    assert order.bulk_meta["offline_payment"]["method"] == "bank_transfer"
    assert order.bulk_meta["offline_payment"]["reference"] == "TRF-88231"
    assert order.bulk_meta["offline_payment"]["recorded_by"].startswith("admin:")
    assert await _count(db, Invoice, Invoice.order_id == oid) == 1
    (txn,) = (await db.execute(select(PaymentTransaction))).scalars().all()
    assert (txn.kind, txn.status, txn.fee_minor) == ("charge", "succeeded", 0)
    assert txn.reference.startswith("offline-")
    # Kept out of the provider's id space; the owner's own text is untouched in `raw`.
    assert txn.provider_ref == "offline:TRF-88231"
    assert txn.raw["offline"]["reference"] == "TRF-88231"
    audit = (
        (
            await db.execute(
                select(AdminAuditLog).where(AdminAuditLog.action == "order_paid_offline")
            )
        )
        .scalars()
        .all()
    )
    assert len(audit) == 1 and audit[0].target_id == created["id"]
    release = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.task_name == "fulfillment.release_order")
            )
        )
        .scalars()
        .all()
    )
    assert len(release) == 1
    assert scripted.charge_calls == []  # no card provider was involved
    assert await fulfillment_service.release_order(db, oid) == "routed"

    detail = (await client.get(f"{ADMIN}/orders/{created['id']}", headers=admin_headers)).json()
    assert detail["bulk"]["offline_payment"]["reference"] == "TRF-88231"
    assert detail["bulk"]["pay_url"] is None  # paid: no link to pay
    assert detail["payments"][0]["provider"] == "offline"
    mine = (await client.get(f"/api/v1/orders/{created['id']}", headers=headers)).json()
    assert mine["status"] in ("paid", "routed") and "offline" not in str(mine).lower()


async def test_only_an_owner_confirmed_and_with_a_reference_can_record_one(
    client, db, admin_headers, scripted
):
    headers, created, _ = await _unpaid(client, db, admin_headers)
    _, plain_admin = await add_admin(db, role="admin")
    r = await _record(client, plain_admin, created["id"])
    assert r.status_code == 403 and r.json()["error"]["code"] == "owner_required"
    assert (await _record(client, headers, created["id"])).status_code == 403  # the buyer
    unconfirmed = await _record(client, admin_headers, created["id"], confirmed=False)
    assert unconfirmed.status_code == 422 and unconfirmed.json()["error"]["code"] == "unconfirmed"
    for bad in ({"reference": "ab"}, {"reason": "short"}, {"method": "crypto"}):
        assert (await _record(client, admin_headers, created["id"], **bad)).status_code == 422
    assert (await db.get(Order, uuid.UUID(created["id"]))).status == OrderStatus.PENDING_PAYMENT
    assert await _count(db, Payment) == 0


async def test_an_offline_payment_is_recorded_once(client, db, admin_headers, scripted):
    _, created, _ = await _unpaid(client, db, admin_headers)
    assert (await _record(client, admin_headers, created["id"])).status_code == 200
    again = await _record(client, admin_headers, created["id"], reference="TRF-OTHER")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "offline_payment_not_allowed"
    assert await _count(db, Payment) == 1


async def test_an_offline_payment_needs_an_admin_created_order_still_waiting_for_payment(
    client, db, admin_headers, scripted
):
    retail_headers = await register(client, "retail")
    retail = await make_order(client, retail_headers, admin_headers)
    r = await _record(client, admin_headers, retail["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "offline_payment_not_allowed"
    missing = await _record(client, admin_headers, str(uuid.uuid4()))
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "order_not_found"

    _, created, _ = await _unpaid(client, db, admin_headers)
    order = await db.get(Order, uuid.UUID(created["id"]))
    order.status = OrderStatus.CANCELLED
    await db.flush()
    cancelled = await _record(client, admin_headers, created["id"])
    assert cancelled.status_code == 409


async def test_a_card_payment_in_progress_blocks_an_offline_one(
    client, db, admin_headers, scripted
):
    _, created, _ = await _unpaid(client, db, admin_headers)
    payment = Payment(
        order_id=uuid.UUID(created["id"]),
        amount_minor=created["total_minor"],
        currency="USD",
        status=PaymentStatus.PENDING,
        provider="test",
    )
    db.add(payment)
    await db.flush()
    r = await _record(client, admin_headers, created["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "offline_payment_not_allowed"


async def test_a_failed_card_attempt_does_not_stop_an_offline_payment(
    client, db, admin_headers, scripted
):
    _, created, _ = await _unpaid(client, db, admin_headers)
    db.add(
        Payment(
            order_id=uuid.UUID(created["id"]),
            amount_minor=created["total_minor"],
            currency="USD",
            status=PaymentStatus.FAILED,
            provider="test",
        )
    )
    await db.flush()
    r = await _record(client, admin_headers, created["id"])
    assert r.status_code == 200 and r.json()["provider"] == "offline"
    assert await _count(db, Payment) == 1  # the failed attempt's row was reused


async def test_the_buyer_cannot_card_pay_an_order_already_paid_offline(
    client, db, admin_headers, scripted
):
    headers, created, _ = await _unpaid(client, db, admin_headers)
    await _record(client, admin_headers, created["id"])
    again = await client.post(
        f"/api/v1/payments/orders/{created['id']}/pay", json=pay_body(), headers=headers
    )
    assert again.status_code in (200, 201) and again.json()["provider"] == "offline"
    assert scripted.charge_calls == []


# -- returning an offline payment by hand -----------------------------------------------------------


async def _paid_offline(client, db, admin_headers):
    headers, created, cid = await _unpaid(client, db, admin_headers)
    pay = (await _record(client, admin_headers, created["id"])).json()
    return headers, created, pay, cid


async def _manual_refund_txn(db) -> PaymentTransaction:
    return (
        await db.execute(select(PaymentTransaction).where(PaymentTransaction.kind == "refund"))
    ).scalar_one()


async def test_approving_a_refund_on_an_offline_payment_calls_no_provider_and_tells_the_owner(
    client, db, admin_headers, scripted
):
    headers, created, pay, _ = await _paid_offline(client, db, admin_headers)
    asked = await client.post(
        f"/api/v1/payments/{pay['id']}/refund-requests",
        json={"amount_minor": 52424, "reason": "preference", "note": "Event cancelled"},
        headers=headers,
    )
    assert asked.status_code == 201, asked.text[:300]
    approval = {"reason": "Event was cancelled, agreed", "confirmed": True}
    r = await client.post(
        f"{PAY}/refund-requests/{asked.json()['id']}/approve", json=approval, headers=admin_headers
    )
    assert r.status_code == 200, r.text[:300]
    assert r.json()["status"] == "approved" and r.json()["payment_status"] == "confirmed"

    assert scripted.refund_calls == []
    txn = await _manual_refund_txn(db)
    assert txn.status == "pending" and txn.raw["manual"] is True and txn.amount_minor == 52424
    order = await db.get(Order, uuid.UUID(created["id"]))
    assert order.status == OrderStatus.PAID  # unchanged until the owner confirms
    due = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.dedupe_key.like(f"%{txn.id}:manual-due%"))
            )
        )
        .scalars()
        .all()
    )
    assert len(due) == 1  # one owner, one email
    assert "send the money yourself" in due[0].payload["text"]
    assert "TRF-88231" in due[0].payload["text"]
    decision = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.dedupe_key.like("%refund-request:%:approved"))
            )
        )
        .scalars()
        .all()
    )
    assert (
        "ourselves" in decision[0].payload["text"]
        and "card issuer" not in decision[0].payload["text"]
    )

    detail = (await client.get(f"{ADMIN}/orders/{created['id']}", headers=admin_headers)).json()
    (manual,) = detail["payments"][0]["manual_refunds"]
    assert manual["id"] == str(txn.id) and manual["status"] == "pending"


async def test_the_owner_confirming_the_money_sent_settles_the_refund(
    client, db, admin_headers, scripted
):
    _headers, created, pay, _ = await _paid_offline(client, db, admin_headers)
    direct = {
        "amount_minor": 52424,
        "refund_reason": "preference",
        "reason": "Event cancelled, refund the full amount",
        "confirmed": True,
    }
    r = await client.post(f"{PAY}/{pay['id']}/refunds", json=direct, headers=admin_headers)
    assert r.status_code == 201, r.text[:300]
    assert scripted.refund_calls == []
    txn = await _manual_refund_txn(db)

    _, plain_admin = await add_admin(db, role="admin")
    url = f"{PAY}/refunds/{txn.id}/manual-sent"
    denied = await client.post(url, json=SENT, headers=plain_admin)
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "owner_required"
    assert (
        await client.post(url, json={**SENT, "confirmed": False}, headers=admin_headers)
    ).status_code == 422

    done = await client.post(url, json=SENT, headers=admin_headers)
    assert done.status_code == 200, done.text[:300]
    assert done.json()["status"] == "refunded"
    assert done.json()["manual_refunds"][0]["status"] == "succeeded"
    await db.refresh(txn)
    assert txn.status == "succeeded" and txn.provider_ref == "offline:OUT-5521"
    assert txn.raw["sent"]["reference"] == "OUT-5521"
    assert txn.raw["sent"]["method"] == "bank_transfer"
    order = await db.get(Order, uuid.UUID(created["id"]))
    await db.refresh(order)
    assert order.status == OrderStatus.REFUNDED
    assert await _count(db, CreditNote) == 1
    audit = (
        (
            await db.execute(
                select(AdminAuditLog).where(AdminAuditLog.action == "refund_sent_offline")
            )
        )
        .scalars()
        .all()
    )
    assert len(audit) == 1
    assert scripted.refund_calls == []

    again = await client.post(url, json=SENT, headers=admin_headers)
    assert again.status_code == 409 and again.json()["error"]["code"] == "manual_refund_not_pending"
    unknown = await client.post(
        f"{PAY}/refunds/{uuid.uuid4()}/manual-sent", json=SENT, headers=admin_headers
    )
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "refund_not_found"


async def test_a_partial_manual_refund_leaves_the_payment_partly_refunded(
    client, db, admin_headers, scripted
):
    _, _created, pay, _ = await _paid_offline(client, db, admin_headers)
    direct = {
        "amount_minor": 10000,
        "refund_reason": "preference",
        "reason": "Part of the order was cancelled",
        "confirmed": True,
    }
    assert (
        await client.post(f"{PAY}/{pay['id']}/refunds", json=direct, headers=admin_headers)
    ).status_code == 201
    txn = await _manual_refund_txn(db)
    done = await client.post(
        f"{PAY}/refunds/{txn.id}/manual-sent", json=SENT, headers=admin_headers
    )
    assert done.json()["status"] == "partially_refunded"
    # The pending amount is held against the cap until it is sent: no refunding it twice.
    too_much = {**direct, "amount_minor": 52424 - 10000 + 1}
    over = await client.post(f"{PAY}/{pay['id']}/refunds", json=too_much, headers=admin_headers)
    assert over.status_code == 409 and over.json()["error"]["code"] == "over_refund"


async def test_the_owner_cannot_confirm_a_card_refund_as_a_manual_one(
    client, db, admin_headers, scripted
):
    headers = await register(client, "cardpayer")
    order = await make_order(client, headers, admin_headers, qty=2)
    pay = (
        await client.post(
            f"/api/v1/payments/orders/{order['id']}/pay", json=pay_body(), headers=headers
        )
    ).json()
    direct = {
        "amount_minor": 500,
        "refund_reason": "preference",
        "reason": "A goodwill refund to the card",
        "confirmed": True,
    }
    assert (
        await client.post(f"{PAY}/{pay['id']}/refunds", json=direct, headers=admin_headers)
    ).status_code == 201
    assert len(scripted.refund_calls) == 1  # a card refund does reach the provider
    txn = await _manual_refund_txn(db)
    r = await client.post(f"{PAY}/refunds/{txn.id}/manual-sent", json=SENT, headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "manual_refund_not_pending"


async def test_cancelling_an_offline_paid_order_in_the_hold_returns_the_money_by_hand(
    client, db, admin_headers, scripted
):
    headers, created, _, _ = await _paid_offline(client, db, admin_headers)
    r = await client.post(f"/api/v1/orders/{created['id']}/cancel", headers=headers)
    assert r.status_code == 200, r.text[:300]
    assert scripted.refund_calls == []
    txn = await _manual_refund_txn(db)
    assert txn.status == "pending" and txn.raw["manual"] is True
    order = await db.get(Order, uuid.UUID(created["id"]))
    assert order.status == OrderStatus.CANCELLED
    sent = await client.post(
        f"{PAY}/refunds/{txn.id}/manual-sent", json=SENT, headers=admin_headers
    )
    assert sent.status_code == 200 and sent.json()["status"] == "refunded"


async def test_the_reconcile_sweep_never_asks_the_provider_about_a_manual_refund(
    client, db, admin_headers, scripted
):
    _, _created, pay, _ = await _paid_offline(client, db, admin_headers)
    direct = {
        "amount_minor": 52424,
        "refund_reason": "preference",
        "reason": "Event cancelled, refund the full amount",
        "confirmed": True,
    }
    await client.post(f"{PAY}/{pay['id']}/refunds", json=direct, headers=admin_headers)
    txn = await _manual_refund_txn(db)
    later = datetime.now(UTC) + timedelta(days=2)
    stats = await payments_service.reconcile(db, now=later)
    assert stats["errors"] == 0 and stats["refunds_waiting"] == 0 and stats["refunds_settled"] == 0
    await db.refresh(txn)
    assert txn.status == "pending"
    assert scripted.refund_calls == []


async def test_the_sweep_still_polls_a_card_refund_on_a_payment_recorded_as_offline(
    client, db, admin_headers, scripted
):
    """A late duplicate card charge is refunded through the provider even though the order's own
    payment is offline: only the manual refund is left to the owner."""
    _, _created, pay, _ = await _paid_offline(client, db, admin_headers)
    direct = {
        "amount_minor": 1000,
        "refund_reason": "preference",
        "reason": "Part of the order goes back by hand",
        "confirmed": True,
    }
    await client.post(f"{PAY}/{pay['id']}/refunds", json=direct, headers=admin_headers)
    manual = await _manual_refund_txn(db)
    card = PaymentTransaction(
        payment_id=manual.payment_id,
        kind="refund",
        amount_minor=500,
        status="pending",
        provider_ref="rf_card_duplicate",
        raw={"payment_review": str(uuid.uuid4())},
    )
    db.add(card)
    await db.flush()
    later = datetime.now(UTC) + timedelta(days=2)
    assert await repository.open_refund_ids(db, later, 10) == [card.id]


async def test_a_manual_refund_does_not_leak_to_the_buyer(client, db, admin_headers, scripted):
    headers, created, pay, _ = await _paid_offline(client, db, admin_headers)
    direct = {
        "amount_minor": 1000,
        "refund_reason": "preference",
        "reason": "A goodwill amount back",
        "confirmed": True,
    }
    await client.post(f"{PAY}/{pay['id']}/refunds", json=direct, headers=admin_headers)
    mine = (await client.get(f"/api/v1/orders/{created['id']}", headers=headers)).json()
    for secret in ("manual", "offline", "bulk_meta", "TRF-88231"):
        assert secret not in str(mine)
    payments = (
        await client.get(f"/api/v1/payments/orders/{created['id']}", headers=headers)
    ).json()
    assert "TRF-88231" not in str(payments)
