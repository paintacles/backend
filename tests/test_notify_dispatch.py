"""What reaches the outbox: the gate every email passes, and the way out optional ones carry."""

import inspect
import uuid

import pytest
from sqlalchemy import func, select

from domains.customers.models import Customer
from domains.notify import service, unsubscribe
from domains.notify.models import SuppressionReason
from domains.notify.registry import ORDER_UPDATES, TEMPLATE_META, TEMPLATES
from domains.ops.models import TaskOutbox
from tests.support import register
from workers import dispatch
from workers.tasks.notify import run_send_email


@pytest.fixture
def fixed_render(monkeypatch):
    """Templates need their own contexts; the gate does not care what the message says."""
    monkeypatch.setattr(dispatch, "render", lambda template, context: ("s", "<p>h</p>", "t"))


async def make_customer(db) -> Customer:
    customer = Customer(
        email=f"c-{uuid.uuid4().hex[:8]}@example.com", password_hash="x", phone="+14155550100"
    )
    db.add(customer)
    await db.flush()
    return customer


async def queued(db) -> list[TaskOutbox]:
    return list((await db.execute(select(TaskOutbox))).scalars())


# -- the gate ------------------------------------------------------------------------------------


@pytest.mark.parametrize("template", TEMPLATES)
async def test_a_bounced_address_gets_no_email_of_any_kind(db, fixed_render, template):
    await service.suppress(db, "gone@example.com", SuppressionReason.HARD_BOUNCE, None)
    await dispatch._send(db, f"k:{template}", template, "gone@example.com", "A", {})
    assert await queued(db) == []


@pytest.mark.parametrize("template", TEMPLATES)
async def test_an_unsubscribed_address_still_gets_mandatory_mail(db, fixed_render, template):
    await service.suppress(db, "u@example.com", SuppressionReason.UNSUBSCRIBE, None)
    await dispatch._send(db, f"k:{template}", template, "u@example.com", "A", {})
    assert len(await queued(db)) == (1 if TEMPLATE_META[template].mandatory else 0)


@pytest.mark.parametrize("template", TEMPLATES)
async def test_an_address_nobody_flagged_gets_every_template(db, fixed_render, template):
    await dispatch._send(db, f"k:{template}", template, "fine@example.com", "A", {})
    # Promotional mail needs the customer's consent, and there is no customer here.
    assert len(await queued(db)) == (0 if TEMPLATE_META[template].category == "marketing" else 1)


async def test_every_path_to_the_outbox_goes_through_the_gate(db, fixed_render):
    """Receipts, credit notes, refund and charge notices used to enqueue directly; a bounced
    address must stop all of them, and a deleted account no longer gets them either."""
    await service.suppress(db, "gone@example.com", SuppressionReason.COMPLAINT, None)
    common = {"to_email": "gone@example.com", "to_name": "A", "context": {}}
    await dispatch.enqueue_receipt(db, invoice_id=1, **common)
    await dispatch.enqueue_credit_note(db, credit_note_id=1, **common)
    await dispatch.enqueue_refund_decision(db, request_id=1, approved=True, **common)
    await dispatch.enqueue_charge_returned(
        db, review_id=1, refund_txn_id=1, kind="duplicate", **common
    )
    await dispatch.enqueue_receipt(
        db, invoice_id=2, to_email="x@deleted.invalid", to_name="A", context={}
    )
    assert await queued(db) == []


async def test_the_same_event_still_queues_one_email_per_key(db, fixed_render):
    for _ in range(2):
        await dispatch.enqueue_receipt(
            db, invoice_id=7, to_email="fine@example.com", to_name="A", context={}
        )
    rows = await queued(db)
    assert len(rows) == 2  # the outbox does not dedupe; the send ledger does
    assert {r.dedupe_key for r in rows} == {"invoice:7:receipt"}


# -- optional mail and its way out -----------------------------------------------------------------


async def ship(db, customer, order_id="o1"):
    await dispatch.enqueue_order_shipped(
        db,
        order_id=order_id,
        order_number="PT-1",
        to_email=customer.email,
        to_name="Ada",
        carrier="DHL",
        tracking_number="TRK1",
        tracking_url="https://track.example.com/1",
        customer_id=customer.id,
    )


async def test_a_shipping_email_carries_a_signed_unsubscribe_link(db, monkeypatch):
    monkeypatch.delenv("API_BASE_URL", raising=False)
    customer = await make_customer(db)
    await ship(db, customer)
    (row,) = await queued(db)
    token = unsubscribe.make_token(customer.id, ORDER_UPDATES)
    assert f"/unsubscribe?token={token}" in row.payload["html"]
    assert f"/unsubscribe?token={token}" in row.payload["text"]
    assert "Stop these emails" in row.payload["html"]
    assert row.payload["unsubscribe_url"] is None  # no public API address, no header
    assert row.payload["template"] == "order_shipped"
    inspect.signature(run_send_email).bind(**row.payload)  # the task still takes this payload


async def test_with_a_public_api_address_the_email_also_gets_the_one_click_header(db, monkeypatch):
    monkeypatch.setenv("API_BASE_URL", "https://api.example.com/")
    customer = await make_customer(db)
    await ship(db, customer)
    (row,) = await queued(db)
    token = unsubscribe.make_token(customer.id, ORDER_UPDATES)
    assert row.payload["unsubscribe_url"] == (
        f"https://api.example.com/api/v1/email/unsubscribe?token={token}"
    )


async def test_choosing_no_order_updates_stops_shipped_and_delivered_only(db, fixed_render):
    customer = await make_customer(db)
    await service.set_category(db, customer.id, ORDER_UPDATES, False)
    await ship(db, customer)
    await dispatch.enqueue_order_delivered(
        db,
        order_id="o1",
        order_number="PT-1",
        to_email=customer.email,
        to_name="Ada",
        customer_id=customer.id,
    )
    assert await queued(db) == []
    await dispatch.enqueue_receipt(
        db, invoice_id=1, to_email=customer.email, to_name="Ada", context={}
    )
    assert len(await queued(db)) == 1  # the money trail is not a choice


async def test_mandatory_mail_has_no_unsubscribe_link(db):
    await dispatch.enqueue_order_cancelled(
        db, order_id="o9", order_number="PT-9", to_email="a@example.com", to_name="A", refunded=True
    )
    (row,) = await queued(db)
    assert "Stop these emails" not in row.payload["html"]
    assert row.payload["unsubscribe_url"] is None


async def test_an_unsubscribe_url_that_is_not_https_is_not_rendered(db):
    from domains.notify.rendering import render

    _, html, text = render(
        "order_shipped",
        {"order_number": "PT-1", "unsubscribe_url": "javascript:alert(1)"},
    )
    assert "javascript" not in html and "Stop these emails" not in text


async def test_delivered_emails_get_the_link_too(db):
    from domains.notify.rendering import render

    _, html, text = render(
        "order_delivered", {"order_number": "PT-1", "unsubscribe_url": "https://x.example/u?t=1"}
    )
    assert 'href="https://x.example/u?t=1"' in html and "Stop these emails:" in text


# -- through the real shipping flow ----------------------------------------------------------------


async def test_the_shipped_email_for_a_real_order_honours_the_customers_choice(
    client, db, admin_headers, scripted
):
    from domains.fulfillment import service as fulfillment_service
    from domains.fulfillment.models import Fulfillment
    from tests.test_order_hold import _aware, _paid, _row

    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    due = _aware((await _row(db, order["id"])).fulfillment_release_at)
    from datetime import timedelta
    from uuid import UUID

    await fulfillment_service.release_order(db, UUID(order["id"]), due + timedelta(minutes=1))
    fulfillment = (await db.execute(select(Fulfillment))).scalar_one()

    async def update(status):
        await fulfillment_service.apply_update(
            db,
            fulfillment.provider,
            fulfillment.provider_order_id,
            status,
            actor="provider:test",
            tracking_number="TRK1",
            carrier="DHL",
        )

    await update("shipped")
    shipped = (
        await db.execute(select(TaskOutbox).where(TaskOutbox.dedupe_key.like("%:shipped")))
    ).scalar_one()
    assert "Stop these emails" in shipped.payload["html"]

    off = await client.patch(
        "/api/v1/customers/me/email-preferences", json={"order_updates": False}, headers=h
    )
    assert off.status_code == 200
    await update("delivered")
    delivered = await db.scalar(
        select(func.count())
        .select_from(TaskOutbox)
        .where(TaskOutbox.dedupe_key.like("%:delivered"))
    )
    assert delivered == 0


# -- the signed token ------------------------------------------------------------------------------


def test_a_token_names_exactly_who_and_what_it_was_made_for():
    customer = uuid.uuid4()
    assert unsubscribe.read_token(unsubscribe.make_token(customer, "marketing")) == (
        customer,
        "marketing",
    )


def test_a_forged_edited_or_foreign_token_reads_as_nothing(monkeypatch):
    customer = uuid.uuid4()
    token = unsubscribe.make_token(customer, ORDER_UPDATES)
    body, _, sig = token.partition(".")
    other = unsubscribe.make_token(uuid.uuid4(), ORDER_UPDATES)
    for bad in (
        "",
        "x",
        "a.b",
        f"{body}.",
        f".{sig}",
        f"{body}.{sig}x",
        other.split(".")[0] + "." + sig,
    ):
        assert unsubscribe.read_token(bad) is None
    monkeypatch.setenv("SECRET_KEY", "a-different-secret-padded-to-32-bytes!!")
    assert unsubscribe.read_token(token) is None  # signed with another key


def test_a_token_for_a_category_nobody_can_switch_cannot_be_made_or_read():
    with pytest.raises(ValueError):
        unsubscribe.make_token(uuid.uuid4(), "order_money")
    import base64
    import hashlib
    import hmac

    body = f"{uuid.uuid4()}.order_money".encode()
    sig = hmac.new(unsubscribe._key(), body, hashlib.sha256).digest()
    enc = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    assert unsubscribe.read_token(f"{enc(body)}.{enc(sig)}") is None
