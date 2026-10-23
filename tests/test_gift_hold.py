"""Gift orders wait for the owner: the refund hold is untouched, nothing sends them to print
automatically, the owner can send one only after the hold, the sender can still cancel for an
automatic refund, the admin sees them as their own state, and a reminder fires if one waits."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select

from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.errors import GiftNeedsOwnerError
from domains.fulfillment.models import Fulfillment
from domains.notify.registry import TEMPLATE_META
from domains.ops.models import TaskOutbox
from domains.orders.models import Order, OrderEvent
from tests.support import ADMIN_ACTOR, add_admin, make_order, map_variant, register
from tests.test_order_hold import _stocked
from tests.test_payments_async import _pay

F = "/api/v1/fulfillment"
GIFT = {"is_gift": True, "message": "Happy birthday, Tolu!", "recipient_name": "Tolu"}


@pytest.fixture(autouse=True)
def _hold(monkeypatch):
    monkeypatch.setenv("ORDER_HOLD_MINUTES", "60")
    monkeypatch.setenv("GIFT_REMINDER_HOURS", "6")


async def _paid_gift(client, db, h, admin):
    order = await make_order(client, h, admin, gift=GIFT)
    for item in order["items"]:
        await map_variant(client, admin, item["variant_id"], provider="printify")
    await _stocked(db, order)
    row = await _row(db, order["id"])
    row.price_breakdown = {**row.price_breakdown, "provider_rationale": "only printify has it"}
    await db.flush()
    assert (await _pay(client, h, order["id"])).json()["status"] == "confirmed"
    return order


async def _row(db, order_id) -> Order:
    return (await db.execute(select(Order).where(Order.id == UUID(order_id)))).scalar_one()


def _aware(moment):
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def _past_hold(db, order_id, minutes=5):
    row = await _row(db, order_id)
    row.fulfillment_release_at = datetime.now(UTC) - timedelta(minutes=minutes)
    await db.flush()


async def _outbox(db, name):
    return [r for r in (await db.execute(select(TaskOutbox))).scalars() if r.task_name == name]


# -- payment: the refund hold stays, the automatic release does not -------------------------


async def test_a_paid_gift_keeps_the_refund_hold_and_schedules_no_release(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    row = await _row(db, order["id"])
    assert row.fulfillment_release_at is not None, "the hold the customer was told about"
    assert (
        abs(
            (
                _aware(row.fulfillment_release_at) - (datetime.now(UTC) + timedelta(minutes=60))
            ).total_seconds()
        )
        < 10
    )
    assert await _outbox(db, "fulfillment.release_order") == []

    (reminder,) = await _outbox(db, "gift.remind_owner")
    assert reminder.dedupe_key == f"order:{order['id']}:gift-reminder"
    assert (
        abs(
            (
                _aware(reminder.run_at) - (_aware(row.fulfillment_release_at) + timedelta(hours=6))
            ).total_seconds()
        )
        < 5
    )


async def test_a_plain_order_is_unchanged(client, db, admin_headers, scripted):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    await _pay(client, h, order["id"])
    assert len(await _outbox(db, "fulfillment.release_order")) == 1
    assert await _outbox(db, "gift.remind_owner") == []


async def test_nothing_releases_a_gift_automatically_however_long_it_waits(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    far = datetime.now(UTC) + timedelta(days=30)
    assert await fulfillment_service.release_order(db, UUID(order["id"]), far) == "gift"
    assert (await fulfillment_service.release_due(db, now=far))["examined"] == 0
    with pytest.raises(GiftNeedsOwnerError):
        await fulfillment_service.route(db, UUID(order["id"]), "system:auto-release", now=far)
    assert (await db.scalar(select(func.count()).select_from(Fulfillment))) == 0


# -- the owner sends it, only after the hold ------------------------------------------------


async def test_the_owner_cannot_release_a_gift_inside_the_refund_hold_even_with_confirmation(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    url = f"{F}/orders/{order['id']}/route"
    for suffix in ("", "?confirm_early_release=true"):
        r = await client.post(url + suffix, headers=admin_headers)
        error = r.json()["error"]
        assert r.status_code == 409 and error["code"] == "gift_hold_active", suffix
        assert error["meta"]["release_at"], suffix
    assert (await db.scalar(select(func.count()).select_from(Fulfillment))) == 0


async def test_after_the_hold_the_owner_sends_it_and_it_is_ledgered(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    await _past_hold(db, order["id"])
    r = await client.post(f"{F}/orders/{order['id']}/route", headers=admin_headers)
    assert r.status_code == 201, r.text[:300]
    assert (await _row(db, order["id"])).status.value in ("routed", "fulfilled")
    events = (
        (await db.execute(select(OrderEvent).where(OrderEvent.order_id == UUID(order["id"]))))
        .scalars()
        .all()
    )
    assert any((e.meta or {}).get("gift_sent_by") == ADMIN_ACTOR for e in events)
    shown = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()["events"]
    assert not any("gift_sent_by" in (e["meta"] or {}) for e in shown), "internal"


# -- the sender can still cancel until it is sent --------------------------------------------


async def test_the_sender_can_cancel_a_waiting_gift_for_an_automatic_refund(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    await _past_hold(db, order["id"])  # the refund hold is over; the owner has not sent it yet
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert [c["amount_minor"] for c in scripted.refund_calls] == [order["total_minor"]]
    assert (await db.scalar(select(func.count()).select_from(Fulfillment))) == 0


async def test_once_the_owner_has_sent_it_cancelling_is_refused(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    await _past_hold(db, order["id"])
    await client.post(f"{F}/orders/{order['id']}/route", headers=admin_headers)
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "order_in_production"


# -- the admin sees it as its own state ------------------------------------------------------


async def test_the_review_queue_calls_a_waiting_gift_a_gift_not_a_stuck_order(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)

    def mine(queue):
        return [i for i in queue if i["order_id"] == order["id"]]

    queue = (await client.get("/api/v1/admin/review-queue", headers=admin_headers)).json()["items"]
    (item,) = mine(queue)
    assert item["kind"] == "held" and "gift" in item["detail"]

    await _past_hold(db, order["id"])
    queue = (await client.get("/api/v1/admin/review-queue", headers=admin_headers)).json()["items"]
    (item,) = mine(queue)
    assert item["kind"] == "gift_awaiting_owner" and "awaiting owner" in item["detail"]
    assert all(i["kind"] != "paid_unrouted" for i in mine(queue))


async def test_the_order_detail_says_when_the_owner_is_expected_to_act(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    url = f"/api/v1/admin/orders/{order['id']}"
    detail = (await client.get(url, headers=admin_headers)).json()
    assert detail["awaiting_owner"] is False, "still inside the refund hold"
    assert detail["gift"]["message"] == GIFT["message"]
    assert detail["gift"]["recipient_name"] == "Tolu"

    await _past_hold(db, order["id"])
    assert (await client.get(url, headers=admin_headers)).json()["awaiting_owner"] is True
    await client.post(f"{F}/orders/{order['id']}/route", headers=admin_headers)
    assert (await client.get(url, headers=admin_headers)).json()["awaiting_owner"] is False


# -- the reminder ------------------------------------------------------------------------------


async def _reminders(db, order_id):
    return [
        r
        for r in await _outbox(db, "notify.send_email")
        if (r.dedupe_key or "").startswith(f"admin:gift:{order_id}:reminder")
    ]


async def test_a_waiting_gift_reminds_every_active_owner_and_never_names_the_customer(
    client, db, admin_headers, scripted
):
    h = await register(client)
    second, _ = await add_admin(db, role="owner")
    order = await _paid_gift(client, db, h, admin_headers)
    await _past_hold(db, order["id"], minutes=7 * 60)

    assert await fulfillment_service.remind_owner_of_gift(db, UUID(order["id"])) == "sent"
    mails = await _reminders(db, order["id"])
    recipients = {m.payload["to_email"] for m in mails}
    assert second.email in recipients and len(recipients) == len(mails) >= 2
    sample = mails[0].payload
    assert sample["template"] == "admin_gift_waiting"
    assert order["order_number"] in sample["subject"]
    blob = (sample["html"] + sample["text"]).lower()
    assert "7 hours" in blob and "happy birthday" not in blob and "tolu" not in blob
    assert "hours ago" not in blob  # counted from the end of the hold, not from payment

    # asking again queues the same messages under the same keys, which the sender collapses
    await fulfillment_service.remind_owner_of_gift(db, UUID(order["id"]))
    assert {m.dedupe_key for m in await _reminders(db, order["id"])} == {
        m.dedupe_key for m in mails
    }


async def _follow_ups(db, order_id):
    return sorted(
        (
            r
            for r in await _outbox(db, "gift.remind_owner")
            if (r.dedupe_key or "").startswith(f"order:{order_id}:gift-reminder:")
        ),
        key=lambda r: r.payload["attempt"],
    )


async def test_a_gift_still_waiting_is_reminded_again_a_few_hours_later(
    client, db, admin_headers, scripted
):
    import inspect

    from workers import runner
    from workers.tasks import relay
    from workers.tasks.sync import run_gift_reminder

    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    await _past_hold(db, order["id"], minutes=7 * 60)
    assert await _follow_ups(db, order["id"]) == []

    assert await fulfillment_service.remind_owner_of_gift(db, UUID(order["id"])) == "sent"
    (second,) = await _follow_ups(db, order["id"])
    assert second.payload == {"order_id": order["id"], "attempt": 2}
    assert second.dedupe_key == f"order:{order['id']}:gift-reminder:2"
    assert (
        abs((_aware(second.run_at) - (datetime.now(UTC) + timedelta(hours=6))).total_seconds()) < 10
    )
    # The row runs through the same wrappers as the first one.
    assert second.task_name in runner._LOCAL and second.task_name in relay._TASKS
    inspect.signature(run_gift_reminder).bind(**second.payload)

    # The second reminder is its own email, not collapsed into the first.
    first_keys = {m.dedupe_key for m in await _reminders(db, order["id"])}
    assert (
        await fulfillment_service.remind_owner_of_gift(db, UUID(order["id"]), attempt=2) == "sent"
    )
    all_keys = {m.dedupe_key for m in await _reminders(db, order["id"])}
    assert first_keys < all_keys
    assert all("reminder:2:" in key for key in all_keys - first_keys)
    assert (await _follow_ups(db, order["id"]))[-1].payload["attempt"] == 3


async def test_the_reminders_stop_at_the_limit_and_the_limit_is_configurable(
    client, db, admin_headers, scripted, monkeypatch
):
    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    await _past_hold(db, order["id"], minutes=7 * 60)
    oid = UUID(order["id"])

    for attempt in (1, 2, 3):
        assert await fulfillment_service.remind_owner_of_gift(db, oid, attempt=attempt) == "sent"
    assert [r.payload["attempt"] for r in await _follow_ups(db, order["id"])] == [2, 3, 4]
    # The default is four reminders in all: the fourth sends but queues no fifth.
    assert await fulfillment_service.remind_owner_of_gift(db, oid, attempt=4) == "sent"
    assert [r.payload["attempt"] for r in await _follow_ups(db, order["id"])] == [2, 3, 4]

    monkeypatch.setenv("GIFT_REMINDER_MAX", "1")
    other = await _paid_gift(client, db, await register(client), admin_headers)
    await _past_hold(db, other["id"], minutes=7 * 60)
    assert await fulfillment_service.remind_owner_of_gift(db, UUID(other["id"])) == "sent"
    assert await _follow_ups(db, other["id"]) == []


async def test_a_reminder_nobody_received_is_still_followed_up_but_a_sent_order_is_not(
    client, db, admin_headers, scripted
):
    from domains.admin.models import ACTIVE, Admin
    from domains.notify.models import EmailSuppression, SuppressionReason

    h = await register(client)
    sent = await _paid_gift(client, db, h, admin_headers)
    await _past_hold(db, sent["id"])
    await client.post(f"{F}/orders/{sent['id']}/route", headers=admin_headers)
    assert await fulfillment_service.remind_owner_of_gift(db, UUID(sent["id"])) == "noop"
    assert await _follow_ups(db, sent["id"]) == [], "nothing waits, so nothing more is queued"

    waiting = await _paid_gift(client, db, await register(client), admin_headers)
    await _past_hold(db, waiting["id"], minutes=7 * 60)
    for admin in (await db.execute(select(Admin).where(Admin.status == ACTIVE))).scalars():
        db.add(EmailSuppression(email=admin.email, reason=SuppressionReason.HARD_BOUNCE))
    await db.flush()
    assert await fulfillment_service.remind_owner_of_gift(db, UUID(waiting["id"])) == "skipped"
    (nxt,) = await _follow_ups(db, waiting["id"])
    assert nxt.payload["attempt"] == 2, "an owner may be reachable by the next one"


async def test_no_reminder_once_it_is_sent_or_cancelled_or_for_a_plain_order(
    client, db, admin_headers, scripted
):
    h = await register(client)
    sent = await _paid_gift(client, db, h, admin_headers)
    await _past_hold(db, sent["id"])
    await client.post(f"{F}/orders/{sent['id']}/route", headers=admin_headers)
    assert await fulfillment_service.remind_owner_of_gift(db, UUID(sent["id"])) == "noop"

    h2 = await register(client)
    cancelled = await _paid_gift(client, db, h2, admin_headers)
    await client.post(f"/api/v1/orders/{cancelled['id']}/cancel", headers=h2)
    assert await fulfillment_service.remind_owner_of_gift(db, UUID(cancelled["id"])) == "noop"

    h3 = await register(client)
    plain = await make_order(client, h3, admin_headers)
    await _pay(client, h3, plain["id"])
    assert await fulfillment_service.remind_owner_of_gift(db, UUID(plain["id"])) == "noop"
    assert await _reminders(db, sent["id"]) == await _reminders(db, plain["id"]) == []


def test_the_reminder_is_a_staff_template():
    meta = TEMPLATE_META["admin_gift_waiting"]
    assert (meta.audience, meta.category, meta.mandatory) == ("staff", "admin", True)


# -- what the sender is told ------------------------------------------------------------------


async def test_the_confirmation_tells_a_gift_sender_the_truth(client, db, admin_headers, scripted):
    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    (mail,) = [
        r
        for r in await _outbox(db, "notify.send_email")
        if r.dedupe_key == f"order:{order['id']}:confirmation"
    ]
    text = mail.payload["text"]
    assert "gift message to the order by hand" in text
    assert "on hold for 60 minutes" in text and "you can cancel it from your account" in text
    assert "goes to print and can no longer be cancelled" not in text
    assert "print on demand" not in text.lower() and "printify" not in text.lower()


async def test_a_reminder_nobody_can_receive_is_skipped_not_sent(
    client, db, admin_headers, scripted, caplog
):
    from domains.admin.models import ACTIVE, Admin
    from domains.notify.models import EmailSuppression, SuppressionReason

    h = await register(client)
    order = await _paid_gift(client, db, h, admin_headers)
    await _past_hold(db, order["id"], minutes=7 * 60)
    for admin in (await db.execute(select(Admin).where(Admin.status == ACTIVE))).scalars():
        db.add(EmailSuppression(email=admin.email, reason=SuppressionReason.HARD_BOUNCE))
    await db.flush()

    with caplog.at_level("WARNING"):
        assert await fulfillment_service.remind_owner_of_gift(db, UUID(order["id"])) == "skipped"
    assert await _reminders(db, order["id"]) == []
    assert "notify.staff_alert_lost kind=gift_waiting" in caplog.text
