"""Promotions: an admin defines them (and they always end), a customer applies a code to the
cart, the discount reaches quote, order and receipt, and the caps and the cost floor hold."""

import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, update

from domains.catalog.models import Variant
from domains.orders.models import Order, OrderStatus
from domains.promotions.models import Promotion, PromotionGrant, PromotionRedemption
from tests.support import register
from tests.test_cart_quote_checkout import (
    RATE,
    _address,
    _cart,
    _checkout,
    _product,
    _set_rate,
)
from tests.test_catalog_audit import one, rows
from tests.test_payments_async import _pay

A = "/api/v1/admin/promotions"
O = "/api/v1/orders"


def _when(text: str) -> datetime:
    """A time from a response; SQLite hands back no offset, and it is UTC."""
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _iso(days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def _body(**over) -> dict:
    return {
        "name": "Autumn sale",
        "title": "10% off",
        "description": "Ten percent off your order",
        "code": f"SAVE{uuid.uuid4().hex[:6]}".upper(),
        "audience": "public",
        "kind": "percent",
        "percent_bp": 1000,
        "ends_at": _iso(30),
        **over,
    }


async def _create(client, admin, **over):
    return await client.post(A, json=_body(**over), headers=admin)


async def _live(client, admin, **over) -> dict:
    made = await _create(client, admin, **over)
    assert made.status_code == 201, made.text[:300]
    live = await client.post(f"{A}/{made.json()['id']}/activate", headers=admin)
    assert live.status_code == 200, live.text[:300]
    return live.json()


async def _cost(db, vid: str, cost: int | None) -> None:
    variant = await db.get(Variant, UUID(vid))
    attrs = dict(variant.attributes or {})
    if cost is None:
        attrs.pop("cost_minor", None)
    else:
        attrs["cost_minor"] = cost
    variant.attributes = attrs
    await db.flush()


async def _stocked(client, admin, db, price=2500, cost=1000, variants=1):
    pid, vids = await _product(client, admin, price=price, variants=variants)
    for vid in vids:
        await _cost(db, vid, cost)
    return pid, vids


async def _apply(client, h, cart_id, code, currency=None):
    q = f"?currency={currency}" if currency else ""
    return await client.put(f"{O}/carts/{cart_id}/promotion{q}", json={"code": code}, headers=h)


async def _shop(client, admin, db, *, price=2500, cost=1000, qty=1):
    """A customer with a cart holding one costed item and an address."""
    h = await register(client)
    pid, (vid,) = await _stocked(client, admin, db, price=price, cost=cost)
    cart = await _cart(client, h, vid, qty=qty)
    return h, cart, await _address(client, h), pid, vid


# -- the admin defines a promotion ---------------------------------------------------------


async def test_a_promotion_starts_as_a_draft_with_the_code_in_upper_case(client, admin_headers):
    r = await _create(client, admin_headers, code="  spring-10 ")
    assert r.status_code == 201, r.text[:300]
    made = r.json()
    assert made["code"] == "SPRING-10" and made["status"] == "draft" and made["state"] == "draft"
    assert made["per_customer_cap"] == 1 and made["max_window_days"] == 89
    assert made["qualification"] is None


async def test_every_promotion_needs_an_end_date(client, admin_headers):
    body = _body()
    del body["ends_at"]
    r = await client.post(A, json=body, headers=admin_headers)
    assert r.status_code == 422 and r.json()["error"]["field"] == "body.ends_at"
    null = await client.post(A, json=_body(ends_at=None), headers=admin_headers)
    assert null.status_code == 422


@pytest.mark.parametrize(
    ("starts", "ends", "code"),
    [
        (0, 90, "promotion_ttl_too_long"),
        (0, 365, "promotion_ttl_too_long"),
        (10, 100.5, "promotion_ttl_too_long"),  # measured from the start, not from today
        (-10, -1, "promotion_ended"),
    ],
)
async def test_the_window_must_be_under_ninety_days_and_in_the_future(
    client, admin_headers, starts, ends, code
):
    r = await _create(client, admin_headers, starts_at=_iso(starts), ends_at=_iso(ends))
    assert r.status_code == 422, r.text[:300]
    assert r.json()["error"]["code"] == code


async def test_a_window_just_under_ninety_days_is_allowed(client, admin_headers):
    r = await _create(client, admin_headers, starts_at=_iso(0), ends_at=_iso(88.9))
    assert r.status_code == 201, r.text[:300]


async def test_times_need_a_utc_offset(client, admin_headers):
    r = await _create(client, admin_headers, ends_at="2030-01-01T00:00:00")
    assert r.status_code == 422


@pytest.mark.parametrize(
    "over",
    [
        {"kind": "percent", "percent_bp": None},
        {"kind": "percent", "amount_usd_minor": 500},
        {"kind": "fixed_amount", "percent_bp": None},
        {
            "kind": "fixed_amount",
            "percent_bp": None,
            "amount_usd_minor": 500,
            "max_discount_usd_minor": 5,
        },
        {"percent_bp": 10_001},
        {"percent_bp": 0},
        {"scope": "products"},  # names nothing
        {"scope": "order", "scope_ids": [str(uuid.uuid4())]},
        {"code": "ab"},
        {"code": "has space"},
        {"code": None},
        {"audience": "loyalty"},  # not offered yet
        {"total_cap": 0},
        {"per_customer_cap": 0},
        {"name": "   "},
    ],
)
async def test_nonsense_terms_are_refused(client, admin_headers, over):
    r = await client.post(A, json={**_body(), **over}, headers=admin_headers)
    assert r.status_code == 422, r.text[:300]


async def test_a_scope_must_name_things_that_exist(client, admin_headers):
    ghost = str(uuid.uuid4())
    r = await _create(client, admin_headers, scope="products", scope_ids=[ghost])
    assert r.status_code == 422 and r.json()["error"]["code"] == "promotion_scope_unknown"
    assert r.json()["error"]["meta"]["ids"] == [ghost]


async def test_a_code_belongs_to_one_promotion(client, admin_headers):
    first = await _create(client, admin_headers, code="ONLYONE")
    assert first.status_code == 201
    again = await _create(client, admin_headers, code="onlyone")
    assert again.status_code == 409 and again.json()["error"]["code"] == "promotion_code_taken"


async def test_only_an_admin_can_manage_promotions(client, customer_headers):
    assert (await client.post(A, json=_body())).status_code == 401
    assert (await client.post(A, json=_body(), headers=customer_headers)).status_code in (401, 403)
    assert (await client.get(A, headers=customer_headers)).status_code in (401, 403)


async def test_promotions_are_listed_and_read_back(client, admin_headers):
    a = (await _create(client, admin_headers)).json()
    b = await _live(client, admin_headers)
    everything = (await client.get(A, headers=admin_headers)).json()
    assert everything["total"] == 2 and {i["id"] for i in everything["items"]} == {a["id"], b["id"]}
    live = (await client.get(f"{A}?state=active", headers=admin_headers)).json()
    assert [i["id"] for i in live["items"]] == [b["id"]] and live["items"][0]["state"] == "live"
    assert (await client.get(f"{A}/{a['id']}", headers=admin_headers)).json()["id"] == a["id"]
    assert (await client.get(f"{A}/{uuid.uuid4()}", headers=admin_headers)).status_code == 404


async def test_there_is_no_way_to_delete_a_promotion(client, admin_headers):
    made = (await _create(client, admin_headers)).json()
    assert (await client.delete(f"{A}/{made['id']}", headers=admin_headers)).status_code == 405


# -- editing and the lifecycle -------------------------------------------------------------


async def test_a_draft_can_be_changed_freely(client, admin_headers):
    made = (await _create(client, admin_headers)).json()
    r = await client.patch(
        f"{A}/{made['id']}",
        json={"kind": "fixed_amount", "percent_bp": None, "amount_usd_minor": 700, "title": "$7"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text[:300]
    assert (r.json()["kind"], r.json()["amount_usd_minor"], r.json()["percent_bp"]) == (
        "fixed_amount",
        700,
        None,
    )


async def test_an_edit_that_breaks_the_terms_is_refused(client, admin_headers):
    made = (await _create(client, admin_headers)).json()
    r = await client.patch(
        f"{A}/{made['id']}", json={"kind": "fixed_amount"}, headers=admin_headers
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "promotion_terms_invalid"


async def test_once_active_the_deal_is_locked_but_the_wording_and_end_are_not(
    client, admin_headers
):
    live = await _live(client, admin_headers)
    locked = await client.patch(
        f"{A}/{live['id']}", json={"percent_bp": 5000, "code": "NEWCODE"}, headers=admin_headers
    )
    assert locked.status_code == 409 and locked.json()["error"]["code"] == "promotion_locked"
    assert locked.json()["error"]["meta"]["fields"] == ["code", "percent_bp"]
    ok = await client.patch(
        f"{A}/{live['id']}",
        json={"title": "Better title", "ends_at": _iso(20), "total_cap": 50},
        headers=admin_headers,
    )
    assert ok.status_code == 200 and ok.json()["title"] == "Better title"
    assert ok.json()["total_cap"] == 50


async def test_the_end_date_cannot_be_stretched_past_the_window_by_editing(client, admin_headers):
    live = await _live(client, admin_headers, starts_at=_iso(-1), ends_at=_iso(60))
    too_far = await client.patch(
        f"{A}/{live['id']}", json={"ends_at": _iso(95)}, headers=admin_headers
    )
    assert too_far.status_code == 422
    assert too_far.json()["error"]["code"] == "promotion_ttl_too_long"
    # Measured from the start: a few more days is fine, as long as the whole is under 90.
    assert (
        await client.patch(f"{A}/{live['id']}", json={"ends_at": _iso(80)}, headers=admin_headers)
    ).status_code == 200
    assert (
        await client.patch(f"{A}/{live['id']}", json={"ends_at": None}, headers=admin_headers)
    ).status_code == 422


async def test_the_total_cap_cannot_drop_below_what_is_already_used(client, admin_headers, db):
    live = await _live(client, admin_headers)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    assert (await _apply(client, h, cart, live["code"])).status_code == 200
    assert (await _checkout(client, h, cart, address_id=addr)).status_code == 201
    r = await client.patch(f"{A}/{live['id']}", json={"total_cap": 1}, headers=admin_headers)
    assert r.status_code == 200  # one used, one allowed
    h2, cart2, _, _, _ = await _shop(client, admin_headers, db)
    other = await _live(client, admin_headers)
    assert (await _apply(client, h2, cart2, other["code"])).status_code == 200


async def test_activation_and_archive_follow_the_lifecycle(client, admin_headers, db):
    made = (await _create(client, admin_headers)).json()
    first = await client.post(f"{A}/{made['id']}/activate", headers=admin_headers)
    assert first.status_code == 200 and first.json()["state"] == "live"
    again = await client.post(f"{A}/{made['id']}/activate", headers=admin_headers)
    assert again.status_code == 409 and again.json()["error"]["code"] == "promotion_state"
    gone = await client.post(f"{A}/{made['id']}/archive", headers=admin_headers)
    assert gone.status_code == 200 and gone.json()["state"] == "archived"
    assert (
        await client.post(f"{A}/{made['id']}/archive", headers=admin_headers)
    ).status_code == 409
    edit = await client.patch(f"{A}/{made['id']}", json={"title": "x"}, headers=admin_headers)
    assert edit.status_code == 409


async def test_a_promotion_whose_end_has_passed_cannot_be_activated(client, admin_headers, db):
    made = (await _create(client, admin_headers)).json()
    await db.execute(
        update(Promotion)
        .where(Promotion.id == UUID(made["id"]))
        .values(
            starts_at=datetime.now(UTC) - timedelta(days=3),
            ends_at=datetime.now(UTC) - timedelta(days=1),
        )
    )
    await db.flush()
    r = await client.post(f"{A}/{made['id']}/activate", headers=admin_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "promotion_ended"


async def test_a_future_start_is_scheduled_until_it_arrives(client, admin_headers, db):
    live = await _live(client, admin_headers, starts_at=_iso(2), ends_at=_iso(10))
    assert live["state"] == "scheduled"
    h, cart, _, _, _ = await _shop(client, admin_headers, db)
    assert (await _apply(client, h, cart, live["code"])).status_code == 422


# -- a customer applies a code -------------------------------------------------------------


async def test_a_percent_code_takes_money_off_the_cart_the_quote_and_the_order(
    client, admin_headers, db
):
    live = await _live(client, admin_headers, percent_bp=1000)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db, price=2500, cost=1000, qty=2)
    r = await _apply(client, h, cart, live["code"].lower())
    assert r.status_code == 200, r.text[:300]
    view = r.json()
    assert view["subtotal_minor"] == 5000 and view["discount_minor"] == 500
    assert view["promotion"] == {
        "code": live["code"],
        "title": "10% off",
        "applied": True,
        "discount_minor": 500,
        "discount_limited": False,
        "notice": None,
        "issue": None,
        "min_subtotal_minor": None,
    }
    quote = (
        await client.post(f"{O}/quote", json={"cart_id": cart, "address_id": addr}, headers=h)
    ).json()
    assert quote["discount_minor"] == 500 and quote["lines"][0]["discount_minor"] == 500
    assert (
        quote["total_minor"]
        == quote["subtotal_minor"] - 500 + quote["shipping_minor"] + quote["tax_minor"]
    )

    order = await _checkout(client, h, cart, address_id=addr)
    assert order.status_code == 201, order.text[:300]
    placed = order.json()
    assert placed["total_minor"] == quote["total_minor"]
    assert placed["items"][0]["discount_minor"] == 500
    crumbs = placed["price_breakdown"]
    assert crumbs["discount_minor"] == 500 and crumbs["promotion"]["code"] == live["code"]
    assert crumbs["promotion"]["discount_by_sku"] and "cost" not in str(crumbs).lower()
    held = (await db.execute(select(PromotionRedemption))).scalars().all()
    assert [(r.status, r.discount_minor) for r in held] == [("held", 500)]


async def test_a_fixed_code_in_another_currency_is_converted(client, admin_headers, db):
    await _set_rate(client, admin_headers, "EUR", "0.9", 1)
    live = await _live(
        client, admin_headers, kind="fixed_amount", percent_bp=None, amount_usd_minor=1000
    )
    h, cart, _, _, _ = await _shop(client, admin_headers, db, price=5000, cost=500)
    view = (await _apply(client, h, cart, live["code"], currency="EUR")).json()
    assert view["currency"] == "EUR" and view["discount_minor"] == 900


async def test_a_code_that_does_not_work_is_always_the_same_answer(client, admin_headers, db):
    draft = (await _create(client, admin_headers)).json()
    archived = await _live(client, admin_headers)
    await client.post(f"{A}/{archived['id']}/archive", headers=admin_headers)
    ended = await _live(client, admin_headers)
    await db.execute(
        update(Promotion)
        .where(Promotion.id == UUID(ended["id"]))
        .values(
            starts_at=datetime.now(UTC) - timedelta(days=3),
            ends_at=datetime.now(UTC) - timedelta(minutes=1),
        )
    )
    await db.flush()
    used_up = await _live(client, admin_headers, total_cap=1)
    taker, tcart, taddr, _, _ = await _shop(client, admin_headers, db)
    assert (await _apply(client, taker, tcart, used_up["code"])).status_code == 200
    assert (await _checkout(client, taker, tcart, address_id=taddr)).status_code == 201

    h, cart, _, _, _ = await _shop(client, admin_headers, db)
    answers = []
    for code in (
        draft["code"],
        archived["code"],
        ended["code"],
        used_up["code"],
        "NOSUCHCODE",
        "x",
        "!!bad!!",
    ):
        r = await client.put(f"{O}/carts/{cart}/promotion", json={"code": code}, headers=h)
        answers.append((r.status_code, r.json()["error"]))
    assert {a[0] for a in answers} == {422}
    assert all(a[1] == answers[0][1] for a in answers)
    assert answers[0][1]["code"] == "code_invalid" and answers[0][1]["field"] == "code"


async def test_a_code_that_takes_nothing_off_this_cart_says_why(client, admin_headers, db):
    other_pid, _ = await _stocked(client, admin_headers, db)
    only_other = await _live(client, admin_headers, scope="products", scope_ids=[other_pid])
    big_spender = await _live(client, admin_headers, min_subtotal_usd_minor=10_000)
    h, cart, _, _, _ = await _shop(client, admin_headers, db, price=2500)
    scope = await _apply(client, h, cart, only_other["code"])
    assert scope.status_code == 409
    assert scope.json()["error"]["code"] == "promotion_not_applicable"
    assert scope.json()["error"]["meta"]["reason"] == "no_eligible_items"
    minimum = await _apply(client, h, cart, big_spender["code"])
    assert minimum.status_code == 409
    assert minimum.json()["error"]["meta"] == {
        "reason": "min_subtotal",
        "min_subtotal_minor": 10_000,
    }
    assert (await client.get(f"{O}/carts/{cart}", headers=h)).json()["promotion"] is None


async def test_a_product_scoped_code_only_discounts_those_products(client, admin_headers, db):
    pid_a, (va,) = await _stocked(client, admin_headers, db, price=2000, cost=500)
    _, (vb,) = await _stocked(client, admin_headers, db, price=3000, cost=500)
    live = await _live(client, admin_headers, scope="products", scope_ids=[pid_a], percent_bp=5000)
    h = await register(client)
    cart = await _cart(client, h, va, vb)
    view = (await _apply(client, h, cart, live["code"])).json()
    assert view["discount_minor"] == 1000  # half of the 2000 item only


async def test_removing_a_code_takes_the_discount_off(client, admin_headers, db):
    live = await _live(client, admin_headers)
    h, cart, _, _, _ = await _shop(client, admin_headers, db)
    await _apply(client, h, cart, live["code"])
    gone = await client.delete(f"{O}/carts/{cart}/promotion", headers=h)
    assert gone.status_code == 200 and gone.json()["promotion"] is None
    assert gone.json()["discount_minor"] == 0
    assert (await client.delete(f"{O}/carts/{cart}/promotion", headers=h)).status_code == 200


async def test_applying_is_owner_scoped_and_refused_on_a_converted_cart(client, admin_headers, db):
    live = await _live(client, admin_headers)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    stranger = await register(client)
    assert (await _apply(client, stranger, cart, live["code"])).status_code == 404
    assert (await _apply(client, h, str(uuid.uuid4()), live["code"])).status_code == 404
    assert (await _checkout(client, h, cart, address_id=addr)).status_code == 201
    done = await _apply(client, h, cart, live["code"])
    assert done.status_code == 409 and done.json()["error"]["code"] == "cart_converted"


# -- the cost floor ------------------------------------------------------------------------


async def test_a_discount_never_takes_an_item_below_what_it_costs_us(client, admin_headers, db):
    live = await _live(client, admin_headers, percent_bp=10_000)  # "100% off"
    h, cart, addr, _, _ = await _shop(client, admin_headers, db, price=2500, cost=1800)
    view = (await _apply(client, h, cart, live["code"])).json()
    assert view["discount_minor"] == 700  # 2500 - 1800: all there is room for
    promo = view["promotion"]
    assert promo["discount_limited"] is True
    assert promo["notice"] == (
        "This offer has a maximum saving on some items in your cart. "
        "Your discount has been adjusted."
    )
    for body in (view, promo):
        assert "1800" not in str(body) and "cost" not in str(body).lower()
    order = (await _checkout(client, h, cart, address_id=addr)).json()
    assert order["total_minor"] > 0
    assert order["items"][0]["discount_minor"] == 700
    assert order["price_breakdown"]["discount_limited"] is True


async def test_an_item_we_cannot_cost_is_not_discounted(client, admin_headers, db):
    live = await _live(client, admin_headers, percent_bp=5000)
    h = await register(client)
    _, (known,) = await _stocked(client, admin_headers, db, price=2000, cost=500)
    _, (unknown,) = await _stocked(client, admin_headers, db, price=2000, cost=None)
    cart = await _cart(client, h, known, unknown)
    view = (await _apply(client, h, cart, live["code"])).json()
    # Half of 4000 was wanted; only the costed item has room (2000 less its 500 cost).
    assert view["discount_minor"] == 1500 and view["promotion"]["discount_limited"] is True


async def test_shipping_and_tax_are_never_discounted(client, admin_headers, db):
    live = await _live(client, admin_headers, percent_bp=2000)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db, price=5000, cost=500)
    plain = (
        await client.post(f"{O}/quote", json={"cart_id": cart, "address_id": addr}, headers=h)
    ).json()
    await _apply(client, h, cart, live["code"])
    with_code = (
        await client.post(f"{O}/quote", json={"cart_id": cart, "address_id": addr}, headers=h)
    ).json()
    assert with_code["shipping_minor"] == plain["shipping_minor"]
    assert with_code["discount_minor"] == 1000


# -- the total the customer confirmed ------------------------------------------------------


async def test_a_promotion_ending_before_checkout_trips_the_price_guard(client, admin_headers, db):
    live = await _live(client, admin_headers)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db, price=5000, cost=500)
    await _apply(client, h, cart, live["code"])
    shown = (
        await client.post(f"{O}/quote", json={"cart_id": cart, "address_id": addr}, headers=h)
    ).json()
    await client.post(f"{A}/{live['id']}/archive", headers=admin_headers)
    r = await _checkout(client, h, cart, address_id=addr, expected_total_minor=shown["total_minor"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "price_changed"
    fresh = r.json()["error"]["meta"]["quote"]
    assert fresh["discount_minor"] == 0 and fresh["total_minor"] > shown["total_minor"]
    assert fresh["promotion"]["applied"] is False and fresh["promotion"]["issue"] == "code_invalid"
    assert (await db.execute(select(Order.id))).first() is None
    assert (await db.execute(select(PromotionRedemption.id))).first() is None
    cart_now = (await client.get(f"{O}/carts/{cart}", headers=h)).json()
    assert cart_now["promotion"]["applied"] is False  # the cart says why, and keeps the code


# -- caps and the redemption ledger ---------------------------------------------------------


async def test_the_total_cap_is_shared_by_all_customers(client, admin_headers, db):
    live = await _live(client, admin_headers, total_cap=2)
    for _ in range(2):
        h, cart, addr, _, _ = await _shop(client, admin_headers, db)
        assert (await _apply(client, h, cart, live["code"])).status_code == 200
        assert (await _checkout(client, h, cart, address_id=addr)).status_code == 201
    late, cart, _, _, _ = await _shop(client, admin_headers, db)
    assert (await _apply(client, late, cart, live["code"])).status_code == 422


async def test_one_use_per_customer_by_default_and_a_higher_limit_when_set(
    client, admin_headers, db
):
    once = await _live(client, admin_headers)
    twice = await _live(client, admin_headers, per_customer_cap=2)
    h = await register(client)
    _, (vid,) = await _stocked(client, admin_headers, db)
    addr = await _address(client, h)
    for code, allowed in ((once["code"], 1), (twice["code"], 2)):
        used = 0
        for _ in range(3):
            cart = await _cart(client, h, vid)
            if (await _apply(client, h, cart, code)).status_code != 200:
                break
            assert (await _checkout(client, h, cart, address_id=addr)).status_code == 201
            used += 1
        assert used == allowed


async def test_the_cap_is_checked_again_at_checkout_not_only_when_applied(
    client, admin_headers, db
):
    live = await _live(client, admin_headers, total_cap=1)
    first, cart1, addr1, _, _ = await _shop(client, admin_headers, db)
    second, cart2, addr2, _, _ = await _shop(client, admin_headers, db)
    assert (await _apply(client, first, cart1, live["code"])).status_code == 200
    assert (await _apply(client, second, cart2, live["code"])).status_code == 200  # both fit now
    assert (await _checkout(client, first, cart1, address_id=addr1)).status_code == 201
    shown = (
        await client.post(
            f"{O}/quote", json={"cart_id": cart2, "address_id": addr2}, headers=second
        )
    ).json()
    assert shown["promotion"]["applied"] is False  # the quote already knows
    late = await _checkout(client, second, cart2, address_id=addr2, expected_total_minor=1)
    assert late.status_code == 409 and late.json()["error"]["code"] == "price_changed"
    redeemed = (await db.execute(select(PromotionRedemption))).scalars().all()
    assert len(redeemed) == 1


async def test_a_paid_order_consumes_the_redemption_and_a_refund_does_not_give_it_back(
    client, admin_headers, db, scripted
):
    live = await _live(client, admin_headers)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    await _apply(client, h, cart, live["code"])
    order = (await _checkout(client, h, cart, address_id=addr)).json()
    paid = await _pay(client, h, order["id"])
    assert paid.json()["status"] == "confirmed", paid.text[:300]
    redemption = (await db.execute(select(PromotionRedemption))).scalar_one()
    assert redemption.status == "consumed" and redemption.settled_at is not None

    cancelled = await client.post(f"{O}/{order['id']}/cancel", headers=h)  # refunded in full
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    db.expire_all()
    redemption = (await db.execute(select(PromotionRedemption))).scalar_one()
    assert redemption.status == "consumed"  # buy, refund, reuse does not work
    again = await _cart(client, h, (await _stocked(client, admin_headers, db))[1][0])
    assert (await _apply(client, h, again, live["code"])).status_code == 422


async def test_cancelling_an_unpaid_order_frees_the_offer(client, admin_headers, db):
    live = await _live(client, admin_headers)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    await _apply(client, h, cart, live["code"])
    order = (await _checkout(client, h, cart, address_id=addr)).json()
    blocked = await _cart(client, h, (await _stocked(client, admin_headers, db))[1][0])
    assert (await _apply(client, h, blocked, live["code"])).status_code == 422  # it is held
    assert (await client.post(f"{O}/{order['id']}/cancel", headers=h)).status_code == 200
    db.expire_all()
    assert (await db.execute(select(PromotionRedemption.status))).scalar_one() == "released"
    assert (await _apply(client, h, blocked, live["code"])).status_code == 200


async def test_a_failed_payment_keeps_the_offer_on_the_unpaid_order(client, admin_headers, db):
    from tests.support import DECLINE_CARD, pay_body

    live = await _live(client, admin_headers)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    await _apply(client, h, cart, live["code"])
    order = (await _checkout(client, h, cart, address_id=addr)).json()
    declined = await _pay(client, h, order["id"], pay_body(DECLINE_CARD))
    assert declined.json()["status"] != "confirmed"
    status = (await db.execute(select(PromotionRedemption.status))).scalar_one()
    assert status == "held"  # the order is still payable, with its price


# -- audience numbers and the audit trail --------------------------------------------------


async def test_the_admin_sees_how_a_promotion_is_doing(client, admin_headers, db, scripted):
    live = await _live(client, admin_headers)
    empty = (await client.get(f"{A}/{live['id']}/audience", headers=admin_headers)).json()
    assert (empty["held"], empty["redeemed"], empty["released"]) == (0, 0, 0)
    assert empty["qualifying_now"] is None and empty["audience"] == "public"

    h1, c1, a1, _, _ = await _shop(client, admin_headers, db)
    h2, c2, a2, _, _ = await _shop(client, admin_headers, db)
    h3, c3, a3, _, _ = await _shop(client, admin_headers, db)
    orders = []
    for h, c, a in ((h1, c1, a1), (h2, c2, a2), (h3, c3, a3)):
        await _apply(client, h, c, live["code"])
        orders.append((h, (await _checkout(client, h, c, address_id=a)).json()))
    assert (await _pay(client, orders[0][0], orders[0][1]["id"])).json()["status"] == "confirmed"
    await client.post(f"{O}/{orders[1][1]['id']}/cancel", headers=orders[1][0])
    seen = (await client.get(f"{A}/{live['id']}/audience", headers=admin_headers)).json()
    assert (seen["held"], seen["redeemed"], seen["released"]) == (1, 1, 1)
    assert (
        await client.get(f"{A}/{uuid.uuid4()}/audience", headers=admin_headers)
    ).status_code == 404


async def test_every_admin_change_is_audited(client, admin_headers, db):
    made = (await _create(client, admin_headers)).json()
    created = await one(db, "promotion_created", "promotion", made["id"])
    assert created.meta["audience"] == "public" and created.meta["ends_at"]
    await client.patch(f"{A}/{made['id']}", json={"title": "New"}, headers=admin_headers)
    updated = await one(db, "promotion_updated", "promotion", made["id"])
    assert updated.meta["changes"]["title"] == ["10% off", "New"]
    await client.post(f"{A}/{made['id']}/activate", headers=admin_headers)
    await one(db, "promotion_activated", "promotion", made["id"])
    await client.post(f"{A}/{made['id']}/archive", headers=admin_headers)
    await one(db, "promotion_archived", "promotion", made["id"])
    # An edit that changes nothing is not an event.
    quiet = (await _create(client, admin_headers)).json()
    await client.patch(f"{A}/{quiet['id']}", json={"title": "10% off"}, headers=admin_headers)
    assert len(await rows(db, "promotion_updated")) == 1


# -- personal coupons and the wallet ---------------------------------------------------------


async def _personal(client, admin, **over) -> dict:
    return await _live(client, admin, audience="personal", **over)


async def _give(client, admin, promo, customer_id, **over):
    return await client.post(
        f"{A}/{promo['id']}/grants",
        json={"customer_id": str(customer_id), "reason": "Reviewed: loyal buyer", **over},
        headers=admin,
    )


async def _me(client, h) -> str:
    return (await client.get("/api/v1/customers/me", headers=h)).json()["id"]


async def test_a_personal_code_only_works_for_the_customer_who_holds_it(client, admin_headers, db):
    promo = await _personal(client, admin_headers)
    holder, hcart, haddr, _, _ = await _shop(client, admin_headers, db)
    stranger, scart, _, _, _ = await _shop(client, admin_headers, db)
    granted = await _give(client, admin_headers, promo, await _me(client, holder))
    assert granted.status_code == 201, granted.text[:300]
    assert (await _apply(client, stranger, scart, promo["code"])).status_code == 422
    assert (await _apply(client, holder, hcart, promo["code"])).status_code == 200
    placed = await _checkout(client, holder, hcart, address_id=haddr)
    assert placed.status_code == 201 and placed.json()["items"][0]["discount_minor"] > 0


async def test_a_personal_coupon_is_single_use_and_returns_when_the_order_is_cancelled(
    client, admin_headers, db
):
    promo = await _personal(client, admin_headers, per_customer_cap=3)  # the coupon is what limits
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    await _give(client, admin_headers, promo, await _me(client, h))
    await _apply(client, h, cart, promo["code"])
    order = (await _checkout(client, h, cart, address_id=addr)).json()
    wallet = (await client.get("/api/v1/customers/me/coupons", headers=h)).json()
    assert [c["status"] for c in wallet["items"]] == ["used"]
    another = await _cart(client, h, (await _stocked(client, admin_headers, db))[1][0])
    assert (await _apply(client, h, another, promo["code"])).status_code == 422
    await client.post(f"{O}/{order['id']}/cancel", headers=h)
    wallet = (await client.get("/api/v1/customers/me/coupons", headers=h)).json()
    assert [c["status"] for c in wallet["items"]] == ["available"]
    assert (await _apply(client, h, another, promo["code"])).status_code == 200


async def test_the_wallet_shows_wording_and_value_but_never_why_or_who_else(
    client, admin_headers, db
):
    promo = await _personal(client, admin_headers, title="Thank you", percent_bp=1500)
    h = await register(client)
    await _give(client, admin_headers, promo, await _me(client, h), reason="Chargeback history ok")
    items = (await client.get("/api/v1/customers/me/coupons", headers=h)).json()["items"]
    assert len(items) == 1
    coupon = items[0]
    assert coupon["code"] == promo["code"] and coupon["title"] == "Thank you"
    assert coupon["value"] == {"kind": "percent", "percent_bp": 1500, "amount_usd_minor": None}
    assert coupon["status"] == "available" and coupon["archived_reason"] is None
    assert set(coupon) == {
        "id", "code", "title", "description", "value", "expires_at", "status",
        "archived_reason", "received_at",
    }  # fmt: skip
    assert "chargeback" not in str(coupon).lower()
    assert (await client.get("/api/v1/customers/me/coupons")).status_code == 401


async def test_expired_and_withdrawn_coupons_are_archived_and_never_deleted(
    client, admin_headers, db
):
    ran_out = await _personal(client, admin_headers)
    pulled = await _personal(client, admin_headers)
    archived_promo = await _personal(client, admin_headers)
    h = await register(client)
    me = await _me(client, h)
    g_out = (await _give(client, admin_headers, ran_out, me)).json()
    g_pulled = (await _give(client, admin_headers, pulled, me)).json()
    await _give(client, admin_headers, archived_promo, me)
    revoked = await client.post(
        f"{A}/{pulled['id']}/grants/{g_pulled['id']}/revoke",
        json={"reason": "issued by mistake"},
        headers=admin_headers,
    )
    assert revoked.status_code == 200 and revoked.json()["status"] == "revoked"
    await client.post(f"{A}/{archived_promo['id']}/archive", headers=admin_headers)
    await db.execute(
        update(PromotionGrant)
        .where(PromotionGrant.id == UUID(g_out["id"]))
        .values(expires_at=datetime.now(UTC) - timedelta(hours=1))
    )
    await db.flush()

    def states(page):
        return sorted((c["status"], c["archived_reason"]) for c in page["items"])

    wallet = (await client.get("/api/v1/customers/me/coupons", headers=h)).json()
    assert states(wallet) == [("archived", "expired"), ("archived", "withdrawn")] * 1 + [
        ("archived", "withdrawn")
    ]
    only = (await client.get("/api/v1/customers/me/coupons?state=archived", headers=h)).json()
    assert only["total"] == 3
    assert (await client.get("/api/v1/customers/me/coupons?state=available", headers=h)).json()[
        "total"
    ] == 0

    from domains.promotions import service

    swept = await service.expire_due(db)
    assert swept["coupons_expired"] >= 1
    count = len((await db.execute(select(PromotionGrant))).scalars().all())
    assert count == 3  # the sweep only changes status: nothing is ever deleted
    again = (await client.get("/api/v1/customers/me/coupons?state=archived", headers=h)).json()
    assert again["total"] == 3


async def test_issuing_a_coupon_has_rules(client, admin_headers, db):
    promo = await _personal(client, admin_headers)
    public = await _live(client, admin_headers)
    h = await register(client)
    me = await _me(client, h)
    assert (await _give(client, admin_headers, public, me)).status_code == 409  # not personal
    first = await _give(client, admin_headers, promo, me, ttl_days=5)
    assert first.status_code == 201
    expires = _when(first.json()["expires_at"])
    assert timedelta(days=4) < expires - datetime.now(UTC) <= timedelta(days=5)
    assert (await _give(client, admin_headers, promo, me)).status_code == 409
    assert (await _give(client, admin_headers, promo, uuid.uuid4())).status_code == 404
    assert (await _give(client, admin_headers, promo, me, reason="x")).status_code == 422
    assert (await _give(client, admin_headers, promo, me, ttl_days=90)).status_code == 422
    capped = await _personal(client, admin_headers, starts_at=_iso(-1), ends_at=_iso(3))
    other = await register(client)
    short = await _give(client, admin_headers, capped, await _me(client, other), ttl_days=60)
    window_end = _when(capped["ends_at"])
    assert _when(short.json()["expires_at"]) <= window_end  # never past the promotion
    draft = (await _create(client, admin_headers, audience="personal")).json()
    assert (await _give(client, admin_headers, draft, me)).status_code == 409


async def test_a_used_coupon_cannot_be_withdrawn(client, admin_headers, db):
    promo = await _personal(client, admin_headers)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    grant = (await _give(client, admin_headers, promo, await _me(client, h))).json()
    await _apply(client, h, cart, promo["code"])
    await _checkout(client, h, cart, address_id=addr)
    r = await client.post(
        f"{A}/{promo['id']}/grants/{grant['id']}/revoke",
        json={"reason": "too late"},
        headers=admin_headers,
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "coupon_state"
    wrong = await client.post(
        f"{A}/{uuid.uuid4()}/grants/{grant['id']}/revoke",
        json={"reason": "no no"},
        headers=admin_headers,
    )
    assert wrong.status_code == 404


async def test_granting_and_withdrawing_are_audited_with_the_reason(client, admin_headers, db):
    promo = await _personal(client, admin_headers)
    h = await register(client)
    me = await _me(client, h)
    grant = (await _give(client, admin_headers, promo, me, reason="Win back after review")).json()
    given = await one(db, "promotion_granted", "promotion", promo["id"])
    assert given.meta["customer_id"] == me and given.meta["reason"] == "Win back after review"
    await client.post(
        f"{A}/{promo['id']}/grants/{grant['id']}/revoke",
        json={"reason": "Mistake"},
        headers=admin_headers,
    )
    gone = await one(db, "promotion_grant_revoked", "promotion", promo["id"])
    assert gone.meta["reason"] == "Mistake"
    listed = (await client.get(f"{A}/{promo['id']}/grants", headers=admin_headers)).json()
    assert listed["total"] == 1 and listed["items"][0]["reason"] == "Win back after review"
    counts = (await client.get(f"{A}/{promo['id']}/audience", headers=admin_headers)).json()
    assert (counts["granted"], counts["unused"]) == (1, 0)


# -- what the database guarantees ----------------------------------------------------------


@pytest.mark.skipif(
    "sqlite" in __import__("os").environ.get("PAINT_TEST_DB_URL", "sqlite"), reason="Postgres only"
)
async def test_postgres_refuses_a_ninety_day_window_and_deleting_a_customer_with_coupons(
    client, admin_headers, db
):
    from sqlalchemy.exc import IntegrityError

    from domains.customers.models import Customer

    now = datetime.now(UTC)
    bad = Promotion(
        name="x", title="x", code="NINETY", audience="public", kind="percent", percent_bp=100,
        starts_at=now, ends_at=now + timedelta(days=90), status="draft", created_by="admin:x",
    )  # fmt: skip
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            db.add(bad)
            await db.flush()

    promo = await _personal(client, admin_headers)
    h = await register(client)
    me = UUID(await _me(client, h))
    await _give(client, admin_headers, promo, me)
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await db.execute(Customer.__table__.delete().where(Customer.id == me))


async def test_the_sweep_marks_ended_promotions_expired_and_keeps_them(client, admin_headers, db):
    from domains.promotions import service

    live = await _live(client, admin_headers)
    await db.execute(
        update(Promotion)
        .where(Promotion.id == UUID(live["id"]))
        .values(
            starts_at=datetime.now(UTC) - timedelta(days=3),
            ends_at=datetime.now(UTC) - timedelta(minutes=5),
        )
    )
    await db.flush()
    assert (await client.get(f"{A}/{live['id']}", headers=admin_headers)).json()[
        "state"
    ] == "expired"
    assert (await service.expire_due(db))["promotions_expired"] == 1
    db.expire_all()
    row = await db.get(Promotion, UUID(live["id"]))
    assert row is not None and row.status == "expired"
    assert (await service.expire_due(db))["promotions_expired"] == 0


async def test_order_status_is_untouched_by_a_promotion(client, admin_headers, db):
    live = await _live(client, admin_headers)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    await _apply(client, h, cart, live["code"])
    order = (await _checkout(client, h, cart, address_id=addr)).json()
    assert order["status"] == OrderStatus.PENDING_PAYMENT.value
    _ = RATE


# -- the rest of the system ----------------------------------------------------------------


async def test_the_serverless_mirror_and_schedule_for_the_promotion_sweep(client, monkeypatch):
    import inspect

    from workers import scheduler
    from workers.taskiq_app import broker
    from workers.tasks import sync

    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    assert broker.find_task("sync.expire_promotions") is sync.expire_promotions
    assert 'sync.expire_promotions.schedule_by_cron(source, "45 4 * * *")' in inspect.getsource(
        scheduler.main
    )
    assert (await client.post("/internal/sync/expire-promotions")).status_code == 401
    ok = await client.post(
        "/internal/sync/expire-promotions", headers={"X-Task-Secret": "pull-secret-for-tests"}
    )
    assert ok.status_code == 200
    assert ok.json() == {"promotions_expired": 0, "coupons_expired": 0}


async def test_the_promotion_window_setting_is_bounded(monkeypatch):
    from core.config import ConfigError, promotion_max_days

    assert promotion_max_days() == 89
    monkeypatch.setenv("PROMOTION_MAX_DAYS", "30")
    assert promotion_max_days() == 30
    for bad in ("0", "90", "365", "forever"):
        monkeypatch.setenv("PROMOTION_MAX_DAYS", bad)
        with pytest.raises(ConfigError):
            promotion_max_days()


async def test_a_shorter_configured_window_applies_to_new_promotions(
    client, admin_headers, monkeypatch
):
    monkeypatch.setenv("PROMOTION_MAX_DAYS", "10")
    assert (await _create(client, admin_headers, ends_at=_iso(11))).status_code == 422
    assert (await _create(client, admin_headers, ends_at=_iso(9))).status_code == 201


async def test_the_data_export_lists_the_customers_coupons_even_archived_ones(
    client, admin_headers, db
):
    password = "correct-horse-12"
    h = await register(client)
    me = await _me(client, h)
    current = await _personal(client, admin_headers, title="Current")
    gone = await _personal(client, admin_headers, title="Withdrawn one")
    await _give(client, admin_headers, current, me)
    grant = (await _give(client, admin_headers, gone, me)).json()
    await client.post(
        f"{A}/{gone['id']}/grants/{grant['id']}/revoke",
        json={"reason": "oops"},
        headers=admin_headers,
    )
    r = await client.post("/api/v1/customers/me/export", json={"password": password}, headers=h)
    assert r.status_code == 200, r.text[:300]
    coupons = r.json()["coupons"]
    assert sorted((c["title"], c["status"]) for c in coupons) == [
        ("Current", "available"),
        ("Withdrawn one", "archived"),
    ]
    assert "reason" not in str(coupons).replace("archived_reason", "")


async def test_deleting_an_account_keeps_its_coupons_and_frees_what_an_unpaid_order_held(
    client, admin_headers, db
):
    password = "correct-horse-12"
    promo = await _personal(client, admin_headers)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    me = UUID(await _me(client, h))
    await _give(client, admin_headers, promo, me)
    await _apply(client, h, cart, promo["code"])
    assert (await _checkout(client, h, cart, address_id=addr)).status_code == 201
    done = await client.post(
        "/api/v1/customers/me/deletion", json={"password": password, "confirm": True}, headers=h
    )
    assert done.status_code == 204, done.text[:300]
    db.expire_all()
    grants = (
        (await db.execute(select(PromotionGrant).where(PromotionGrant.customer_id == me)))
        .scalars()
        .all()
    )
    assert len(grants) == 1  # the coupon is still on record
    redemption = (await db.execute(select(PromotionRedemption))).scalar_one()
    assert redemption.status == "released"
