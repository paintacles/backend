"""The one reminder about a cart left alone: after 48 hours, once per idle period, opt-in only,
and never an offer."""

import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, update

from core.config import ConfigError, cart_reminder_hours
from domains.catalog.models import Variant
from domains.orders import reminders
from domains.orders.models import Cart, CartStatus, Order
from tests.rewards_support import C, customer, settled_order
from tests.test_cart_quote_checkout import _cart, _product

O = "/api/v1/orders"


def now() -> datetime:
    return datetime.now(UTC)


async def reminder_mails(db, to_email: str | None = None) -> list[dict]:
    from domains.ops.models import TaskOutbox

    rows = (
        await db.execute(select(TaskOutbox).where(TaskOutbox.task_name == "notify.send_email"))
    ).scalars()
    found = [r.payload for r in rows if r.payload["template"] == "cart_reminder"]
    return found if to_email is None else [m for m in found if m["to_email"] == to_email]


async def idle(db, cart_id: str, hours: float) -> None:
    await db.execute(
        update(Cart)
        .where(Cart.id == UUID(cart_id))
        .values(updated_at=now() - timedelta(hours=hours), reminded_at=None)
    )
    await db.flush()
    db.expire_all()


async def shopper(client, admin_headers, *, marketing=True, qty=1):
    _, (vid,) = await _product(client, admin_headers)
    h, cid, email = await customer(client, marketing=marketing)
    return h, cid, email, vid, await _cart(client, h, vid, qty=qty)


async def sweep(db, at: datetime | None = None) -> int:
    report = await reminders.run(db, at or now())
    await db.flush()
    return report["cart_reminders"]


async def test_a_cart_left_for_two_days_gets_one_reminder(client, admin_headers, db):
    _, _, email, _, cart = await shopper(client, admin_headers, qty=2)
    await idle(db, cart, 49)
    assert await sweep(db) == 1
    (mail,) = await reminder_mails(db, email)
    assert mail["subject"] == "You left something in your cart"
    assert "x2" in mail["text"]
    assert await sweep(db) == 0
    assert len(await reminder_mails(db, email)) == 1


async def test_a_cart_touched_less_than_forty_eight_hours_ago_is_left_alone(
    client, admin_headers, db
):
    _, _, email, _, cart = await shopper(client, admin_headers)
    await idle(db, cart, 47)
    assert await sweep(db) == 0
    assert await reminder_mails(db, email) == []


async def test_the_email_offers_nothing_and_shows_todays_prices(client, admin_headers, db):
    _, _, email, _, cart = await shopper(client, admin_headers)
    await idle(db, cart, 50)
    await sweep(db)
    text = (await reminder_mails(db, email))[0]["text"].lower()
    for word in (
        "discount",
        "% off",
        "coupon",
        "code",
        "expires",
        "hurry",
        "last chance",
        "you save",
    ):
        assert word not in text
    assert "$" in text and "before shipping and tax" in text
    assert "stop these emails" in text


async def test_a_customer_who_did_not_agree_to_promotional_mail_gets_nothing(
    client, admin_headers, db
):
    _, _, email, _, cart = await shopper(client, admin_headers, marketing=False)
    await idle(db, cart, 60)
    assert await sweep(db) == 0
    assert await reminder_mails(db, email) == []


async def test_a_customer_who_unsubscribes_is_not_mailed(client, admin_headers, db):
    h, _, email, _, cart = await shopper(client, admin_headers)
    await client.patch(f"{C}/me/preferences", json={"marketing_emails": False}, headers=h)
    await idle(db, cart, 60)
    assert await sweep(db) == 0
    assert await reminder_mails(db, email) == []


async def test_an_empty_cart_is_not_reminded(client, admin_headers, db):
    h, _, _email = await customer(client)
    cart = (await client.post(f"{O}/carts", headers=h)).json()["id"]
    await idle(db, cart, 60)
    assert await sweep(db) == 0


async def test_a_cart_with_nothing_left_to_buy_is_not_reminded(client, admin_headers, db):
    _, _, email, vid, cart = await shopper(client, admin_headers)
    await idle(db, cart, 60)
    variant = await db.get(Variant, UUID(vid))
    await db.delete(variant)
    await db.flush()
    db.expire_all()
    assert await sweep(db) == 0
    assert await reminder_mails(db, email) == []


async def test_a_converted_or_abandoned_cart_is_not_reminded(client, admin_headers, db):
    _, _, _, _, converted = await shopper(client, admin_headers)
    _, _, _, _, abandoned = await shopper(client, admin_headers)
    for cart, status in ((converted, CartStatus.CONVERTED), (abandoned, CartStatus.ABANDONED)):
        await idle(db, cart, 60)
        await db.execute(update(Cart).where(Cart.id == UUID(cart)).values(status=status))
    await db.flush()
    assert await sweep(db) == 0


async def test_an_order_placed_since_the_cart_was_touched_stops_the_reminder(
    client, admin_headers, db
):
    _, cid, email, _, cart = await shopper(client, admin_headers)
    await idle(db, cart, 60)
    await settled_order(db, cid, days_ago=0)  # an order made after the last touch
    await db.execute(
        update(Order).where(Order.customer_id == cid).values(created_at=now() - timedelta(hours=5))
    )
    await db.flush()
    assert await sweep(db) == 0
    assert await reminder_mails(db, email) == []


async def test_touching_the_cart_again_starts_a_new_idle_period(client, admin_headers, db):
    h, _, email, vid, cart = await shopper(client, admin_headers)
    await idle(db, cart, 49)
    assert await sweep(db) == 1
    await client.post(f"{O}/carts/{cart}/items", json={"variant_id": vid, "quantity": 1}, headers=h)
    assert await sweep(db) == 0  # touched again: not idle yet
    await db.execute(
        update(Cart)
        .where(Cart.id == UUID(cart))
        .values(updated_at=now() - timedelta(hours=49), reminded_at=now() - timedelta(hours=100))
    )  # as if the second touch was 49 hours ago and the first reminder long before it
    await db.flush()
    db.expire_all()
    assert await sweep(db) == 1
    assert len(await reminder_mails(db, email)) == 2


async def test_there_is_no_weekly_limit_across_a_customers_carts(client, admin_headers, db):
    _, (vid,) = await _product(client, admin_headers)
    h, _cid, email = await customer(client)
    for _ in range(3):
        cart = (await client.post(f"{O}/carts", headers=h)).json()["id"]
        await client.post(
            f"{O}/carts/{cart}/items", json={"variant_id": vid, "quantity": 1}, headers=h
        )
        await idle(db, cart, 49)
        assert await sweep(db) == 1
        await db.execute(
            update(Cart).where(Cart.id == UUID(cart)).values(status=CartStatus.CONVERTED)
        )
        await db.flush()
    assert len(await reminder_mails(db, email)) == 3


async def test_a_sweep_that_was_down_still_reminds_within_the_grace_period_only(
    client, admin_headers, db
):
    _, _, early, _, recent = await shopper(client, admin_headers)
    _, _, late, _, old = await shopper(client, admin_headers)
    await idle(db, recent, 48 + 60)
    await idle(db, old, 48 + 100)
    assert await sweep(db) == 1
    assert len(await reminder_mails(db, early)) == 1 and await reminder_mails(db, late) == []


async def test_the_email_shows_three_items_and_counts_the_rest(client, admin_headers, db):
    h, _cid, email = await customer(client)
    vids = [(await _product(client, admin_headers))[1][0] for _ in range(5)]
    cart = await _cart(client, h, *vids)
    await idle(db, cart, 49)
    await sweep(db)
    text = (await reminder_mails(db, email))[0]["text"]
    assert text.count(" x1 ") == 3 and "and 2 more" in text


async def test_the_reminder_is_priced_in_the_customers_currency(client, admin_headers, db):
    from tests.test_cart_quote_checkout import _set_rate

    await _set_rate(client, admin_headers, "EUR", "0.9", 1)
    h, _cid, email = await customer(client)
    await client.patch(f"{C}/me/preferences", json={"preferred_currency": "EUR"}, headers=h)
    _, (vid,) = await _product(client, admin_headers)
    cart = await _cart(client, h, vid)
    await idle(db, cart, 49)
    await sweep(db)
    assert "€" in (await reminder_mails(db, email))[0]["text"]


async def test_a_price_that_moved_shows_the_price_today(client, admin_headers, db):
    _, _, email, vid, cart = await shopper(client, admin_headers)
    await idle(db, cart, 49)
    variant = await db.get(Variant, UUID(vid))
    variant.price_minor = 4321
    await db.flush()
    await sweep(db)
    assert "$43.21" in (await reminder_mails(db, email))[0]["text"]


async def test_reminding_does_not_change_when_the_customer_last_touched_the_cart(
    client, admin_headers, db
):
    _, _, _, _, cart = await shopper(client, admin_headers)
    await idle(db, cart, 49)
    before = (await db.get(Cart, UUID(cart))).updated_at
    await sweep(db)
    db.expire_all()
    row = await db.get(Cart, UUID(cart))
    assert row.updated_at == before and row.reminded_at is not None


async def test_the_reminder_window_is_configurable_and_always_before_the_abandon_sweep(
    monkeypatch,
):
    assert cart_reminder_hours() == 48
    monkeypatch.setenv("CART_REMINDER_HOURS", "24")
    assert cart_reminder_hours() == 24
    for bad in ("0", "721", "soon"):
        monkeypatch.setenv("CART_REMINDER_HOURS", bad)
        with pytest.raises(ConfigError):
            cart_reminder_hours()
    monkeypatch.setenv("CART_REMINDER_HOURS", "48")
    monkeypatch.setenv("CART_ABANDON_DAYS", "2")
    with pytest.raises(ConfigError):
        cart_reminder_hours()


async def test_the_serverless_mirror_and_schedule(client, monkeypatch):
    import inspect

    from workers import scheduler
    from workers.taskiq_app import broker
    from workers.tasks import sync

    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    assert broker.find_task("sync.cart_reminders") is sync.cart_reminders
    assert 'sync.cart_reminders.schedule_by_cron(source, "10,40 * * * *")' in inspect.getsource(
        scheduler.main
    )
    assert (await client.post("/internal/sync/cart-reminders")).status_code == 401
    ok = await client.post(
        "/internal/sync/cart-reminders", headers={"X-Task-Secret": "pull-secret-for-tests"}
    )
    assert ok.status_code == 200 and ok.json() == {"cart_reminders": 0}
    _ = uuid


async def test_the_link_goes_to_the_cart(client, admin_headers, db):
    _, _, email, _, cart = await shopper(client, admin_headers)
    await idle(db, cart, 49)
    await sweep(db)
    assert "/cart" in (await reminder_mails(db, email))[0]["text"]


async def test_a_suppressed_address_is_not_counted_and_does_not_come_back_every_sweep(
    client, admin_headers, db
):
    from domains.notify import service
    from domains.notify.models import SuppressionReason

    _, _, email, _, cart = await shopper(client, admin_headers)
    await service.suppress(db, email, SuppressionReason.HARD_BOUNCE, None)
    await idle(db, cart, 49)
    assert await sweep(db) == 0
    assert await reminder_mails(db, email) == []
    row = await db.get(Cart, UUID(cart))
    assert row.reminded_at is not None  # decided for this idle period; not picked again


async def test_a_cart_touched_while_the_sweep_was_pricing_it_is_not_reminded(
    client, admin_headers, db
):
    from domains.orders import repository

    _, _, _, _, cart = await shopper(client, admin_headers)
    await idle(db, cart, 49)
    seen = (await db.get(Cart, UUID(cart))).updated_at
    await db.execute(update(Cart).where(Cart.id == UUID(cart)).values(updated_at=now()))
    await db.flush()
    assert not await repository.claim_cart_reminder(db, UUID(cart), seen, now())
    db.expire_all()
    assert (await db.get(Cart, UUID(cart))).reminded_at is None


async def test_two_sweeps_cannot_both_take_the_same_cart(client, admin_headers, db):
    from domains.orders import repository

    _, _, _, _, cart = await shopper(client, admin_headers)
    await idle(db, cart, 49)
    seen = (await db.get(Cart, UUID(cart))).updated_at
    assert await repository.claim_cart_reminder(db, UUID(cart), seen, now())
    assert not await repository.claim_cart_reminder(db, UUID(cart), seen, now())
