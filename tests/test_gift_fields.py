"""Gift details: kept on the cart, copied onto the order, never priced, cleaned, throttled,
visible to the order's own customer and staff only, with the recipient's email masked,
encrypted and not kept past its use."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text

from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.adapters.test_adapter import TestAdapter
from domains.fulfillment.models import Fulfillment
from domains.orders import service as orders_service
from domains.orders.models import Cart, Order
from shared.text import clean_text
from tests.support import make_order, map_variant, register
from tests.test_order_hold import _stocked
from tests.test_payments_async import _pay

O = "/api/v1/orders"
AD = "/api/v1/admin"
GIFT = {
    "is_gift": True,
    "message": "Happy birthday, Tolu!",
    "recipient_name": "Tolu",
    "recipient_email": "Tolu@Example.com",
}


async def _put(client, h, cart_id, body):
    return await client.put(f"{O}/carts/{cart_id}/gift", json=body, headers=h)


async def _cart_id(client, h):
    return (await client.post(f"{O}/carts", headers=h)).json()["id"]


# -- cleaning ------------------------------------------------------------------------------


def test_clean_text_removes_control_and_bidi_characters_but_keeps_emoji_sequences():
    assert clean_text("a\x00b\x1b[31mc\u202ed\u200be") == "ab[31mcde"
    assert clean_text("  two   spaces\r\nnext  ") == "two spaces next"
    assert clean_text("one\n\n\n\ntwo\n  three", multiline=True) == "one\n\ntwo\nthree"
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
    assert clean_text(f"love {family}") == f"love {family}"


def test_clean_text_keeps_words_apart_where_whitespace_was_pasted():
    assert clean_text("Happy\tBirthday Mum") == "Happy Birthday Mum"
    assert clean_text("Happy Birthday\x85Mum\x0bx\x0cy") == "Happy Birthday Mum x y"
    assert clean_text("Dear Mum, love\tTolu", multiline=True) == "Dear Mum,\nlove Tolu"


def test_clean_text_keeps_a_subdivision_flag_but_no_other_tag_characters():
    scotland = "\U0001f3f4\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f"
    assert clean_text(f"Go {scotland}!") == f"Go {scotland}!"
    hidden = "".join(chr(0xE0000 + ord(c)) for c in "secret") + "\U000e007f"
    assert clean_text(f"hi{hidden}") == "hi"
    smuggled = "".join(chr(0xE0000 + ord(c)) for c in "send the code") + "\U000e007f"
    assert clean_text(f"\U0001f3f4{smuggled}") == "\U0001f3f4"  # too long to be a flag


async def test_the_message_is_cleaned_then_measured(client):
    h = await register(client)
    cart = await _cart_id(client, h)
    hidden = "Hi\u202e\x00 there"
    r = await _put(client, h, cart, {"is_gift": True, "message": hidden})
    assert r.status_code == 200
    assert r.json()["gift"]["message"] == "Hi there"

    # 200 real characters padded with ones that are removed: fits once cleaned
    r = await _put(client, h, cart, {"is_gift": True, "message": "x" * 200 + "\u200b" * 50})
    assert r.status_code == 200 and len(r.json()["gift"]["message"]) == 200
    r = await _put(client, h, cart, {"is_gift": True, "message": "x" * 201})
    assert r.status_code == 422


async def test_the_recipient_email_is_optional_normalised_and_checked(client):
    h = await register(client)
    cart = await _cart_id(client, h)
    r = await _put(client, h, cart, {"is_gift": True, "message": "Hello"})
    assert r.status_code == 200 and r.json()["gift"]["recipient_email"] is None
    r = await _put(client, h, cart, {"is_gift": True, "recipient_email": "  Tolu@Example.COM "})
    assert r.json()["gift"]["recipient_email"] == "tolu@example.com"
    r = await _put(client, h, cart, {"is_gift": True, "recipient_email": ""})
    assert r.status_code == 200 and r.json()["gift"]["recipient_email"] is None
    for bad in ("not-an-email", "a@b", "a b@c.de", "x@y.zz\r\nBcc: z@z.zz"):
        r = await _put(client, h, cart, {"is_gift": True, "recipient_email": bad})
        assert r.status_code == 422, bad


async def test_a_gift_cart_carries_a_notice_that_the_whole_cart_is_the_gift(client):
    h = await register(client)
    cart = await _cart_id(client, h)
    plain = (await client.get(f"{O}/carts/{cart}", headers=h)).json()
    assert plain["gift_notice"] is None
    r = await _put(client, h, cart, {"is_gift": True, "message": "Hello"})
    assert (
        r.json()["gift_notice"]
        == "Everything in this cart is sent together as one gift, to one address."
    )
    r = await _put(client, h, cart, {"is_gift": False})
    assert r.json()["gift_notice"] is None


async def test_turning_gifting_off_clears_everything_and_stray_details_are_refused(client):
    h = await register(client)
    cart = await _cart_id(client, h)
    await _put(client, h, cart, GIFT)
    r = await _put(client, h, cart, {"is_gift": False})
    assert r.json()["gift"] == {
        "is_gift": False,
        "message": None,
        "recipient_name": None,
        "recipient_email": None,
    }
    r = await _put(client, h, cart, {"is_gift": False, "message": "left over"})
    assert r.status_code == 422


# -- ownership and limits ------------------------------------------------------------------


async def test_only_the_cart_owner_can_set_or_read_the_gift(client):
    owner, other = await register(client), await register(client)
    cart = await _cart_id(client, owner)
    assert (await _put(client, other, cart, GIFT)).status_code == 404
    assert (await _put(client, {}, cart, GIFT)).status_code == 401
    await _put(client, owner, cart, GIFT)
    assert (await client.get(f"{O}/carts/{cart}", headers=other)).status_code == 404
    assert (await client.get(f"{O}/carts/{cart}", headers=owner)).json()["gift"]["is_gift"]


async def test_the_gift_route_is_throttled_per_customer(client, rate_limits_on):
    h = await register(client)
    cart = await _cart_id(client, h)
    codes = [(await _put(client, h, cart, GIFT)).status_code for _ in range(22)]
    assert codes[:20] == [200] * 20 and codes[20:] == [429, 429]
    other = await register(client)
    assert (await _put(client, other, await _cart_id(client, other), GIFT)).status_code == 200


# -- order copy, price, visibility ---------------------------------------------------------


async def test_checkout_copies_the_gift_to_the_order_and_never_changes_the_price(
    client, db, admin_headers
):
    plain_h, gift_h = await register(client), await register(client)
    plain = await make_order(client, plain_h, admin_headers)
    gifted = await make_order(client, gift_h, admin_headers, gift=GIFT)
    assert gifted["total_minor"] == plain["total_minor"]
    strip = lambda b: {k: v for k, v in b.items() if k != "lines"}  # SKUs differ
    assert strip(gifted["price_breakdown"]) == strip(plain["price_breakdown"])
    assert plain["gift"]["is_gift"] is False

    assert gifted["gift"] == {
        "is_gift": True,
        "message": "Happy birthday, Tolu!",
        "recipient_name": "Tolu",
        "recipient_email": "t***@example.com",
    }
    row = (await db.execute(select(Order).where(Order.id == UUID(gifted["id"])))).scalar_one()
    assert row.gift_recipient_email == "tolu@example.com"
    stored = (
        await db.execute(
            text("SELECT gift_recipient_email FROM orders WHERE id = :i"),
            {"i": UUID(gifted["id"]).hex},
        )
    ).scalar_one()
    assert "tolu" not in stored and stored.startswith("v1:"), "encrypted at rest"

    cart = (await db.execute(select(Cart).where(Cart.customer_id == row.customer_id))).scalar_one()
    assert cart.is_gift and cart.gift_message == "Happy birthday, Tolu!"
    assert cart.gift_recipient_email is None, "the order holds the only copy of the email"


async def test_a_gift_without_a_recipient_email_has_none(client, admin_headers):
    h = await register(client)
    order = await make_order(
        client,
        h,
        admin_headers,
        gift={"is_gift": True, "message": "For you", "recipient_name": "Z"},
    )
    assert order["gift"]["recipient_email"] is None


async def test_the_order_is_readable_by_its_customer_and_staff_only(client, admin_headers):
    owner, other = await register(client), await register(client)
    order = await make_order(client, owner, admin_headers, gift=GIFT)
    url = f"{O}/{order['id']}"
    assert (await client.get(url, headers=owner)).json()["gift"]["message"] == GIFT["message"]
    assert (await client.get(url, headers=other)).status_code == 404
    assert (await client.get(url)).status_code == 401
    listed = (await client.get(O, headers=other)).json()["items"]
    assert listed == []

    detail = (await client.get(f"{AD}/orders/{order['id']}", headers=admin_headers)).json()
    assert detail["gift"] == order["gift"]
    assert detail["gift"]["recipient_email"] == "t***@example.com"
    # a customer's token is not staff
    assert (await client.get(f"{AD}/orders/{order['id']}", headers=owner)).status_code in (401, 403)


async def test_admin_lists_show_the_flag_and_a_masked_email_only(client, admin_headers):
    h = await register(client)
    await make_order(client, h, admin_headers, gift=GIFT)
    (row,) = (await client.get(f"{AD}/orders", headers=admin_headers)).json()["items"]
    assert row["is_gift"] is True
    assert row["gift_recipient_email"] == "t***@example.com"
    assert "message" not in row and "tolu@example.com" not in str(row).lower()


# -- the recipient's email is not kept past its use ----------------------------------------


async def test_cancelling_an_order_drops_the_recipient_email(client, db, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers, gift=GIFT)
    r = await client.post(f"{O}/{order['id']}/cancel", headers=h)
    assert r.status_code == 200, r.text[:200]
    row = (await db.execute(select(Order).where(Order.id == UUID(order["id"])))).scalar_one()
    assert row.gift_recipient_email is None
    assert row.gift_message == GIFT["message"], "only the email is personal data of a third party"


async def test_an_abandoned_cart_drops_the_whole_gift_and_comes_back_as_no_gift(
    client, db, admin_headers
):
    from datetime import UTC, datetime, timedelta

    from domains.orders import repository
    from tests.test_cart_quote_checkout import _product

    h = await register(client)
    _, (variant,) = await _product(client, admin_headers)
    cart = await _cart_id(client, h)
    await client.post(
        f"{O}/carts/{cart}/items", json={"variant_id": variant, "quantity": 1}, headers=h
    )
    await _put(client, h, cart, GIFT)
    await repository.mark_carts_abandoned(db, datetime.now(UTC) + timedelta(days=1))
    row = (await db.execute(select(Cart).where(Cart.id == UUID(cart)))).scalar_one()
    await db.refresh(row)
    assert row.gift == {
        "is_gift": False,
        "message": None,
        "recipient_name": None,
        "recipient_email": None,
    }
    revived = (await client.post(f"{O}/carts", headers=h)).json()
    assert revived["id"] == cart and revived["status"] == "active"
    assert revived["gift"]["is_gift"] is False and revived["gift_notice"] is None


async def test_an_idle_empty_cart_loses_its_gift_but_stays_active(client, db):
    from domains.orders import repository
    from domains.orders.models import CartStatus

    h = await register(client)
    cart = await _cart_id(client, h)
    assert (await _put(client, h, cart, GIFT)).status_code == 200
    row = (await db.execute(select(Cart).where(Cart.id == UUID(cart)))).scalar_one()
    touched = row.updated_at

    # Still fresh: nothing is dropped.
    await repository.mark_carts_abandoned(db, datetime.now(UTC) - timedelta(days=1))
    await db.refresh(row)
    assert row.is_gift and row.gift_recipient_email == "tolu@example.com"

    # Idle: an empty cart has nothing to come back to, so it is not abandoned, but the
    # stranger's address does not stay on it.
    abandoned = await repository.mark_carts_abandoned(db, datetime.now(UTC) + timedelta(days=1))
    assert abandoned == 0
    await db.refresh(row)
    assert row.status == CartStatus.ACTIVE and row.updated_at == touched
    assert row.gift == {
        "is_gift": False,
        "message": None,
        "recipient_name": None,
        "recipient_email": None,
    }


async def test_deleting_the_account_erases_what_a_gift_says_about_someone_else(
    client, db, admin_headers
):
    from domains.account.service import DEFECT_WINDOW
    from domains.orders.models import GiftRecipientRecord, OrderStatus

    h = await register(client)
    unpaid = await make_order(client, h, admin_headers, gift=GIFT)
    finished = await make_order(client, h, admin_headers, gift=GIFT)
    row = (await db.execute(select(Order).where(Order.id == UUID(finished["id"])))).scalar_one()
    row.status = OrderStatus.FULFILLED  # long ago, so it no longer blocks the deletion
    row.updated_at = datetime.now(UTC) - DEFECT_WINDOW - timedelta(days=1)
    db.add(
        GiftRecipientRecord(
            order_id=row.id,
            recipient_email="tolu@example.com",
            reason="sent",
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
    )
    await db.flush()

    done = await client.post(
        "/api/v1/customers/me/deletion",
        json={"password": "correct-horse-12", "confirm": True},
        headers=h,
    )
    assert done.status_code == 204, done.text[:300]

    db.expire_all()
    for order_id in (unpaid["id"], finished["id"]):
        order = (await db.execute(select(Order).where(Order.id == UUID(order_id)))).scalar_one()
        assert order.is_gift, "that it was a gift is not personal; who it was for is"
        assert order.gift_message is None
        assert order.gift_recipient_name is None
        assert order.gift_recipient_email is None
    unpaid_row = (
        await db.execute(select(Order).where(Order.id == UUID(unpaid["id"])))
    ).scalar_one()
    assert unpaid_row.status == OrderStatus.CANCELLED
    assert (await db.execute(select(GiftRecipientRecord))).scalars().all() == [], (
        "the audit record the cancel wrote, and the one already there, are gone"
    )


async def test_forget_recipient_email_is_idempotent(client, db, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers, gift=GIFT)
    row = (await db.execute(select(Order).where(Order.id == UUID(order["id"])))).scalar_one()
    await orders_service.forget_recipient_email(db, row, "expired")
    await orders_service.forget_recipient_email(db, row, "expired")
    assert row.gift_recipient_email is None


# -- provider payloads ---------------------------------------------------------------------


async def test_nothing_of_the_gift_reaches_the_provider_or_its_stored_copy(
    client, db, admin_headers, scripted, monkeypatch
):
    sent: list[object] = []
    original = TestAdapter.create_order

    async def spy(self, payload):
        sent.append(payload)
        return await original(self, payload)

    monkeypatch.setattr(TestAdapter, "create_order", spy)
    monkeypatch.setenv("ORDER_HOLD_MINUTES", "60")
    h = await register(client)
    order = await make_order(client, h, admin_headers, gift=GIFT)
    for item in order["items"]:
        await map_variant(client, admin_headers, item["variant_id"], provider="printify")
    await _stocked(db, order)
    row = (await db.execute(select(Order).where(Order.id == UUID(order["id"])))).scalar_one()
    row.price_breakdown = {**row.price_breakdown, "provider_rationale": "only printify has it"}
    await db.flush()
    assert (await _pay(client, h, order["id"])).json()["status"] == "confirmed"
    # a gift order is sent by the owner, after its refund hold
    await fulfillment_service.route(
        db, UUID(order["id"]), "admin:owner", now=datetime.now(UTC) + timedelta(hours=2)
    )
    assert sent, "the order reached the adapter"
    blob = (
        repr(sent).lower()
        + repr((await db.execute(select(Fulfillment.raw))).scalars().all()).lower()
    )
    for secret in ("tolu", "happy birthday", "example.com", "is_gift", "gift"):
        assert secret not in blob, secret
