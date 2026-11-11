"""The emails around an admin-created order: the owners hear when it is paid (by the buyer's card,
or recorded by an owner as money received outside the card processor), the buyer gets one
reminder while it stays unpaid, and an offline reference can pay only one order."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from domains.ops.models import TaskOutbox
from domains.orders import bulk_reminders
from domains.orders.models import Order, OrderStatus
from domains.payments.models import Payment, PaymentStatus
from tests.support import pay_body
from tests.test_bulk_offline_payments import _record, _unpaid
from tests.test_bulk_orders import _provider_shipping  # noqa: F401  (autouse shipping fixture)


def _later(days: float) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)


async def _mail(db, pattern: str) -> list[TaskOutbox]:
    rows = await db.execute(select(TaskOutbox).where(TaskOutbox.dedupe_key.like(pattern)))
    return list(rows.scalars().all())


# -- the owners hear about a payment -----------------------------------------------------------


async def test_the_owners_are_told_when_the_buyer_pays_by_card(client, db, admin_headers, scripted):
    headers, created, _ = await _unpaid(client, db, admin_headers)
    paid = await client.post(
        f"/api/v1/payments/orders/{created['id']}/pay", json=pay_body(), headers=headers
    )
    assert paid.status_code == 201 and paid.json()["status"] == "confirmed"
    (alert,) = await _mail(db, f"%order:{created['id']}:bulk-paid%")
    assert "by card" in alert.payload["text"] and "offline" not in alert.payload["text"]
    assert alert.payload["subject"].endswith("was paid")
    assert f"/orders/{created['id']}" in alert.payload["text"]


async def test_recording_an_offline_payment_tells_the_owners_what_was_recorded_and_by_whom(
    client, db, admin_headers, scripted
):
    _, created, _ = await _unpaid(client, db, admin_headers)
    assert (await _record(client, admin_headers, created["id"])).status_code == 200
    (alert,) = await _mail(db, f"%order:{created['id']}:bulk-paid%")
    text = alert.payload["text"]
    assert "outside the card processor" in text and "TRF-88231" in text
    assert "bank transfer" in text and "do not recognise" in text
    assert alert.payload["subject"].endswith("was marked paid offline")


async def test_a_payment_alert_is_sent_once_per_owner(client, db, admin_headers, scripted):
    _, created, _ = await _unpaid(client, db, admin_headers)
    await _record(client, admin_headers, created["id"])
    again = await _record(client, admin_headers, created["id"], reference="TRF-OTHER")
    assert again.status_code == 409
    assert len(await _mail(db, f"%order:{created['id']}:bulk-paid%")) == 1


# -- one reference pays one order --------------------------------------------------------------


async def test_a_reference_that_already_paid_another_order_is_refused(
    client, db, admin_headers, scripted
):
    _, first, _ = await _unpaid(client, db, admin_headers)
    _, second, _ = await _unpaid(client, db, admin_headers)
    assert (await _record(client, admin_headers, first["id"])).status_code == 200
    # Retyped with other case and spaces: still the same transfer.
    clash = await _record(client, admin_headers, second["id"], reference="  trf-88231 ")
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "offline_reference_reused"
    order = await db.get(Order, uuid.UUID(second["id"]))
    assert order.status == OrderStatus.PENDING_PAYMENT
    assert (
        await db.scalar(select(Payment.id).where(Payment.order_id == uuid.UUID(second["id"])))
    ) is None
    ok = await _record(client, admin_headers, second["id"], reference="TRF-99999")
    assert ok.status_code == 200 and ok.json()["provider_ref"] == "TRF-99999"


async def test_the_reference_is_stored_trimmed(client, db, admin_headers, scripted):
    _, created, _ = await _unpaid(client, db, admin_headers)
    r = await _record(client, admin_headers, created["id"], reference="  TRF-1234  ")
    assert r.status_code == 200 and r.json()["provider_ref"] == "TRF-1234"


# -- the buyer's reminder ----------------------------------------------------------------------


async def test_the_buyer_gets_one_reminder_after_the_delay(client, db, admin_headers, scripted):
    _, created, _ = await _unpaid(client, db, admin_headers)
    oid = uuid.UUID(created["id"])
    assert await bulk_reminders.run(db, _later(2)) == {"reminders": 0, "skipped": 0}
    assert await bulk_reminders.run(db, _later(3.1)) == {"reminders": 1, "skipped": 0}
    (mail,) = await _mail(db, f"order:{oid}:bulk-payment-reminder")
    text = mail.payload["text"]
    assert "still waiting for your payment" in text and f"/orders/{oid}" in text
    assert "$524.24" in text and "paid us directly" in text
    assert "printify" not in text.lower() and "print on demand" not in text.lower()
    order = await db.get(Order, oid)
    assert order.bulk_meta["payment_reminded_at"]
    # A second run, even much later, sends nothing more.
    assert await bulk_reminders.run(db, _later(30)) == {"reminders": 0, "skipped": 0}
    assert len(await _mail(db, f"order:{oid}:bulk-payment-reminder")) == 1


async def test_a_paid_order_is_never_reminded(client, db, admin_headers, scripted):
    _, created, _ = await _unpaid(client, db, admin_headers)
    await _record(client, admin_headers, created["id"])
    assert await bulk_reminders.run(db, _later(10)) == {"reminders": 0, "skipped": 0}
    assert await _mail(db, f"order:{created['id']}:bulk-payment-reminder") == []


async def test_an_order_with_a_payment_in_progress_is_left_for_later(
    client, db, admin_headers, scripted
):
    _, created, _ = await _unpaid(client, db, admin_headers)
    oid = uuid.UUID(created["id"])
    order = await db.get(Order, oid)
    db.add(
        Payment(
            order_id=oid,
            amount_minor=order.total_minor,
            currency=order.currency,
            status=PaymentStatus.PENDING,
        )
    )
    await db.flush()
    assert await bulk_reminders.run(db, _later(10)) == {"reminders": 0, "skipped": 0}
    assert "payment_reminded_at" not in (await db.get(Order, oid)).bulk_meta


async def test_an_ordinary_order_is_never_reminded(client, db, admin_headers, scripted):
    from tests.support import make_order
    from tests.test_bulk_orders import buyer

    headers, _cid = await buyer(client)
    await make_order(client, headers, admin_headers)
    assert await bulk_reminders.run(db, _later(30)) == {"reminders": 0, "skipped": 0}
