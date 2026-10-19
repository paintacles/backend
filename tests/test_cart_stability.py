"""A cart tells the customer what moved since they last looked, checkout refuses a total the
customer did not confirm, and a cart nobody touches is marked abandoned (and comes back)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from domains.catalog.models import Variant
from domains.orders.models import Cart, CartStatus, Order
from tests.support import expected_total, register
from tests.test_cart_quote_checkout import _address, _cart, _checkout, _product, _set_rate

O = "/api/v1/orders"


async def _bump(db, vid: str, **fields) -> None:
    variant = await db.get(Variant, uuid.UUID(vid))
    for name, value in fields.items():
        setattr(variant, name, value)
    await db.flush()


async def _view(client, h, cart_id, currency=None):
    q = f"?currency={currency}" if currency else ""
    r = await client.get(f"{O}/carts/{cart_id}{q}", headers=h)
    assert r.status_code == 200, r.text[:300]
    return r.json()


# -- the total the customer confirmed ------------------------------------------------------


async def test_checkout_requires_the_confirmed_total(client, db, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    r = await client.post(
        f"{O}/checkout",
        json={"cart_id": cart_id, "address_id": addr},
        headers={**h, "Idempotency-Key": uuid.uuid4().hex},
    )
    assert r.status_code == 422
    assert r.json()["error"]["field"] == "body.expected_total_minor"
    assert (await db.scalar(select(Order.id).limit(1))) is None
    assert (await _view(client, h, cart_id))["status"] == "active"


async def test_a_refused_total_carries_the_fresh_quote_and_no_internals(client, db, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers, price=2500)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    shown = await expected_total(client, h, {"cart_id": cart_id, "address_id": addr})
    await _bump(db, vid, price_minor=3100)  # the price moves after the customer confirmed
    r = await _checkout(client, h, cart_id, address_id=addr, expected_total_minor=shown)
    assert r.status_code == 409
    error = r.json()["error"]
    assert error["code"] == "price_changed"
    live = await client.post(f"{O}/quote", json={"cart_id": cart_id, "address_id": addr}, headers=h)
    assert error["meta"]["total_minor"] == live.json()["total_minor"] != shown
    assert error["meta"]["currency"] == "USD"
    assert error["meta"]["quote"] == live.json()  # exactly the customer view of a quote
    assert "provider" not in str(error["meta"]["quote"])
    assert (await db.scalar(select(Order.id).limit(1))) is None
    again = await _checkout(
        client, h, cart_id, address_id=addr, expected_total_minor=error["meta"]["total_minor"]
    )
    assert again.status_code == 201 and again.json()["total_minor"] == live.json()["total_minor"]


async def test_idempotent_replay_does_not_need_the_total_to_still_match(client, db, admin_headers):
    """The same key returns the same order before any price check: a retry after a network
    failure must not turn into a price_changed refusal."""
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    first = await _checkout(client, h, cart_id, address_id=addr, key="stable-key")
    assert first.status_code == 201
    await _bump(db, vid, price_minor=9900)
    replay = await _checkout(
        client, h, cart_id, address_id=addr, key="stable-key", expected_total_minor=1
    )
    assert replay.status_code == 201 and replay.json()["id"] == first.json()["id"]


# -- what changed since the customer looked ------------------------------------------------


async def test_price_changes_are_reported_until_acknowledged(client, db, admin_headers):
    h = await register(client)
    _, (up, down, same) = await _product(client, admin_headers, variants=3)
    cart_id = await _cart(client, h, up, down, same)
    assert (await _view(client, h, cart_id))["changes"] == []

    await _bump(db, up, price_minor=3000)
    await _bump(db, down, price_minor=2000)
    cart = await _view(client, h, cart_id)
    by_variant = {c["variant_id"]: c for c in cart["changes"]}
    assert set(by_variant) == {up, down}
    assert by_variant[up]["kind"] == "price_up"
    assert (by_variant[up]["was_minor"], by_variant[up]["now_minor"]) == (2500, 3000)
    assert by_variant[down]["kind"] == "price_down"
    assert (by_variant[down]["was_minor"], by_variant[down]["now_minor"]) == (2500, 2000)
    # Reading the cart again does not consume the report.
    assert len((await _view(client, h, cart_id))["changes"]) == 2

    acked = await client.post(f"{O}/carts/{cart_id}/acknowledge", headers=h)
    assert acked.status_code == 200 and acked.json()["changes"] == []
    assert (await _view(client, h, cart_id))["changes"] == []
    # A later move is reported against the acknowledged price, not the original one.
    await _bump(db, up, price_minor=3500)
    change = (await _view(client, h, cart_id))["changes"][0]
    assert (change["kind"], change["was_minor"], change["now_minor"]) == ("price_up", 3000, 3500)


async def test_acknowledging_never_changes_what_checkout_charges(client, db, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers, price=2500)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    await _bump(db, vid, price_minor=4000)
    await client.post(f"{O}/carts/{cart_id}/acknowledge", headers=h)
    live = await client.post(f"{O}/quote", json={"cart_id": cart_id, "address_id": addr}, headers=h)
    order = await _checkout(
        client, h, cart_id, address_id=addr, expected_total_minor=live.json()["total_minor"]
    )
    assert order.status_code == 201
    assert order.json()["items"][0]["unit_minor"] == 4000


async def test_adding_the_same_variant_again_does_not_hide_a_pending_change(
    client, db, admin_headers
):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers, price=2500)
    cart_id = await _cart(client, h, vid)
    await _bump(db, vid, price_minor=2800)
    r = await client.post(
        f"{O}/carts/{cart_id}/items", json={"variant_id": vid, "quantity": 1}, headers=h
    )
    assert r.status_code == 200
    assert [c["kind"] for c in r.json()["changes"]] == ["price_up"]
    patched = await client.patch(
        f"{O}/carts/{cart_id}/items/{r.json()['items'][0]['id']}",
        json={"quantity": 3},
        headers=h,
    )
    assert [c["kind"] for c in patched.json()["changes"]] == ["price_up"]


async def test_a_line_that_stops_and_resumes_being_sellable_is_reported_both_ways(
    client, db, admin_headers
):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    await _bump(db, vid, attributes={"listed": False})
    gone = await _view(client, h, cart_id)
    assert [c["kind"] for c in gone["changes"]] == ["unavailable"]
    assert gone["items"][0]["available"] is False  # the line is kept, never silently removed
    await client.post(f"{O}/carts/{cart_id}/acknowledge", headers=h)
    assert (await _view(client, h, cart_id))["changes"] == []
    assert (await _view(client, h, cart_id))["items"][0]["available"] is False

    await _bump(db, vid, attributes={})
    back = await _view(client, h, cart_id)
    assert [c["kind"] for c in back["changes"]] == ["back_available"]
    assert back["changes"][0]["now_minor"] == 2500


async def test_prices_are_only_compared_in_the_currency_they_were_seen_in(
    client, db, admin_headers
):
    await _set_rate(client, admin_headers, "EUR", "0.9", 1)
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    eur = await _view(client, h, cart_id, currency="EUR")
    assert eur["changes"] == []  # 2500 USD cents were never compared with a EUR figure
    await _bump(db, vid, price_minor=3000)
    in_eur = await _view(client, h, cart_id, currency="EUR")
    assert in_eur["changes"] == []  # still no baseline in EUR
    in_usd = await _view(client, h, cart_id)
    assert [c["kind"] for c in in_usd["changes"]] == ["price_up"]
    acked = await client.post(f"{O}/carts/{cart_id}/acknowledge?currency=EUR", headers=h)
    assert acked.json()["changes"] == []
    await _bump(db, vid, price_minor=3200)
    assert [c["kind"] for c in (await _view(client, h, cart_id, "EUR"))["changes"]] == ["price_up"]


async def test_acknowledge_is_owner_scoped_and_refused_on_a_converted_cart(
    client, db, admin_headers
):
    h = await register(client)
    other = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    assert (await client.post(f"{O}/carts/{cart_id}/acknowledge", headers=other)).status_code == 404
    assert (
        await client.post(f"{O}/carts/{uuid.uuid4()}/acknowledge", headers=h)
    ).status_code == 404
    addr = await _address(client, h)
    assert (await _checkout(client, h, cart_id, address_id=addr)).status_code == 201
    done = await client.post(f"{O}/carts/{cart_id}/acknowledge", headers=h)
    assert done.status_code == 409 and done.json()["error"]["code"] == "cart_converted"


# -- abandoned carts -----------------------------------------------------------------------


async def _age(db, cart_id: str, days: float) -> None:
    await db.execute(
        update(Cart)
        .where(Cart.id == uuid.UUID(cart_id))
        .values(updated_at=datetime.now(UTC) - timedelta(days=days))
    )
    await db.flush()
    db.expire_all()


async def test_the_sweep_marks_only_idle_carts_that_hold_items(client, db, admin_headers):
    from workers.tasks.sync import run_abandon_carts

    _, (vid,) = await _product(client, admin_headers)
    idle, fresh, empty = [await register(client) for _ in range(3)]
    idle_cart = await _cart(client, idle, vid)
    fresh_cart = await _cart(client, fresh, vid)
    empty_cart = (await client.post(f"{O}/carts", headers=empty)).json()["id"]
    await _age(db, idle_cart, 31)
    await _age(db, fresh_cart, 29)
    await _age(db, empty_cart, 90)

    assert await run_abandon_carts(db) == {"abandoned": 1}
    status = {str(c.id): c.status for c in (await db.execute(select(Cart))).scalars()}
    assert status[idle_cart] == CartStatus.ABANDONED
    assert status[fresh_cart] == CartStatus.ACTIVE
    assert status[empty_cart] == CartStatus.ACTIVE
    # The sweep keeps the time the customer last touched the cart.
    kept = await db.get(Cart, uuid.UUID(idle_cart))
    touched = kept.updated_at.replace(tzinfo=kept.updated_at.tzinfo or UTC)
    assert touched < datetime.now(UTC) - timedelta(days=30)
    assert await run_abandon_carts(db) == {"abandoned": 0}


async def test_touching_a_cart_restarts_its_idle_clock(client, db, admin_headers):
    from workers.tasks.sync import run_abandon_carts

    _, (v1, v2) = await _product(client, admin_headers, variants=2)
    h = await register(client)
    cart_id = await _cart(client, h, v1)
    await _age(db, cart_id, 40)
    r = await client.post(
        f"{O}/carts/{cart_id}/items", json={"variant_id": v2, "quantity": 1}, headers=h
    )
    assert r.status_code == 200
    assert await run_abandon_carts(db) == {"abandoned": 0}


async def test_an_abandoned_cart_comes_back_with_its_items(client, db, admin_headers):
    from workers.tasks.sync import run_abandon_carts

    _, (vid,) = await _product(client, admin_headers)
    h = await register(client)
    cart_id = await _cart(client, h, vid, qty=2)
    await _age(db, cart_id, 45)
    assert await run_abandon_carts(db) == {"abandoned": 1}
    assert (await client.get(f"{O}/carts/active", headers=h)).status_code == 404

    back = await client.post(f"{O}/carts", headers=h)
    assert back.status_code == 201
    assert back.json()["id"] == cart_id and back.json()["status"] == "active"
    assert back.json()["items"][0]["quantity"] == 2
    again = await client.post(f"{O}/carts", headers=h)
    assert again.json()["id"] == cart_id
    count = len(list((await db.execute(select(Cart.id))).scalars()))
    assert count == 1


async def test_a_converted_cart_is_never_swept_or_revived(client, db, admin_headers):
    from workers.tasks.sync import run_abandon_carts

    _, (vid,) = await _product(client, admin_headers)
    h = await register(client)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    assert (await _checkout(client, h, cart_id, address_id=addr)).status_code == 201
    await _age(db, cart_id, 90)
    assert await run_abandon_carts(db) == {"abandoned": 0}
    fresh = await client.post(f"{O}/carts", headers=h)
    assert fresh.json()["id"] != cart_id and fresh.json()["items"] == []


async def test_the_abandon_window_is_configurable_and_bounded(monkeypatch):
    import pytest

    from core.config import ConfigError, cart_abandon_days

    assert cart_abandon_days() == 30
    monkeypatch.setenv("CART_ABANDON_DAYS", "7")
    assert cart_abandon_days() == 7
    for bad in ("0", "366", "soon"):
        monkeypatch.setenv("CART_ABANDON_DAYS", bad)
        with pytest.raises(ConfigError):
            cart_abandon_days()


async def test_the_serverless_mirror_is_secret_guarded_and_scheduled(client, monkeypatch):
    import inspect

    from workers import scheduler
    from workers.taskiq_app import broker
    from workers.tasks import sync

    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    assert broker.find_task("sync.abandon_carts") is sync.abandon_carts
    assert (await client.post("/internal/sync/abandon-carts")).status_code == 401
    ok = await client.post(
        "/internal/sync/abandon-carts", headers={"X-Task-Secret": "pull-secret-for-tests"}
    )
    assert ok.status_code == 200 and ok.json() == {"abandoned": 0}
    assert 'sync.abandon_carts.schedule_by_cron(source, "30 4 * * *")' in inspect.getsource(
        scheduler.main
    )
