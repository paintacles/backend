"""The production hold: set when payment is confirmed, ended by a per-order task or the
backstop, cancelled for an automatic full refund, never bypassed by accident."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select

from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.adapters import registry
from domains.fulfillment.adapters.test_adapter import TestAdapter
from domains.fulfillment.errors import HoldNotElapsedError
from domains.fulfillment.models import Fulfillment
from domains.inventory import service as inventory_service
from domains.inventory.schemas import LevelSnapshot
from domains.ops.models import DeadLetter, TaskOutbox
from domains.orders.models import Order, OrderEvent
from domains.payments.models import PaymentTransaction
from shared.providers import ProviderRateLimited
from tests.support import ADMIN_ACTOR, make_order, map_variant, register
from tests.test_payments_async import _pay

F = "/api/v1/fulfillment"


@pytest.fixture(autouse=True)
def _hold(monkeypatch):
    monkeypatch.setenv("ORDER_HOLD_MINUTES", "60")


async def _stocked(db, order):
    """Give the order's SKUs stock at Printify, so its routing rationale is a normal one."""
    await inventory_service.ensure_locations(db)
    await inventory_service.sync_levels(
        db, "printify", [LevelSnapshot(sku=i["sku"], quantity=5) for i in order["items"]]
    )


async def _paid(client, db, h, admin, *, stocked=True):
    order = await make_order(client, h, admin)
    for item in order["items"]:  # routing needs a Printify mapping (the sale was priced without)
        await map_variant(client, admin, item["variant_id"], provider="printify")
    if stocked:
        await _stocked(db, order)
        # the order was priced before stock existed: re-price its rationale like a real sale
        row = (await db.execute(select(Order).where(Order.id == UUID(order["id"])))).scalar_one()
        row.price_breakdown = {
            **row.price_breakdown,
            "provider_rationale": "only printify holds every line",
        }
        await db.flush()
    pay = (await _pay(client, h, order["id"])).json()
    assert pay["status"] == "confirmed", pay
    return order, pay


async def _row(db, order_id) -> Order:
    return (await db.execute(select(Order).where(Order.id == UUID(order_id)))).scalar_one()


def _aware(moment):
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


# -- setting the hold ----------------------------------------------------------------------


async def test_payment_sets_the_hold_schedules_the_release_and_sends_one_email(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    before = (await db.execute(select(TaskOutbox))).scalars().all()
    assert not [r for r in before if r.dedupe_key and "confirmation" in r.dedupe_key]

    await _pay(client, h, order["id"])
    got = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()
    release_at = datetime.fromisoformat(got["fulfillment_release_at"])
    assert (
        abs((_aware(release_at) - (datetime.now(UTC) + timedelta(minutes=60))).total_seconds()) < 5
    )
    assert any("production_hold_until" in (e["meta"] or {}) for e in got["events"]), (
        "the customer sees the hold in the order history"
    )

    rows = (await db.execute(select(TaskOutbox))).scalars().all()
    (release,) = [r for r in rows if r.task_name == "fulfillment.release_order"]
    assert release.dedupe_key == f"order:{order['id']}:release"
    assert release.payload == {"order_id": order["id"]}
    (mail,) = [r for r in rows if r.dedupe_key == f"order:{order['id']}:confirmation"]
    assert "Payment received" in mail.payload["subject"]
    assert "60 minutes" in mail.payload["html"] and "UTC" in mail.payload["html"]
    assert "$" in mail.payload["html"] and "cancel" in mail.payload["html"].lower()

    # asking to pay again (a replayed confirmation) neither moves the time nor adds a task
    await _pay(client, h, order["id"])
    again = (await _row(db, order["id"])).fulfillment_release_at
    assert _aware(again) == _aware(release_at)
    rows = (await db.execute(select(TaskOutbox))).scalars().all()
    assert len([r for r in rows if r.task_name == "fulfillment.release_order"]) == 1


async def test_no_hold_means_due_at_once(client, db, admin_headers, scripted, monkeypatch):
    monkeypatch.setenv("ORDER_HOLD_MINUTES", "0")
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    assert await fulfillment_service.release_order(db, UUID(order["id"])) == "routed"


# -- ending the hold -----------------------------------------------------------------------


async def test_release_boundary_and_idempotence(client, db, admin_headers, scripted):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    oid = UUID(order["id"])
    due = _aware((await _row(db, order["id"])).fulfillment_release_at)

    assert await fulfillment_service.release_order(db, oid, due - timedelta(minutes=1)) == "not_due"
    assert (await db.scalar(select(func.count()).select_from(Fulfillment))) == 0
    assert await fulfillment_service.release_order(db, oid, due + timedelta(minutes=1)) == "routed"
    assert (await _row(db, order["id"])).status.value in ("routed", "fulfilled")
    assert await fulfillment_service.release_order(db, oid, due + timedelta(minutes=2)) == "noop"
    assert (await db.scalar(select(func.count()).select_from(Fulfillment))) == 1


async def test_the_backstop_sweep_releases_what_is_due_and_only_that(
    client, db, admin_headers, scripted
):
    h = await register(client)
    a, _ = await _paid(client, db, h, admin_headers)
    h2 = await register(client)
    b, _ = await _paid(client, db, h2, admin_headers)
    due = _aware((await _row(db, a["id"])).fulfillment_release_at)
    row_b = await _row(db, b["id"])
    row_b.fulfillment_release_at = due + timedelta(hours=3)
    await db.flush()

    report = await fulfillment_service.release_due(db, now=due + timedelta(minutes=1))
    assert report == {"examined": 1, "routed": 1}
    assert (await _row(db, a["id"])).status.value in ("routed", "fulfilled")
    assert (await _row(db, b["id"])).status.value == "paid"


async def test_orders_without_a_release_time_are_never_released_automatically(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    row = await _row(db, order["id"])
    row.fulfillment_release_at = None  # paid before holds existed
    await db.flush()
    far = datetime.now(UTC) + timedelta(days=30)
    assert await fulfillment_service.release_order(db, UUID(order["id"]), far) == "manual"
    assert (await fulfillment_service.release_due(db, now=far))["examined"] == 0


async def test_automatic_routing_inside_the_hold_is_refused(client, db, admin_headers, scripted):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    with pytest.raises(HoldNotElapsedError):
        await fulfillment_service.route(db, UUID(order["id"]), "system:auto-release")


async def test_an_admin_can_release_early_only_with_explicit_confirmation(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    url = f"{F}/orders/{order['id']}/route"
    assert (await client.post(url, headers=h)).status_code == 403
    blocked = await client.post(url, headers=admin_headers)
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "hold_active"
    assert "release_at" in blocked.json()["error"]["meta"]
    assert (await db.scalar(select(func.count()).select_from(Fulfillment))) == 0

    ok = await client.post(f"{url}?confirm_early_release=true", headers=admin_headers)
    assert ok.status_code == 201
    from domains.orders.models import OrderEvent

    events = (
        (await db.execute(select(OrderEvent).where(OrderEvent.order_id == UUID(order["id"]))))
        .scalars()
        .all()
    )
    assert any((e.meta or {}).get("hold_bypassed_by") == ADMIN_ACTOR for e in events)


async def test_held_orders_are_shown_as_held_and_become_problems_only_when_overdue(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    queue = (await client.get("/api/v1/admin/review-queue", headers=admin_headers)).json()["items"]
    mine = [i for i in queue if i["order_id"] == order["id"]]
    assert [i["kind"] for i in mine] == ["held"]

    row = await _row(db, order["id"])
    row.fulfillment_release_at = datetime.now(UTC) - timedelta(minutes=5)
    await db.flush()
    queue = (await client.get("/api/v1/admin/review-queue", headers=admin_headers)).json()["items"]
    assert [i["kind"] for i in queue if i["order_id"] == order["id"]] == ["paid_unrouted"]


# -- when release must not be automatic ----------------------------------------------------


async def test_ambiguous_orders_are_left_for_a_person(client, db, admin_headers, scripted):
    h = await register(client)
    unstocked, _ = await _paid(client, db, h, admin_headers, stocked=False)  # "manual review"
    row = await _row(db, unstocked["id"])
    assert row.price_breakdown["provider_rationale"].startswith("no provider holds stock")
    far = datetime.now(UTC) + timedelta(days=1)
    assert await fulfillment_service.release_order(db, UUID(unstocked["id"]), far) == "review"

    h2 = await register(client)
    order, pay = await _paid(client, db, h2, admin_headers)
    ask = await client.post(
        f"/api/v1/payments/{pay['id']}/refund-requests",
        json={"amount_minor": 500, "reason": "preference"},
        headers=h2,
    )
    assert ask.status_code == 201
    assert await fulfillment_service.release_order(db, UUID(order["id"]), far) == "review"
    assert (await db.scalar(select(func.count()).select_from(Fulfillment))) == 0


class _Failing(TestAdapter):
    error: Exception = RuntimeError("boom")

    async def create_order(self, payload):
        raise self.error


async def test_failures_where_nothing_was_sent_retry_with_backoff(
    client, db, admin_headers, scripted, monkeypatch
):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    oid = UUID(order["id"])
    due = _aware((await _row(db, order["id"])).fulfillment_release_at)
    _Failing.error = ProviderRateLimited(30)
    monkeypatch.setattr(registry, "get", lambda name: _Failing())

    now = due + timedelta(minutes=1)
    assert await fulfillment_service.release_order(db, oid, now) == "retry_later"
    row = await _row(db, order["id"])
    assert _aware(row.fulfillment_release_at) == now + timedelta(minutes=10)
    (letter,) = (await db.execute(select(DeadLetter))).scalars().all()
    assert letter.task_name == "fulfillment.auto_release" and letter.attempts == 1
    assert (await db.scalar(select(func.count()).select_from(Fulfillment))) == 0
    again = [
        r
        for r in (await db.execute(select(TaskOutbox))).scalars()
        if r.task_name == "fulfillment.release_order" and r.status.value == "pending"
    ]
    assert len(again) == 1  # a fresh task for the retry

    # not due yet at the old time; due after the backoff, and the delay doubles
    assert await fulfillment_service.release_order(db, oid, now + timedelta(minutes=1)) == "not_due"
    later = now + timedelta(minutes=11)
    assert await fulfillment_service.release_order(db, oid, later) == "retry_later"
    assert _aware((await _row(db, order["id"])).fulfillment_release_at) == later + timedelta(
        minutes=20
    )


async def test_an_unknown_outcome_is_never_retried_automatically(
    client, db, admin_headers, scripted, monkeypatch
):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    oid = UUID(order["id"])
    due = _aware((await _row(db, order["id"])).fulfillment_release_at)
    _Failing.error = TimeoutError("read timed out after the request was sent")
    monkeypatch.setattr(registry, "get", lambda name: _Failing())

    assert (
        await fulfillment_service.release_order(db, oid, due + timedelta(minutes=1)) == "ambiguous"
    )
    assert (await _row(db, order["id"])).fulfillment_release_at is None
    kinds = {l.task_name for l in (await db.execute(select(DeadLetter))).scalars()}
    assert kinds == {"fulfillment.auto_release_ambiguous"}
    far = due + timedelta(days=2)
    assert await fulfillment_service.release_order(db, oid, far) == "manual"
    assert (await fulfillment_service.release_due(db, now=far))["examined"] == 0
    queue = (await client.get("/api/v1/admin/review-queue", headers=admin_headers)).json()["items"]
    assert "auto_release_ambiguous" in {i["kind"] for i in queue}


# -- cancelling ----------------------------------------------------------------------------


async def test_cancel_inside_the_hold_refunds_in_full_and_nothing_is_printed(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert [c["amount_minor"] for c in scripted.refund_calls] == [order["total_minor"]]

    due = _aware((await _row(db, order["id"])).fulfillment_release_at)
    far = due + timedelta(hours=2)
    assert await fulfillment_service.release_order(db, UUID(order["id"]), far) == "noop"
    assert (await db.scalar(select(func.count()).select_from(Fulfillment))) == 0
    assert TestAdapter._orders == {} or not any(order["id"] in k for k in TestAdapter._orders)

    mails = [
        r
        for r in (await db.execute(select(TaskOutbox))).scalars()
        if r.dedupe_key == f"order:{order['id']}:cancelled"
    ]
    assert len(mails) == 1 and "refunded automatically" in mails[0].payload["text"]


async def test_cancelling_twice_refunds_once(client, db, admin_headers, scripted):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    assert (await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)).status_code == 200
    second = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)
    assert second.status_code == 409 and second.json()["error"]["code"] == "illegal_transition"
    assert len(scripted.refund_calls) == 1


async def test_cancel_once_the_order_is_in_production_is_refused_clearly(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    due = _aware((await _row(db, order["id"])).fulfillment_release_at)
    await fulfillment_service.release_order(db, UUID(order["id"]), due + timedelta(minutes=1))
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "order_in_production"
    assert scripted.refund_calls == []


async def test_a_provider_outage_during_the_refund_does_not_fail_the_cancel(
    client, db, admin_headers, scripted
):
    from shared.providers import ProviderError

    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    scripted.next_refund.append(ProviderError("psp down"))
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert any("refund_pending_provider" in (e["meta"] or {}) for e in r.json()["events"])
    (txn,) = (
        (await db.execute(select(PaymentTransaction).where(PaymentTransaction.kind == "refund")))
        .scalars()
        .all()
    )
    assert txn.status == "initiated" and txn.amount_minor == order["total_minor"]


async def test_cancelling_closes_the_customers_own_open_refund_request(
    client, db, admin_headers, scripted
):
    from domains.payments.models import RefundRequest

    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers)
    await client.post(
        f"/api/v1/payments/{pay['id']}/refund-requests",
        json={"amount_minor": 700, "reason": "preference"},
        headers=h,
    )
    assert (await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)).status_code == 200
    statuses = sorted(r.status.value for r in (await db.execute(select(RefundRequest))).scalars())
    assert statuses == ["approved", "cancelled"]
    assert [c["amount_minor"] for c in scripted.refund_calls] == [order["total_minor"]]


async def test_cancelling_an_unpaid_order_sends_a_plain_notice_and_refunds_nothing(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    assert (await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=h)).status_code == 200
    assert scripted.refund_calls == []
    (mail,) = [
        r
        for r in (await db.execute(select(TaskOutbox))).scalars()
        if r.dedupe_key == f"order:{order['id']}:cancelled"
    ]
    assert "not charged" in mail.payload["text"]


# -- shipped / delivered / tracking --------------------------------------------------------


async def test_shipped_and_delivered_emails_go_out_once_and_tracking_shows_on_the_order(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    due = _aware((await _row(db, order["id"])).fulfillment_release_at)
    await fulfillment_service.release_order(db, UUID(order["id"]), due + timedelta(minutes=1))
    fulfillment = (await db.execute(select(Fulfillment))).scalar_one()

    async def update(status, **kw):
        await fulfillment_service.apply_update(
            db,
            fulfillment.provider,
            fulfillment.provider_order_id,
            status,
            actor="provider:test",
            **kw,
        )

    await update(
        "shipped", tracking_number="TRK1", carrier="DHL", tracking_url="javascript:alert(1)"
    )
    await update("shipped", tracking_number="TRK1", carrier="DHL")
    await update("delivered")
    rows = {r.dedupe_key: r for r in (await db.execute(select(TaskOutbox))).scalars()}
    shipped = rows[f"order:{order['id']}:shipped"]
    assert "TRK1" in shipped.payload["html"] and "javascript:" not in shipped.payload["html"]
    assert f"order:{order['id']}:delivered" in rows
    assert len([k for k in rows if k.endswith(":shipped")]) == 1

    got = (await client.get(f"/api/v1/orders/{order['id']}", headers=h)).json()
    assert got["fulfillment"]["tracking_number"] == "TRK1"
    listing = (await client.get("/api/v1/orders", headers=h)).json()["items"]
    assert listing[0]["fulfillment"]["carrier"] == "DHL"


async def test_a_shipped_report_after_a_fulfilled_one_moves_the_fulfillment_not_the_order_twice(
    client, db, admin_headers, scripted
):
    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    due = _aware((await _row(db, order["id"])).fulfillment_release_at)
    await fulfillment_service.release_order(db, UUID(order["id"]), due + timedelta(minutes=1))
    fulfillment = (await db.execute(select(Fulfillment))).scalar_one()

    for status in ("fulfilled", "shipped"):
        await fulfillment_service.apply_update(
            db,
            fulfillment.provider,
            fulfillment.provider_order_id,
            status,
            actor="provider:test",
        )

    assert fulfillment.status.value == "shipped"
    assert (await _row(db, order["id"])).status.value == "fulfilled"
    kinds = [
        e.kind.value
        for e in (
            await db.execute(select(OrderEvent).where(OrderEvent.order_id == UUID(order["id"])))
        ).scalars()
    ]
    assert kinds.count("fulfilled") == 1
