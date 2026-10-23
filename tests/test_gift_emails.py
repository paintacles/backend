"""The gift emails: the owner hears at once when a gift is paid, and a gift's recipient gets one
warm "have you received it?" note after delivery, with nothing of the order in it, and their
address is gone as soon as it is sent."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select

from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.models import Fulfillment
from domains.notify.models import EmailSuppression, SuppressionReason
from domains.ops.models import TaskOutbox
from domains.orders.models import Order
from shared.notify import NotifyError
from tests.support import add_admin, make_order, map_variant, register
from tests.test_gift_hold import _outbox, _past_hold
from tests.test_payments_async import _pay

F = "/api/v1/fulfillment"
GIFT = {
    "is_gift": True,
    "message": "Happy birthday, Tolu! Love, Ada",
    "recipient_name": "Tolu",
    "recipient_email": "tolu@example.com",
}


@pytest.fixture(autouse=True)
def _config(monkeypatch):
    monkeypatch.setenv("ORDER_HOLD_MINUTES", "60")
    monkeypatch.setenv("GIFT_RECIPIENT_DELAY_HOURS", "24")
    monkeypatch.setenv("GIFT_EMAIL_KEEP_DAYS", "90")


class Port:
    def __init__(self, fail: Exception | None = None) -> None:
        self.sent: list = []
        self.closed = 0
        self.fail = fail

    async def send_email(self, message) -> str:
        if self.fail:
            raise self.fail
        self.sent.append(message)
        return "ref-1"

    async def aclose(self) -> None:
        self.closed += 1


def _use(monkeypatch, port) -> None:
    monkeypatch.setattr("shared.notify.notifier_from_env", lambda: port)


async def _gift_order(client, db, admin, **gift):
    h = await register(client)
    order = await make_order(client, h, admin, gift={**GIFT, **gift})
    for item in order["items"]:
        await map_variant(client, admin, item["variant_id"], provider="printify")
    from tests.test_order_hold import _stocked

    await _stocked(db, order)
    row = await _row(db, order["id"])
    row.price_breakdown = {**row.price_breakdown, "provider_rationale": "only printify has it"}
    await db.flush()
    assert (await _pay(client, h, order["id"])).json()["status"] == "confirmed"
    return h, order


def _aware(moment):
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def _row(db, order_id) -> Order:
    return (await db.execute(select(Order).where(Order.id == UUID(order_id)))).scalar_one()


async def _deliver(client, db, admin, order):
    await _past_hold(db, order["id"])
    assert (await client.post(f"{F}/orders/{order['id']}/route", headers=admin)).status_code == 201
    shipment = (await db.execute(select(Fulfillment))).scalar_one()
    for status in ("shipped", "delivered"):
        await fulfillment_service.apply_update(
            db,
            shipment.provider,
            shipment.provider_order_id,
            status,
            tracking_number="TRK1" if status == "shipped" else None,
            actor="provider:test",
        )


# -- the owner, at once --------------------------------------------------------------------


async def test_every_owner_is_emailed_the_moment_a_gift_is_paid_without_the_message(
    client, db, admin_headers, scripted
):
    second, _ = await add_admin(db, role="owner")
    h = await register(client)
    order = await make_order(client, h, admin_headers, gift=GIFT)
    assert [
        r for r in await _outbox(db, "notify.send_email") if "gift" in (r.dedupe_key or "")
    ] == []
    await _pay(client, h, order["id"])
    mails = [
        r
        for r in await _outbox(db, "notify.send_email")
        if (r.dedupe_key or "").startswith(f"admin:gift:{order['id']}:paid")
    ]
    assert second.email in {m.payload["to_email"] for m in mails} and len(mails) >= 2
    payload = mails[0].payload
    assert payload["template"] == "admin_gift_paid"
    assert order["order_number"] in payload["subject"]
    blob = (payload["html"] + payload["text"]).lower()
    assert "tolu" not in blob and "happy birthday" not in blob and "example.com" not in blob
    now = datetime.now(UTC)
    assert all(_aware(r.run_at) <= now + timedelta(seconds=5) for r in mails)


async def test_a_plain_order_sends_the_owner_nothing(client, db, admin_headers, scripted):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    await _pay(client, h, order["id"])
    assert not [r for r in await _outbox(db, "notify.send_email") if "gift" in (r.dedupe_key or "")]


# -- the recipient: when it is queued --------------------------------------------------------


async def test_the_check_in_is_queued_on_delivery_for_a_day_later_and_carries_no_address(
    client, db, admin_headers, scripted
):
    _h, order = await _gift_order(client, db, admin_headers)
    assert await _outbox(db, "gift.recipient_check_in") == []
    await _deliver(client, db, admin_headers, order)
    (task,) = await _outbox(db, "gift.recipient_check_in")
    assert task.payload == {"order_id": order["id"]}
    run_at = _aware(task.run_at)
    assert abs((run_at - (datetime.now(UTC) + timedelta(hours=24))).total_seconds()) < 10
    for row in (await db.execute(select(TaskOutbox))).scalars():
        assert "tolu@example.com" not in repr(row.payload).lower(), row.task_name


async def test_no_recipient_email_means_no_check_in(client, db, admin_headers, scripted):
    _h, order = await _gift_order(client, db, admin_headers, recipient_email=None)
    await _deliver(client, db, admin_headers, order)
    assert await _outbox(db, "gift.recipient_check_in") == []


async def test_a_plain_order_queues_no_check_in(client, db, admin_headers, scripted):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    for item in order["items"]:
        await map_variant(client, admin_headers, item["variant_id"], provider="printify")
    from tests.test_order_hold import _stocked

    await _stocked(db, order)
    row = await _row(db, order["id"])
    row.price_breakdown = {**row.price_breakdown, "provider_rationale": "only printify has it"}
    await db.flush()
    await _pay(client, h, order["id"])
    await _past_hold(db, order["id"])
    await fulfillment_service.release_order(db, UUID(order["id"]))
    shipment = (await db.execute(select(Fulfillment))).scalar_one()
    for status in ("shipped", "delivered"):
        await fulfillment_service.apply_update(
            db,
            shipment.provider,
            shipment.provider_order_id,
            status,
            tracking_number="T1" if status == "shipped" else None,
            actor="provider:test",
        )
    assert await _outbox(db, "gift.recipient_check_in") == []


# -- the recipient: the email itself ---------------------------------------------------------


async def test_the_recipient_gets_one_warm_note_with_nothing_of_the_order_and_then_the_address_is_gone(
    client, db, admin_headers, scripted, monkeypatch
):
    _h, order = await _gift_order(client, db, admin_headers, recipient_name="Tolu <b>")
    await _deliver(client, db, admin_headers, order)
    port = Port()
    _use(monkeypatch, port)

    assert await fulfillment_service.send_gift_check_in(db, UUID(order["id"])) == "sent"
    (message,) = port.sent
    assert message.to_email == "tolu@example.com"
    assert message.subject == "Have you received your gift?"
    for body in (message.html, message.text):
        low = body.lower()
        assert "someone special sent you a gift from paintacles" in low
        assert "just reply to this email" in low
        assert order["order_number"].lower() not in low
        assert "$" not in body and "accra" not in low and "happy birthday" not in low
        assert "printify" not in low and "print on demand" not in low
        assert "unsubscribe" not in low and "% off" not in low and "shop" not in low
    assert "<b>" not in message.html and "&lt;b&gt;" in message.html, "the name is escaped"
    assert "delete it within 90 days" in message.text and "delete it within 90 days" in message.html
    assert port.closed == 1

    row = await _row(db, order["id"])
    await db.refresh(row)
    assert row.gift_recipient_email is None
    assert await fulfillment_service.send_gift_check_in(db, UUID(order["id"])) == "noop"
    assert len(port.sent) == 1


async def test_it_waits_while_the_gift_is_not_delivered_and_keeps_the_address(
    client, db, admin_headers, scripted, monkeypatch
):
    _h, order = await _gift_order(client, db, admin_headers)
    port = Port()
    _use(monkeypatch, port)
    assert await fulfillment_service.send_gift_check_in(db, UUID(order["id"])) == "noop"
    assert port.sent == []
    assert (await _row(db, order["id"])).gift_recipient_email == "tolu@example.com"


async def test_the_order_is_not_locked_while_the_email_provider_is_called(
    client, db, admin_headers, scripted, monkeypatch
):
    _h, order = await _gift_order(client, db, admin_headers)
    await _deliver(client, db, admin_headers, order)
    calls: list[str] = []
    real_load = fulfillment_service._load_order

    async def spy_load(session, order_id, *, lock=False):
        calls.append("lock" if lock else "read")
        return await real_load(session, order_id, lock=lock)

    class SpyPort(Port):
        async def send_email(self, message) -> str:
            calls.append("send")
            return await super().send_email(message)

    monkeypatch.setattr(fulfillment_service, "_load_order", spy_load)
    _use(monkeypatch, SpyPort())
    assert await fulfillment_service.send_gift_check_in(db, UUID(order["id"])) == "sent"
    assert calls == ["read", "send", "lock"]
    row = await _row(db, order["id"])
    await db.refresh(row)
    assert row.gift_recipient_email is None


async def test_a_failed_send_keeps_the_address_for_the_retry(
    client, db, admin_headers, scripted, monkeypatch
):
    _h, order = await _gift_order(client, db, admin_headers)
    await _deliver(client, db, admin_headers, order)
    _use(monkeypatch, Port(fail=NotifyError("provider down")))
    with pytest.raises(NotifyError):
        await fulfillment_service.send_gift_check_in(db, UUID(order["id"]))
    assert (await _row(db, order["id"])).gift_recipient_email == "tolu@example.com"
    good = Port()
    _use(monkeypatch, good)
    assert await fulfillment_service.send_gift_check_in(db, UUID(order["id"])) == "sent"


async def test_a_suppressed_address_is_not_written_to_and_is_dropped(
    client, db, admin_headers, scripted, monkeypatch
):
    _h, order = await _gift_order(client, db, admin_headers)
    await _deliver(client, db, admin_headers, order)
    db.add(EmailSuppression(email="tolu@example.com", reason=SuppressionReason.HARD_BOUNCE))
    await db.flush()
    port = Port()
    _use(monkeypatch, port)
    assert await fulfillment_service.send_gift_check_in(db, UUID(order["id"])) == "skipped"
    assert port.sent == []
    row = await _row(db, order["id"])
    await db.refresh(row)
    assert row.gift_recipient_email is None


async def test_a_refunded_order_never_writes_to_the_recipient(
    client, db, admin_headers, scripted, monkeypatch
):
    _h, order = await _gift_order(client, db, admin_headers)
    await _deliver(client, db, admin_headers, order)
    row = await _row(db, order["id"])
    from domains.orders.models import OrderStatus

    row.status = OrderStatus.REFUNDED
    await db.flush()
    port = Port()
    _use(monkeypatch, port)
    assert await fulfillment_service.send_gift_check_in(db, UUID(order["id"])) == "noop"
    assert port.sent == []
    await db.refresh(row)
    assert row.gift_recipient_email is None


# -- expiry ----------------------------------------------------------------------------------


async def test_an_address_that_was_never_used_is_dropped_after_the_keep_period(
    client, db, admin_headers, scripted
):
    _h, order = await _gift_order(client, db, admin_headers)
    (task,) = await _outbox(db, "gift.forget_recipient_email")
    run_at = _aware(task.run_at)
    assert abs((run_at - (datetime.now(UTC) + timedelta(days=90))).total_seconds()) < 10
    assert await fulfillment_service.forget_gift_email(db, UUID(order["id"])) == "forgotten"
    assert await fulfillment_service.forget_gift_email(db, UUID(order["id"])) == "noop"
    row = await _row(db, order["id"])
    await db.refresh(row)
    assert row.gift_recipient_email is None


async def test_an_order_that_is_never_paid_still_loses_the_address(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await make_order(client, h, admin_headers, gift=GIFT)  # placed, never paid
    (task,) = await _outbox(db, "gift.forget_recipient_email")
    assert (
        abs((_aware(task.run_at) - (datetime.now(UTC) + timedelta(days=90))).total_seconds()) < 10
    )

    assert await fulfillment_service.forget_gift_email(db, UUID(order["id"])) == "forgotten"
    row = await _row(db, order["id"])
    await db.refresh(row)
    assert row.gift_recipient_email is None
    assert (await _record(db, order["id"])).reason == "expired"

    # Paying later queues nothing more: the timer started when the order was placed.
    await _pay(client, h, order["id"])
    assert len(await _outbox(db, "gift.forget_recipient_email")) == 1


async def test_a_gift_with_no_address_queues_no_expiry(client, db, admin_headers, scripted):
    h = await register(client)
    order = await make_order(
        client, h, admin_headers, gift={"is_gift": True, "message": "Happy birthday"}
    )
    await _pay(client, h, order["id"])
    assert await _outbox(db, "gift.forget_recipient_email") == []


def test_the_check_in_is_a_recipient_template_with_no_marketing():
    from domains.notify.registry import TEMPLATE_META

    meta = TEMPLATE_META["gift_check_in"]
    assert (meta.audience, meta.category, meta.mandatory) == ("recipient", "gifts", True)


# -- the audit record ----------------------------------------------------------------------


async def _record(db, order_id):
    from domains.orders.models import GiftRecipientRecord

    return (
        await db.execute(
            select(GiftRecipientRecord).where(GiftRecipientRecord.order_id == UUID(order_id))
        )
    ).scalar_one_or_none()


def _about_days_from_now(moment, days):
    target = datetime.now(UTC) + timedelta(days=days)
    return abs((_aware(moment) - target).total_seconds()) < 60


async def test_a_sent_check_in_keeps_the_address_in_an_encrypted_record_for_90_days(
    client, db, admin_headers, scripted, monkeypatch
):
    from sqlalchemy import text

    _h, order = await _gift_order(client, db, admin_headers)
    await _deliver(client, db, admin_headers, order)
    _use(monkeypatch, Port())
    assert await fulfillment_service.send_gift_check_in(db, UUID(order["id"])) == "sent"

    record = await _record(db, order["id"])
    assert record.recipient_email == "tolu@example.com" and record.reason == "sent"
    assert _about_days_from_now(record.expires_at, 90)
    stored = await db.scalar(
        text("SELECT recipient_email FROM gift_recipient_records WHERE id = :id"),
        {"id": record.id if db.get_bind().dialect.name == "postgresql" else record.id.hex},
    )
    assert stored and "tolu" not in stored.lower(), "encrypted at rest"
    assert (await _row(db, order["id"])).gift_recipient_email is None


@pytest.mark.parametrize("reason", ["suppressed", "refunded", "cancelled", "expired"])
async def test_every_way_the_address_leaves_the_order_records_why(
    client, db, admin_headers, scripted, monkeypatch, reason
):
    from domains.orders.models import OrderStatus

    h, order = await _gift_order(client, db, admin_headers)
    if reason == "suppressed":
        await _deliver(client, db, admin_headers, order)
        db.add(EmailSuppression(email="tolu@example.com", reason=SuppressionReason.HARD_BOUNCE))
        await db.flush()
        _use(monkeypatch, Port())
        assert await fulfillment_service.send_gift_check_in(db, UUID(order["id"])) == "skipped"
    elif reason == "refunded":
        await _deliver(client, db, admin_headers, order)
        (await _row(db, order["id"])).status = OrderStatus.REFUNDED
        await db.flush()
        _use(monkeypatch, Port())
        assert await fulfillment_service.send_gift_check_in(db, UUID(order["id"])) == "noop"
    elif reason == "cancelled":
        r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)
        assert r.status_code == 200, r.text
    else:
        assert await fulfillment_service.forget_gift_email(db, UUID(order["id"])) == "forgotten"

    record = await _record(db, order["id"])
    assert record is not None and record.reason == reason
    assert record.recipient_email == "tolu@example.com"
    assert _about_days_from_now(record.expires_at, 90)


async def test_the_daily_purge_deletes_records_past_their_ttl_only(
    client, db, admin_headers, scripted
):
    from workers.tasks.sync import run_purge_outbox

    _h, old = await _gift_order(client, db, admin_headers)
    _h2, fresh = await _gift_order(client, db, admin_headers)
    for order in (old, fresh):
        await fulfillment_service.forget_gift_email(db, UUID(order["id"]))
    (await _record(db, old["id"])).expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db.flush()

    report = await run_purge_outbox(db)
    assert report["gift_records_purged"] == 1
    db.expire_all()
    assert await _record(db, old["id"]) is None
    assert await _record(db, fresh["id"]) is not None


async def test_the_audit_period_follows_gift_audit_days(
    client, db, admin_headers, scripted, monkeypatch
):
    monkeypatch.setenv("GIFT_AUDIT_DAYS", "30")
    _h, order = await _gift_order(client, db, admin_headers)
    await fulfillment_service.forget_gift_email(db, UUID(order["id"]))
    assert _about_days_from_now((await _record(db, order["id"])).expires_at, 30)


async def test_the_audit_record_accepts_only_the_known_reasons(client, db, admin_headers):
    from sqlalchemy.exc import IntegrityError

    from domains.orders.models import GIFT_RECORD_REASONS, GiftRecipientRecord, OrderStatus

    # The order's own end states are written as their status value, so they must be allowed.
    assert {OrderStatus.CANCELLED.value, OrderStatus.REFUNDED.value} <= set(GIFT_RECORD_REASONS)

    h = await register(client)
    order = await make_order(client, h, admin_headers, gift=GIFT)

    def record(reason):
        return GiftRecipientRecord(
            order_id=UUID(order["id"]),
            recipient_email="tolu@example.com",
            reason=reason,
            expires_at=datetime.now(UTC) + timedelta(days=90),
        )

    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            db.add(record("lost"))
            await db.flush()
    async with db.begin_nested():
        db.add(record("sent"))  # a known one still goes in
        await db.flush()
