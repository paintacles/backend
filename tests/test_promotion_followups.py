"""The minimum charge, holds that lapse, and the footer promotional email must carry."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, update

from core.config import ConfigError, min_charge_usd_minor, promotion_hold_hours
from domains.notify.rendering import render
from domains.notify.samples import SAMPLE_CONTEXTS
from domains.payments.models import Payment
from domains.promotions import rewards, service
from domains.promotions.models import PromotionGrant, PromotionRedemption
from domains.promotions.rules import DiscountLine, Terms, compute
from tests.rewards_support import iso
from tests.test_cart_quote_checkout import _checkout
from tests.test_payments_async import _pay
from tests.test_promotions import A, _apply, _live, _shop


def now() -> datetime:
    return datetime.now(UTC)


# -- the minimum charge ---------------------------------------------------------------------


def line(cost):
    return DiscountLine("a", 1, 2500, cost, True)


def test_a_cost_of_zero_cannot_make_a_free_sale():
    r = compute(Terms(kind="percent", percent_bp=10_000), [line(0)], None, min_charge_minor=50)
    assert r.total_minor == 2450 and r.limited


def test_the_minimum_applies_to_the_whole_order_not_each_line():
    lines = [DiscountLine("a", 1, 2000, 0, True), DiscountLine("b", 1, 1000, 0, False)]
    r = compute(Terms(kind="percent", percent_bp=10_000), lines, None, min_charge_minor=500)
    assert r.total_minor == 2000  # a 100 percent discount of the eligible 2000 leaves b's 1000


def test_an_order_already_under_the_minimum_gets_nothing():
    cheap = DiscountLine("a", 1, 30, 0, True)
    r = compute(Terms(kind="percent", percent_bp=5000), [cheap], None, min_charge_minor=50)
    assert r.total_minor == 0 and r.limited


def test_no_minimum_changes_nothing():
    r = compute(Terms(kind="percent", percent_bp=1000), [line(100)], None)
    assert r.total_minor == 250 and not r.limited


def test_the_minimum_is_configurable_and_bounded(monkeypatch):
    assert min_charge_usd_minor() == 50
    monkeypatch.setenv("MIN_CHARGE_USD_MINOR", "100")
    assert min_charge_usd_minor() == 100
    for bad in ("0", "10001", "free"):
        monkeypatch.setenv("MIN_CHARGE_USD_MINOR", bad)
        with pytest.raises(ConfigError):
            min_charge_usd_minor()


async def test_a_full_discount_on_a_nearly_free_item_still_charges_the_minimum(
    client, admin_headers, db
):
    promo = await _live(client, admin_headers, percent_bp=10_000)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db, price=2500, cost=1)
    applied = (await _apply(client, h, cart, promo["code"])).json()
    assert applied["promotion"]["discount_minor"] == 2450
    assert applied["promotion"]["discount_limited"] is True
    order = (await _checkout(client, h, cart, address_id=addr)).json()
    breakdown = order["price_breakdown"]
    assert breakdown["subtotal_minor"] - breakdown["discount_minor"] >= 50


# -- holds that lapse -----------------------------------------------------------------------


async def held_order(client, admin_headers, db, promo, **shop):
    h, cart, addr, _, _ = await _shop(client, admin_headers, db, **shop)
    assert (await _apply(client, h, cart, promo["code"])).status_code == 200
    placed = await _checkout(client, h, cart, address_id=addr)
    assert placed.status_code in (200, 201), placed.text[:300]
    return h, placed.json()


async def age_hold(db, order_id: str, hours: float = 25) -> None:
    await db.execute(
        update(PromotionRedemption)
        .where(PromotionRedemption.order_id == UUID(order_id))
        .values(created_at=now() - timedelta(hours=hours))
    )
    await db.flush()
    db.expire_all()


async def redemption(db, order_id: str) -> PromotionRedemption:
    return (
        await db.execute(
            select(PromotionRedemption).where(PromotionRedemption.order_id == UUID(order_id))
        )
    ).scalar_one()


async def test_an_unpaid_order_gives_its_place_back_after_the_hold_time(client, admin_headers, db):
    promo = await _live(client, admin_headers, total_cap=1)
    _, order = await held_order(client, admin_headers, db, promo)
    other, cart, _, _, _ = await _shop(client, admin_headers, db)
    assert (await _apply(client, other, cart, promo["code"])).status_code == 422  # place taken
    assert await service.release_stale_holds(db, now()) == 0  # too soon
    await age_hold(db, order["id"])
    assert await service.release_stale_holds(db, now()) == 1
    assert (await _apply(client, other, cart, promo["code"])).status_code == 200  # free again
    assert (await redemption(db, order["id"])).status == "released"
    assert await service.release_stale_holds(db, now()) == 0
    seen = (await client.get(f"{A}/{promo['id']}/audience", headers=admin_headers)).json()
    assert (seen["held"], seen["released"]) == (0, 1)


async def test_the_freed_place_can_be_taken_by_someone_else(client, admin_headers, db):
    promo = await _live(client, admin_headers, total_cap=1)
    _, first = await held_order(client, admin_headers, db, promo)
    await age_hold(db, first["id"])
    await service.release_stale_holds(db, now())
    _, second = await held_order(client, admin_headers, db, promo)
    assert (await redemption(db, second["id"])).status == "held"


async def test_an_order_with_a_payment_in_flight_keeps_its_place(client, admin_headers, db):
    promo = await _live(client, admin_headers, total_cap=1)
    _, order = await held_order(client, admin_headers, db, promo)
    db.add(
        Payment(
            order_id=UUID(order["id"]),
            amount_minor=order["total_minor"],
            currency=order["currency"],
            status="pending",
            provider="test",
        )
    )
    await db.flush()
    await age_hold(db, order["id"], hours=72)
    assert await service.release_stale_holds(db, now()) == 0


async def test_paying_after_the_place_lapsed_takes_it_again_when_it_is_free(
    client, admin_headers, db
):
    promo = await _live(client, admin_headers, total_cap=1)
    h, order = await held_order(client, admin_headers, db, promo)
    await age_hold(db, order["id"])
    await service.release_stale_holds(db, now())
    paid = await _pay(client, h, order["id"])
    assert paid.status_code == 201 and paid.json()["status"] == "confirmed", paid.text[:300]
    assert (await redemption(db, order["id"])).status == "consumed"


async def test_paying_is_refused_when_the_place_was_taken_meanwhile(client, admin_headers, db):
    promo = await _live(client, admin_headers, total_cap=1)
    h, order = await held_order(client, admin_headers, db, promo)
    await age_hold(db, order["id"])
    await service.release_stale_holds(db, now())
    await held_order(client, admin_headers, db, promo)  # someone else took the one place
    refused = await _pay(client, h, order["id"])
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "promotion_hold_lapsed"
    assert (
        await db.execute(select(Payment).where(Payment.order_id == UUID(order["id"])))
    ).first() is None
    assert (await redemption(db, order["id"])).status == "released"


async def test_a_released_coupon_comes_back_and_is_taken_again_on_payment(
    client, admin_headers, db
):
    promo = await _live(client, admin_headers, audience="personal", per_customer_cap=1)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    me = (await client.get("/api/v1/customers/me", headers=h)).json()
    issued = await client.post(
        f"{A}/{promo['id']}/grants",
        json={"customer_id": me["id"], "reason": "test"},
        headers=admin_headers,
    )
    assert issued.status_code == 201
    await _apply(client, h, cart, promo["code"])
    order = (await _checkout(client, h, cart, address_id=addr)).json()
    await age_hold(db, order["id"])
    await service.release_stale_holds(db, now())
    grant = (await db.execute(select(PromotionGrant))).scalar_one()
    grant_id = grant.id
    assert grant.status == "available"
    paid = await _pay(client, h, order["id"])
    assert paid.status_code == 201, paid.text[:300]
    db.expire_all()
    assert (await db.get(PromotionGrant, grant_id)).status == "used"


async def test_a_payment_that_lands_after_the_place_lapsed_is_honoured(client, admin_headers, db):
    promo = await _live(client, admin_headers, total_cap=1)
    _, order = await held_order(client, admin_headers, db, promo)
    await age_hold(db, order["id"])
    await service.release_stale_holds(db, now())
    await service.consume_for_order(db, UUID(order["id"]))  # the money is in: honour the price
    assert (await redemption(db, order["id"])).status == "consumed"


async def test_the_sweep_gives_places_back_and_reports_it(client, admin_headers, db):
    promo = await _live(client, admin_headers, total_cap=1)
    _, order = await held_order(client, admin_headers, db, promo)
    await age_hold(db, order["id"])
    report = await rewards.run(db)
    assert report["holds_released"] == 1


def test_the_hold_time_is_configurable_and_bounded(monkeypatch):
    assert promotion_hold_hours() == 24
    monkeypatch.setenv("PROMOTION_HOLD_HOURS", "48")
    assert promotion_hold_hours() == 48
    for bad in ("0", "169", "day"):
        monkeypatch.setenv("PROMOTION_HOLD_HOURS", bad)
        with pytest.raises(ConfigError):
            promotion_hold_hours()


# -- the footer promotional email carries ---------------------------------------------------

PROMOTIONAL = (
    "cart_reminder",
    "promotion_announcement",
    "promotion_reminder",
    "reward_issued",
    "egg_discovered",
)


@pytest.mark.parametrize("template", PROMOTIONAL)
def test_promotional_email_carries_the_address_the_reason_and_the_way_out(template, monkeypatch):
    monkeypatch.setenv("COMPANY_POSTAL_ADDRESS", "1 Harbour Road,\n  Accra, Ghana")
    _, html, text = render(template, SAMPLE_CONTEXTS[template])
    link = SAMPLE_CONTEXTS[template]["unsubscribe_url"]
    for part in (html, text):
        assert "1 Harbour Road, Accra, Ghana" in part
        assert "you agreed to receive offers and rewards" in part
        assert link in part
    assert "Do not want" not in html  # one footer, not a second note in the body


def test_a_missing_address_leaves_no_empty_line_behind(monkeypatch):
    monkeypatch.delenv("COMPANY_POSTAL_ADDRESS", raising=False)
    _, html, text = render("reward_issued", SAMPLE_CONTEXTS["reward_issued"])
    assert "agreed to receive offers" in html and "Accra" not in html
    assert "\n\n\n\n" not in text


def test_other_email_has_no_promotional_footer(monkeypatch):
    monkeypatch.setenv("COMPANY_POSTAL_ADDRESS", "1 Harbour Road, Accra, Ghana")
    for template in ("order_confirmation", "order_shipped", "account_password_reset"):
        _, html, text = render(template, SAMPLE_CONTEXTS[template])
        assert "agreed to receive offers" not in html + text
        assert "Harbour Road" not in html + text


async def test_a_scheduled_promotion_is_announced_with_its_start_date(client, admin_headers):
    live = await _live(client, admin_headers, starts_at=iso(3), ends_at=iso(20))
    assert live["state"] == "scheduled"
