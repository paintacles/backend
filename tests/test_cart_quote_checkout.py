"""Cart, quote and checkout: one active cart, prices judged by one rule, the preview equals
the order, inline addresses, the price guard, derived currencies and shipping from the provider."""

import uuid

from sqlalchemy import func, select, update

from domains.catalog.models import Variant
from domains.fulfillment.adapters.test_adapter import TestAdapter
from domains.orders.models import Cart, Order
from tests.support import expected_total, map_variant, pay_body, register

O = "/api/v1/orders"
P = "/api/v1/catalog"
ADDR = {
    "first_name": "Ada",
    "last_name": "Obi",
    "line1": "1 Marina Rd",
    "city": "Lagos",
    "country": "NG",
    "postal_code": "100001",
}
RATE = {"reason": "launch rate for the shop", "confirmed": True}


async def _product(client, admin, price=2500, variants=1):
    key = uuid.uuid4().hex[:8]
    r = await client.post(
        f"{P}/products",
        json={
            "slug": f"tee-{key}",
            "title": "Tee",
            "variants": [
                {"sku": f"T-{key}-{i}", "title": f"V{i}", "price_minor": price, "position": i}
                for i in range(variants)
            ],
        },
        headers=admin,
    )
    assert r.status_code == 201, r.text[:200]
    pid = r.json()["id"]
    vids = [v["id"] for v in r.json()["variants"]]
    for vid in vids:
        await map_variant(client, admin, vid)
    assert (await client.post(f"{P}/products/{pid}/publish", headers=admin)).status_code == 200
    return pid, vids


async def _set_rate(client, admin, currency, per_usd, step):
    r = await client.put(
        f"/api/v1/admin/currency-rates/{currency}",
        json={"per_usd": per_usd, "round_step_minor": step, **RATE},
        headers=admin,
    )
    assert r.status_code == 200, r.text[:300]


async def _cart(client, h, *vids, qty=1, currency=None):
    cart = (await client.post(f"{O}/carts", headers=h)).json()
    q = f"?currency={currency}" if currency else ""
    for vid in vids:
        r = await client.post(
            f"{O}/carts/{cart['id']}/items{q}", json={"variant_id": vid, "quantity": qty}, headers=h
        )
        assert r.status_code == 200, r.text[:300]
    return cart["id"]


async def _address(client, h, **over):
    r = await client.post("/api/v1/customers/me/addresses", json={**ADDR, **over}, headers=h)
    assert r.status_code == 201, r.text[:300]
    return r.json()["id"]


async def _checkout(client, h, cart_id, **body):
    key = body.pop("key", uuid.uuid4().hex)
    sent = {"cart_id": cart_id, **body}
    if "expected_total_minor" not in sent:
        sent["expected_total_minor"] = await expected_total(client, h, sent)
    return await client.post(f"{O}/checkout", json=sent, headers={**h, "Idempotency-Key": key})


# -- cart ----------------------------------------------------------------------------------


async def test_one_active_cart_per_customer(client, db, admin_headers):
    h = await register(client)
    a = (await client.post(f"{O}/carts", headers=h)).json()
    b = (await client.post(f"{O}/carts", headers=h)).json()
    assert a["id"] == b["id"]
    assert (await db.scalar(select(func.count()).select_from(Cart))) == 1
    got = await client.get(f"{O}/carts/active", headers=h)
    assert got.status_code == 200 and got.json()["id"] == a["id"]
    assert (await client.get(f"{O}/carts/{a['id']}", headers=h)).status_code == 200
    other = await register(client)
    assert (await client.get(f"{O}/carts/{a['id']}", headers=other)).status_code == 404
    assert (await client.get(f"{O}/carts/active", headers=other)).status_code == 404


async def test_edit_remove_and_see_why_a_line_is_unavailable(client, db, admin_headers):
    h = await register(client)
    _, (v1, v2) = await _product(client, admin_headers, variants=2)
    cart_id = await _cart(client, h, v1, v2)
    cart = (await client.get(f"{O}/carts/{cart_id}", headers=h)).json()
    item = next(i for i in cart["items"] if i["variant_id"] == v1)
    assert item["unit_minor"] == 2500 and item["line_total_minor"] == 2500 and item["available"]
    assert cart["subtotal_minor"] == 5000 and not cart["has_unavailable"]

    patched = await client.patch(
        f"{O}/carts/{cart_id}/items/{item['id']}", json={"quantity": 3}, headers=h
    )
    assert patched.status_code == 200
    assert (
        next(i for i in patched.json()["items"] if i["id"] == item["id"])["line_total_minor"]
        == 7500
    )

    await db.execute(
        update(Variant)
        .where(Variant.id == uuid.UUID(v2))
        .values(attributes={"provider_available": False, "listed": True})
    )
    cart = (await client.get(f"{O}/carts/{cart_id}", headers=h)).json()
    gone = next(i for i in cart["items"] if i["variant_id"] == v2)
    assert gone["available"] is False and gone["unavailable_reason"] == "out_of_stock"
    assert cart["has_unavailable"] and cart["subtotal_minor"] == 7500

    add = await client.post(
        f"{O}/carts/{cart_id}/items", json={"variant_id": v2, "quantity": 1}, headers=h
    )
    assert add.status_code == 409
    assert add.json()["error"]["code"] == "variant_unavailable"
    assert add.json()["error"]["meta"]["reason"] == "out_of_stock"

    more = await client.patch(
        f"{O}/carts/{cart_id}/items/{gone['id']}", json={"quantity": 5}, headers=h
    )
    assert more.status_code == 409  # cannot buy more of what is not sellable

    removed = await client.delete(f"{O}/carts/{cart_id}/items/{gone['id']}", headers=h)
    assert removed.status_code == 200 and len(removed.json()["items"]) == 1
    again = await client.delete(f"{O}/carts/{cart_id}/items/{gone['id']}", headers=h)
    assert again.status_code == 404 and again.json()["error"]["code"] == "cart_item_not_found"


async def test_checkout_refuses_an_unavailable_line_and_keeps_the_cart(client, db, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    await db.execute(
        update(Variant).where(Variant.id == uuid.UUID(vid)).values(attributes={"listed": False})
    )
    r = await _checkout(client, h, cart_id, address_id=addr)
    assert r.status_code == 409 and r.json()["error"]["meta"]["reason"] == "not_listed"
    cart = (await client.get(f"{O}/carts/{cart_id}", headers=h)).json()
    assert cart["status"] == "active"
    assert (await db.scalar(select(func.count()).select_from(Order))) == 0


# -- quote ---------------------------------------------------------------------------------


async def test_quote_equals_the_order_and_writes_nothing(client, db, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid, qty=2)
    addr = await _address(client, h)

    quote = await client.post(
        f"{O}/quote", json={"cart_id": cart_id, "address_id": addr}, headers=h
    )
    assert quote.status_code == 200, quote.text[:300]
    q = quote.json()
    assert (await db.scalar(select(func.count()).select_from(Order))) == 0
    assert q["subtotal_minor"] == 5000 and q["shipping_minor"] == 600  # 500 plus 20 percent
    assert q["shipping_label"] == "Standard shipping to NG" and q["hold_minutes"] == 0
    assert q["tax_minor"] == round(5000 * 0.075) and q["unavailable"] == []
    for internal in ("provider", "provider_rationale", "shipping_quote", "markup"):
        assert internal not in quote.text

    order = await _checkout(client, h, cart_id, address_id=addr)
    assert order.status_code == 201
    assert order.json()["total_minor"] == q["total_minor"]
    assert order.json()["provider"] is None
    for internal in ("provider_rationale", "shipping_quote"):
        assert internal not in order.text
    stored = (await db.execute(select(Order))).scalar_one()
    assert stored.price_breakdown["shipping_quote"]["source"] == "recent"  # the quote just before
    assert stored.price_breakdown["shipping_quote"]["markup_percent"] == "20"


async def test_quote_by_destination_and_with_unavailable_lines(client, db, admin_headers):
    h = await register(client)
    _, (v1, v2) = await _product(client, admin_headers, variants=2)
    cart_id = await _cart(client, h, v1, v2)
    await db.execute(
        update(Variant)
        .where(Variant.id == uuid.UUID(v2))
        .values(attributes={"provider_enabled": False})
    )
    r = await client.post(
        f"{O}/quote",
        json={"cart_id": cart_id, "destination": {"country": "us", "postal_code": "90210"}},
        headers=h,
    )
    assert r.status_code == 200
    q = r.json()
    assert q["subtotal_minor"] == 2500 and len(q["lines"]) == 1
    assert q["unavailable"] == [{"variant_id": v2, "reason": "retired"}]
    bad = await client.post(
        f"{O}/quote", json={"cart_id": cart_id, "destination": {"country": "ZZ"}}, headers=h
    )
    assert bad.status_code == 422
    both = await client.post(
        f"{O}/quote",
        json={
            "cart_id": cart_id,
            "address_id": str(uuid.uuid4()),
            "destination": {"country": "US"},
        },
        headers=h,
    )
    assert both.status_code == 422


async def test_expected_total_is_a_guard_not_an_input(client, db, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    q = (
        await client.post(f"{O}/quote", json={"cart_id": cart_id, "address_id": addr}, headers=h)
    ).json()
    stale = await _checkout(
        client, h, cart_id, address_id=addr, expected_total_minor=q["total_minor"] - 1
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "price_changed"
    meta = stale.json()["error"]["meta"]
    assert (meta["total_minor"], meta["currency"]) == (q["total_minor"], "USD")
    assert meta["quote"]["total_minor"] == q["total_minor"]
    assert (await db.scalar(select(func.count()).select_from(Order))) == 0
    assert (await client.get(f"{O}/carts/{cart_id}", headers=h)).json()["status"] == "active"
    ok = await _checkout(client, h, cart_id, address_id=addr, expected_total_minor=q["total_minor"])
    assert ok.status_code == 201 and ok.json()["total_minor"] == q["total_minor"]


# -- destination at checkout ---------------------------------------------------------------


async def test_inline_address_phone_is_encrypted_in_the_snapshot_and_returned_to_the_owner(
    client, db, admin_headers
):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    r = await _checkout(
        client,
        h,
        cart_id,
        shipping_address={**ADDR, "country": "GB", "postal_code": "SW1A 1AA", "city": "London"},
        save_address=True,
    )
    assert r.status_code == 201, r.text[:300]
    assert r.json()["shipping_address"]["phone"] == "+14155550100"  # the account phone
    assert "phone_enc" not in r.text
    stored = (await db.execute(select(Order))).scalar_one()
    assert stored.shipping_address["phone_enc"].startswith("v1:")
    assert "phone" not in stored.shipping_address
    addresses = (await client.get("/api/v1/customers/me/addresses", headers=h)).json()["items"]
    assert len(addresses) == 1 and addresses[0]["country"] == "GB"


async def test_checkout_needs_exactly_one_destination(client, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    none = await _checkout(client, h, cart_id)
    both = await _checkout(client, h, cart_id, address_id=addr, shipping_address=ADDR)
    save = await _checkout(client, h, cart_id, address_id=addr, save_address=True)
    assert none.status_code == both.status_code == save.status_code == 422
    bad = await _checkout(client, h, cart_id, shipping_address={**ADDR, "postal_code": "12"})
    assert bad.status_code == 422


async def test_checkout_stays_idempotent(client, db, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    a = await _checkout(client, h, cart_id, address_id=addr, key="same-key")
    b = await _checkout(client, h, cart_id, address_id=addr, key="same-key")
    assert a.status_code == b.status_code == 201 and a.json()["id"] == b.json()["id"]
    assert (await db.scalar(select(func.count()).select_from(Order))) == 1


# -- currencies ----------------------------------------------------------------------------


async def test_derived_currency_end_to_end(client, db, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers, price=1999)
    await _set_rate(client, admin_headers, "EUR", "0.92", 50)
    await _set_rate(client, admin_headers, "NGN", "1500", 10000)
    addr = await _address(client, h)

    # the storefront shows the same derived price the cart and the order use
    sf = await client.get(f"{P}/products?currency=NGN")
    v = sf.json()["items"][0]["variants"][0]
    assert (
        v["price_minor"] == 3_000_000
        and v["available"]
        and sf.json()["items"][0]["currency"] == "NGN"
    )

    cart_id = await _cart(client, h, vid, qty=2, currency="EUR")
    cart = (await client.get(f"{O}/carts/{cart_id}?currency=EUR", headers=h)).json()
    assert cart["items"][0]["unit_minor"] == 1850 and cart["subtotal_minor"] == 3700

    await client.patch(
        "/api/v1/customers/me/preferences", json={"preferred_currency": "NGN"}, headers=h
    )
    order = await _checkout(client, h, cart_id, address_id=addr)  # no currency: the preference
    assert order.status_code == 201, order.text[:300]
    o = order.json()
    assert o["currency"] == "NGN" and o["items"][0]["unit_minor"] == 3_000_000
    assert o["price_breakdown"]["fx"]["per_usd"] == "1500.00000000"
    assert o["price_breakdown"]["subtotal_minor"] == 6_000_000
    assert o["total_minor"] == (
        o["price_breakdown"]["subtotal_minor"]
        + o["price_breakdown"]["shipping_minor"]
        + o["price_breakdown"]["tax_minor"]
    )

    paid = await client.post(f"/api/v1/payments/orders/{o['id']}/pay", json=pay_body(), headers=h)
    assert paid.status_code == 201 and paid.json()["currency"] == "NGN"
    assert paid.json()["amount_minor"] == o["total_minor"]
    invoice = await client.get(f"/api/v1/billing/orders/{o['id']}/invoice", headers=h)
    assert invoice.status_code == 200 and invoice.json()["currency"] == "NGN"
    assert invoice.json()["total_minor"] == o["total_minor"]


async def test_currency_without_a_fresh_rate_is_unavailable_everywhere(client, db, admin_headers):
    from datetime import UTC, datetime, timedelta

    from domains.catalog.models import CurrencyRate

    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)

    r = await _checkout(client, h, cart_id, address_id=addr, currency="GBP")
    assert r.status_code == 409 and r.json()["error"]["code"] == "currency_unavailable"
    sf = (await client.get(f"{P}/products?currency=GBP")).json()["items"][0]
    assert sf["available"] is False
    assert sf["variants"][0]["unavailable_reason"] == "currency_unavailable"
    add = await client.post(
        f"{O}/carts/{cart_id}/items?currency=GBP",
        json={"variant_id": vid, "quantity": 1},
        headers=h,
    )
    assert add.status_code == 409 and add.json()["error"]["code"] == "currency_unavailable"

    await _set_rate(client, admin_headers, "GBP", "0.79", 50)
    ok = await client.post(
        f"{O}/quote", json={"cart_id": cart_id, "address_id": addr, "currency": "GBP"}, headers=h
    )
    assert ok.status_code == 200 and ok.json()["currency"] == "GBP"

    await db.execute(
        update(CurrencyRate)
        .where(CurrencyRate.currency == "GBP")
        .values(updated_at=datetime.now(UTC) - timedelta(hours=73))
    )
    stale = await _checkout(client, h, cart_id, address_id=addr, currency="GBP")
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "currency_unavailable"

    jpy = await _checkout(client, h, cart_id, address_id=addr, currency="JPY")
    assert jpy.status_code == 422 and jpy.json()["error"]["code"] == "unsupported_currency"


# -- shipping ------------------------------------------------------------------------------


async def test_shipping_markup_follows_the_setting(client, admin_headers, monkeypatch):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    TestAdapter.quote_minor = 501

    async def ship():
        TestAdapter.quote_calls = 0
        from domains.fulfillment import shipping

        shipping.clear_cache()
        r = await client.post(
            f"{O}/quote", json={"cart_id": cart_id, "address_id": addr}, headers=h
        )
        return r.json()["shipping_minor"]

    assert await ship() == 602  # 501 plus 20 percent, rounded up
    monkeypatch.setenv("SHIPPING_MARKUP_PERCENT", "0")
    assert await ship() == 501
    monkeypatch.setenv("SHIPPING_MARKUP_PERCENT", "12.5")
    assert await ship() == 564


async def test_unpriceable_shipping_is_a_retryable_error_not_a_guess(client, db, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    TestAdapter.quote_unreachable = True  # no saved rates exist either
    quote = await client.post(
        f"{O}/quote", json={"cart_id": cart_id, "address_id": addr}, headers=h
    )
    assert quote.status_code == 503 and quote.json()["error"]["code"] == "shipping_unavailable"
    r = await _checkout(client, h, cart_id, address_id=addr)
    assert r.status_code == 503
    assert (await db.scalar(select(func.count()).select_from(Order))) == 0
    assert (await client.get(f"{O}/carts/{cart_id}", headers=h)).json()["status"] == "active"


async def test_a_destination_the_provider_refuses_is_final(client, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    TestAdapter.quote_rejects = {"NG"}
    r = await _checkout(client, h, cart_id, shipping_address=ADDR)
    assert r.status_code == 422 and r.json()["error"]["code"] == "destination_not_served"
    assert r.json()["error"]["field"] == "shipping_address.country"


async def test_the_live_answer_is_remembered_so_preview_and_checkout_agree(client, admin_headers):
    h = await register(client)
    _, (vid,) = await _product(client, admin_headers)
    cart_id = await _cart(client, h, vid)
    addr = await _address(client, h)
    q1 = await client.post(f"{O}/quote", json={"cart_id": cart_id, "address_id": addr}, headers=h)
    TestAdapter.quote_minor = 900  # Printify "changes its price" a moment later
    q2 = await client.post(f"{O}/quote", json={"cart_id": cart_id, "address_id": addr}, headers=h)
    assert q1.json()["shipping_minor"] == q2.json()["shipping_minor"] == 600
    assert TestAdapter.quote_calls == 1
    ok = await _checkout(
        client, h, cart_id, address_id=addr, expected_total_minor=q1.json()["total_minor"]
    )
    assert ok.status_code == 201 and TestAdapter.quote_calls == 1
