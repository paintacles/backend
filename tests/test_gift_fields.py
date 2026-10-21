"""Gift details: kept on the cart line of one product, copied onto the same order line, never
priced, cleaned, throttled, visible to the order's own customer and staff only, with the
recipient's email masked, encrypted and not kept past its use."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text

from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.adapters.test_adapter import TestAdapter
from domains.fulfillment.models import Fulfillment
from domains.orders import repository
from domains.orders import service as orders_service
from domains.orders.models import CartItem, Order, OrderItem
from shared.text import clean_text
from tests.support import make_order, map_variant, register
from tests.test_cart_quote_checkout import _product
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
MASKED = "t***@example.com"
NOTHING = {"is_gift": False, "message": None, "recipient_name": None, "recipient_email": None}
NOTICE = "Everything in this cart ships together to one address, gift included."


async def _put(client, h, ref, body):
    cart_id, item_id = ref
    return await client.put(f"{O}/carts/{cart_id}/items/{item_id}/gift", json=body, headers=h)


def _gift(cart_json, index=0):
    return cart_json["items"][index]["gift"]


async def _line(client, h, admin, n=1):
    """(cart id, item id) for a cart holding one line; with n > 1, a list of n of them."""
    cart = (await client.post(f"{O}/carts", headers=h)).json()
    refs = []
    for _ in range(n):
        _, (variant,) = await _product(client, admin)
        r = await client.post(
            f"{O}/carts/{cart['id']}/items", json={"variant_id": variant, "quantity": 1}, headers=h
        )
        assert r.status_code == 200, r.text[:200]
        refs.append((cart["id"], r.json()["items"][-1]["id"]))
    return refs[0] if n == 1 else refs


# -- cleaning ------------------------------------------------------------------------------


def test_clean_text_removes_control_and_bidi_characters_but_keeps_emoji_sequences():
    assert clean_text("a\x00b\x1b[31mc\u202ed\u200be") == "ab[31mcde"
    assert clean_text("  two   spaces\r\nnext  ") == "two spaces next"
    assert clean_text("one\n\n\n\ntwo\n  three", multiline=True) == "one\n\ntwo\nthree"
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
    assert clean_text(f"love {family}") == f"love {family}"


async def test_the_message_is_cleaned_then_measured(client, admin_headers):
    h = await register(client)
    ref = await _line(client, h, admin_headers)
    r = await _put(client, h, ref, {"is_gift": True, "message": "Hi\u202e\x00 there"})
    assert r.status_code == 200
    assert _gift(r.json())["message"] == "Hi there"

    # 200 real characters padded with ones that are removed: fits once cleaned
    r = await _put(client, h, ref, {"is_gift": True, "message": "x" * 200 + "\u200b" * 50})
    assert r.status_code == 200 and len(_gift(r.json())["message"]) == 200
    r = await _put(client, h, ref, {"is_gift": True, "message": "x" * 201})
    assert r.status_code == 422


async def test_the_recipient_email_is_optional_normalised_and_checked(client, admin_headers):
    h = await register(client)
    ref = await _line(client, h, admin_headers)
    r = await _put(client, h, ref, {"is_gift": True, "message": "Hello"})
    assert r.status_code == 200 and _gift(r.json())["recipient_email"] is None
    r = await _put(client, h, ref, {"is_gift": True, "recipient_email": "  Tolu@Example.COM "})
    assert _gift(r.json())["recipient_email"] == "tolu@example.com"
    r = await _put(client, h, ref, {"is_gift": True, "recipient_email": ""})
    assert r.status_code == 200 and _gift(r.json())["recipient_email"] is None
    for bad in ("not-an-email", "a@b", "a b@c.de", "x@y.zz\r\nBcc: z@z.zz"):
        r = await _put(client, h, ref, {"is_gift": True, "recipient_email": bad})
        assert r.status_code == 422, bad


async def test_turning_gifting_off_clears_everything_and_stray_details_are_refused(
    client, admin_headers
):
    h = await register(client)
    ref = await _line(client, h, admin_headers)
    await _put(client, h, ref, GIFT)
    r = await _put(client, h, ref, {"is_gift": False})
    assert _gift(r.json()) == NOTHING and r.json()["has_gift"] is False
    r = await _put(client, h, ref, {"is_gift": False, "message": "left over"})
    assert r.status_code == 422


# -- one message per product ---------------------------------------------------------------


async def test_each_product_carries_its_own_message_and_the_cart_says_it_ships_together(
    client, admin_headers
):
    h = await register(client)
    first, second = await _line(client, h, admin_headers, n=2)
    plain = (await client.get(f"{O}/carts/{first[0]}", headers=h)).json()
    assert plain["has_gift"] is False and plain["gift_notice"] is None

    await _put(client, h, first, {"is_gift": True, "message": "For Tolu"})
    cart = (await _put(client, h, second, {"is_gift": True, "message": "For Ife"})).json()
    assert [_gift(cart, i)["message"] for i in (0, 1)] == ["For Tolu", "For Ife"]
    assert cart["has_gift"] is True and cart["gift_notice"] == NOTICE

    cart = (await _put(client, h, first, {"is_gift": False})).json()
    assert _gift(cart, 0) == NOTHING and _gift(cart, 1)["message"] == "For Ife"
    assert cart["has_gift"] is True


async def test_the_order_lines_keep_the_gift_of_their_own_product(client, admin_headers):
    h = await register(client)
    first, _second = await _line(client, h, admin_headers, n=2)
    await _put(client, h, first, {"is_gift": True, "message": "For Tolu"})
    ra = await client.post(
        "/api/v1/customers/me/addresses",
        json={
            "first_name": "A",
            "last_name": "B",
            "line1": "1 Rd",
            "city": "Accra",
            "postal_code": "1",
            "country": "GH",
        },
        headers=h,
    )
    body = {"cart_id": first[0], "address_id": ra.json()["id"]}
    quote = await client.post(f"{O}/quote", json=body, headers=h)
    body["expected_total_minor"] = quote.json()["total_minor"]
    r = await client.post(f"{O}/checkout", json=body, headers={**h, "Idempotency-Key": "k1"})
    assert r.status_code == 201, r.text[:300]
    order = r.json()
    assert order["is_gift"] is True
    by_message = {i["gift"]["message"]: i for i in order["items"]}
    assert set(by_message) == {"For Tolu", None}
    assert by_message["For Tolu"]["gift"]["is_gift"] is True
    assert by_message[None]["gift"] == NOTHING
    assert by_message["For Tolu"]["variant_id"] != by_message[None]["variant_id"]


# -- ownership and limits ------------------------------------------------------------------


async def test_only_the_cart_owner_can_set_or_read_the_gift(client, admin_headers):
    owner, other = await register(client), await register(client)
    ref = await _line(client, owner, admin_headers)
    assert (await _put(client, other, ref, GIFT)).status_code == 404
    assert (await _put(client, {}, ref, GIFT)).status_code == 401
    missing = (ref[0], "00000000-0000-0000-0000-000000000001")
    assert (await _put(client, owner, missing, GIFT)).status_code == 404
    await _put(client, owner, ref, GIFT)
    assert (await client.get(f"{O}/carts/{ref[0]}", headers=other)).status_code == 404
    assert _gift((await client.get(f"{O}/carts/{ref[0]}", headers=owner)).json())["is_gift"]


async def test_the_gift_route_is_throttled_per_customer(client, admin_headers, rate_limits_on):
    h = await register(client)
    ref = await _line(client, h, admin_headers)
    codes = [(await _put(client, h, ref, GIFT)).status_code for _ in range(22)]
    assert codes[:20] == [200] * 20 and codes[20:] == [429, 429]
    other = await register(client)
    other_ref = await _line(client, other, admin_headers)
    assert (await _put(client, other, other_ref, GIFT)).status_code == 200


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
    assert plain["is_gift"] is False and plain["items"][0]["gift"] == NOTHING

    assert gifted["is_gift"] is True
    assert gifted["items"][0]["gift"] == {
        "is_gift": True,
        "message": "Happy birthday, Tolu!",
        "recipient_name": "Tolu",
        "recipient_email": MASKED,
    }
    line = (
        await db.execute(select(OrderItem).where(OrderItem.order_id == UUID(gifted["id"])))
    ).scalar_one()
    assert line.gift_recipient_email == "tolu@example.com"
    stored = (
        await db.execute(
            text("SELECT gift_recipient_email FROM order_items WHERE id = :i"),
            {"i": line.id.hex},
        )
    ).scalar_one()
    assert "tolu" not in stored and stored.startswith("v1:"), "encrypted at rest"

    cart_line = (
        await db.execute(select(CartItem).where(CartItem.variant_id == line.variant_id))
    ).scalar_one()
    assert cart_line.gift_message == "Happy birthday, Tolu!"
    assert cart_line.gift_recipient_email is None, "the order holds the only copy of the email"


async def test_a_gift_without_a_recipient_email_has_none(client, admin_headers):
    h = await register(client)
    order = await make_order(
        client,
        h,
        admin_headers,
        gift={"is_gift": True, "message": "For you", "recipient_name": "Z"},
    )
    assert order["items"][0]["gift"]["recipient_email"] is None


async def test_the_order_is_readable_by_its_customer_and_staff_only(client, admin_headers):
    owner, other = await register(client), await register(client)
    order = await make_order(client, owner, admin_headers, gift=GIFT)
    url = f"{O}/{order['id']}"
    got = (await client.get(url, headers=owner)).json()
    assert got["items"][0]["gift"]["message"] == GIFT["message"]
    assert (await client.get(url, headers=other)).status_code == 404
    assert (await client.get(url)).status_code == 401
    assert (await client.get(O, headers=other)).json()["items"] == []

    detail = (await client.get(f"{AD}/orders/{order['id']}", headers=admin_headers)).json()
    assert detail["is_gift"] is True
    assert detail["items"][0]["gift"] == order["items"][0]["gift"]
    assert detail["items"][0]["gift"]["recipient_email"] == MASKED
    assert (await client.get(f"{AD}/orders/{order['id']}", headers=owner)).status_code in (401, 403)


async def test_admin_lists_show_the_flag_and_nothing_else_of_the_gift(client, admin_headers):
    h = await register(client)
    await make_order(client, h, admin_headers, gift=GIFT)
    (row,) = (await client.get(f"{AD}/orders", headers=admin_headers)).json()["items"]
    assert row["is_gift"] is True
    assert "tolu" not in str(row).lower() and "birthday" not in str(row).lower()


# -- the recipient's email is not kept past its use ----------------------------------------


async def _lines(db, order_id):
    return (
        (await db.execute(select(OrderItem).where(OrderItem.order_id == UUID(order_id))))
        .scalars()
        .all()
    )


async def test_cancelling_an_order_drops_the_recipient_email(client, db, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers, gift=GIFT)
    r = await client.post(f"{O}/{order['id']}/cancel", headers=h)
    assert r.status_code == 200, r.text[:200]
    (line,) = await _lines(db, order["id"])
    await db.refresh(line)
    assert line.gift_recipient_email is None
    assert line.gift_message == GIFT["message"], "only the email is personal data of a third party"


async def test_forget_recipient_email_can_target_one_line_and_is_idempotent(
    client, db, admin_headers
):
    h = await register(client)
    order = await make_order(client, h, admin_headers, gift=GIFT)
    (line,) = await _lines(db, order["id"])
    stranger = UUID("00000000-0000-0000-0000-000000000009")
    await orders_service.forget_recipient_email(db, UUID(order["id"]), stranger)
    await db.refresh(line)
    assert line.gift_recipient_email == "tolu@example.com"
    await orders_service.forget_recipient_email(db, UUID(order["id"]), line.id)
    await orders_service.forget_recipient_email(db, UUID(order["id"]))
    await db.refresh(line)
    assert line.gift_recipient_email is None


async def test_an_abandoned_cart_drops_the_recipient_email_but_keeps_the_message(
    client, db, admin_headers
):
    h = await register(client)
    ref = await _line(client, h, admin_headers)
    await _put(client, h, ref, GIFT)
    await repository.mark_carts_abandoned(db, datetime.now(UTC) + timedelta(days=1))
    cart_line = (
        await db.execute(select(CartItem).where(CartItem.cart_id == UUID(ref[0])))
    ).scalar_one()
    await db.refresh(cart_line)
    assert cart_line.gift_recipient_email is None
    assert cart_line.gift_message == GIFT["message"]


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
    await fulfillment_service.route(
        db, UUID(order["id"]), "system:auto-release", now=datetime.now(UTC) + timedelta(hours=2)
    )
    assert sent, "the order reached the adapter"
    stored = (await db.execute(select(Fulfillment.raw))).scalars().all()
    blob = (repr(sent) + repr(stored)).lower()
    for secret in ("tolu", "happy birthday", "example.com", "is_gift", "gift"):
        assert secret not in blob, secret
