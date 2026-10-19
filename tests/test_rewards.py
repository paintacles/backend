"""Rewards: loyalty coupons, shared qualified codes, hidden finds, the emails around them, the
admin's numbers and the birthday month."""

import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select

from domains.customers.models import Customer
from domains.orders.models import Order
from domains.promotions import notices, rewards
from domains.promotions.models import (
    Promotion,
    PromotionGrant,
    PromotionNotice,
    PromotionRedemption,
)
from tests.rewards_support import A, C, body, create, customer, iso, live, mails, settled_order
from tests.test_cart_quote_checkout import _checkout, _product, _set_rate
from tests.test_payments_async import _pay
from tests.test_promotions import _apply, _shop

W = f"{C}/me/coupons"
ONE = {"match": "all", "rules": [{"type": "orders_count", "min": 1}]}


def now() -> datetime:
    return datetime.now(UTC)


def templates(sent: list[dict]) -> list[str]:
    return sorted(m["template"] for m in sent)


async def wallet(client, headers, state=None) -> list[dict]:
    q = f"?state={state}" if state else ""
    r = await client.get(f"{W}{q}", headers=headers)
    assert r.status_code == 200, r.text[:300]
    return r.json()["items"]


async def sweep(db, at: datetime | None = None) -> dict:
    report = await rewards.run(db, at)
    await db.flush()
    return report


# -- what an admin may create -------------------------------------------------------------


@pytest.mark.parametrize(
    "over",
    [
        {"audience": "egg", "qualification": None},  # an egg needs its limit
        {"audience": "egg", "max_discoveries": 1001},
        {"audience": "egg", "max_discoveries": 0},
        {"audience": "public", "qualification": None, "max_discoveries": 5},
        {"audience": "public", "qualification": ONE},
        {"audience": "personal", "qualification": ONE},
        {"audience": "loyalty", "qualification": None},
        {"audience": "qualified", "qualification": None},
        {"audience": "loyalty", "qualification": {"rules": [{"type": "purchased_product"}]}},
        {"audience": "loyalty", "send_email": True},
        {"audience": "egg", "max_discoveries": 10, "send_email": True},
        {"audience": "loyalty", "code": None},
    ],
)
async def test_each_audience_gets_only_what_it_needs(client, admin_headers, over):
    r = await create(client, admin_headers, **over)
    assert r.status_code == 422, r.text[:300]


async def test_loyalty_rules_are_milestones_and_frequency_not_a_single_purchase(
    client, admin_headers
):
    pid, _ = await _product(client, admin_headers)
    bought = {"match": "all", "rules": [{"type": "purchased_product", "product_id": pid}]}
    assert (
        await create(client, admin_headers, audience="loyalty", qualification=bought)
    ).status_code == 422
    for rule in (
        {"type": "orders_count", "min": 5},
        {"type": "orders_in_window", "min": 3, "days": 60},
        {"type": "lifetime_spend", "min_usd_minor": 50_000},
        {"type": "birthday_month"},
    ):
        made = await create(
            client, admin_headers, audience="loyalty", qualification={"rules": [rule]}
        )
        assert made.status_code == 201, (rule, made.text[:300])


async def test_an_egg_may_have_up_to_a_thousand_finds(client, admin_headers):
    ok = await create(
        client, admin_headers, audience="egg", max_discoveries=1000, qualification=None
    )
    assert ok.status_code == 201 and ok.json()["max_discoveries"] == 1000
    assert ok.json()["qualification"] is None


async def test_a_rule_naming_something_that_does_not_exist_is_refused(client, admin_headers):
    ghost = {"rules": [{"type": "purchased_product", "product_id": str(uuid.uuid4())}]}
    r = await create(client, admin_headers, audience="egg", max_discoveries=5, qualification=ghost)
    assert r.status_code in (404, 422), r.text[:300]


async def test_the_deal_and_the_audience_are_locked_once_live(client, admin_headers):
    made = await live(client, admin_headers)
    for change in ({"audience": "public"}, {"qualification": ONE}, {"max_discoveries": 4}):
        r = await client.patch(f"{A}/{made['id']}", json=change, headers=admin_headers)
        assert r.status_code in (409, 422), (change, r.text[:200])


# -- loyalty --------------------------------------------------------------------------------


async def test_a_loyalty_reward_goes_to_those_who_earned_it_and_only_once(
    client, admin_headers, db
):
    h_two, two, mail_two = await customer(client)
    h_one, one, _ = await customer(client)
    await settled_order(db, two)
    await settled_order(db, two)
    await settled_order(db, one)
    promo = await live(client, admin_headers)  # two settled orders

    report = await sweep(db)
    assert report["loyalty_issued"] == 1
    coupons = await wallet(client, h_two)
    assert [c["title"] for c in coupons] == ["Thank you"]
    assert coupons[0]["status"] == "available" and coupons[0]["code"] == promo["code"]
    assert await wallet(client, h_one) == []

    again = await sweep(db)
    assert again["loyalty_issued"] == 0
    assert len(await wallet(client, h_two)) == 1
    assert templates(await mails(db, mail_two)) == ["reward_issued"]


async def test_a_reward_is_issued_once_the_order_settles_not_before(client, admin_headers, db):
    h, cid, _ = await customer(client)
    await live(client, admin_headers, qualification=ONE)
    await settled_order(db, cid, days_ago=5)  # delivered, but still inside the defect window
    assert (await sweep(db))["loyalty_issued"] == 0
    assert await wallet(client, h) == []
    await settled_order(db, cid, days_ago=45)
    assert (await sweep(db))["loyalty_issued"] == 1


async def test_a_customer_who_did_not_agree_to_mail_still_has_the_coupon_but_no_email(
    client, admin_headers, db
):
    h, cid, email = await customer(client, marketing=False)
    await settled_order(db, cid)
    await live(client, admin_headers, qualification=ONE)
    await sweep(db)
    assert len(await wallet(client, h)) == 1
    assert await mails(db, email) == []


async def test_the_loyalty_code_works_for_nobody_else(client, admin_headers, db):
    h, cid, _ = await customer(client)
    await settled_order(db, cid)
    promo = await live(client, admin_headers, qualification=ONE)
    await sweep(db)

    other, cart, _, _, _ = await _shop(client, admin_headers, db)
    assert (await _apply(client, other, cart, promo["code"])).status_code == 422

    mine, cart, _, _, _ = await _shop(client, admin_headers, db)
    # a customer with no coupon is turned away the same way as one with a coupon of another
    assert (await _apply(client, mine, cart, promo["code"])).status_code == 422
    _ = h


async def test_a_loyalty_coupon_can_be_used_at_checkout(client, admin_headers, db):
    h, cart, addr, _, _ = await _shop(client, admin_headers, db)
    cid = UUID((await client.get(f"{C}/me", headers=h)).json()["id"])
    await settled_order(db, cid)
    promo = await live(client, admin_headers, qualification=ONE)
    await sweep(db)
    applied = await _apply(client, h, cart, promo["code"])
    assert applied.status_code == 200, applied.text[:300]
    assert applied.json()["promotion"]["discount_minor"] > 0
    order = await _checkout(client, h, cart, address_id=addr)
    assert order.status_code in (200, 201), order.text[:300]


async def test_an_ended_loyalty_promotion_issues_nothing(client, admin_headers, db):
    _, cid, _ = await customer(client)
    await settled_order(db, cid)
    await live(client, admin_headers, qualification=ONE)
    assert (await sweep(db, now() + timedelta(days=40)))["loyalty_issued"] == 0


async def test_the_birthday_reward_comes_in_the_birthday_month(client, admin_headers, db):
    h, cid, _ = await customer(client)
    other, other_id, _ = await customer(client)
    month = now().month
    (await db.get(Customer, cid)).birthday_month = month
    (await db.get(Customer, other_id)).birthday_month = month % 12 + 1
    await db.flush()
    await live(client, admin_headers, qualification={"rules": [{"type": "birthday_month"}]})
    assert (await sweep(db))["loyalty_issued"] == 1
    assert len(await wallet(client, h)) == 1 and await wallet(client, other) == []


# -- a shared code for those who qualify ----------------------------------------------------


async def test_a_qualified_code_works_for_every_customer_who_qualifies(client, admin_headers, db):
    promo = await live(client, admin_headers, audience="qualified", qualification=ONE)
    winners = []
    for _ in range(2):
        h, cart, _, _, _ = await _shop(client, admin_headers, db)
        cid = UUID((await client.get(f"{C}/me", headers=h)).json()["id"])
        await settled_order(db, cid)
        winners.append((h, cart))
    for h, cart in winners:
        r = await _apply(client, h, cart, promo["code"])
        assert r.status_code == 200, r.text[:300]
        assert [c["title"] for c in await wallet(client, h)] == ["Thank you"]

    outsider, cart, _, _, _ = await _shop(client, admin_headers, db)
    refused = await _apply(client, outsider, cart, promo["code"])
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "code_invalid"
    assert await wallet(client, outsider) == []


async def test_a_qualified_code_stops_working_when_the_customer_no_longer_qualifies(
    client, admin_headers, db
):
    h, cart, _, _, _ = await _shop(client, admin_headers, db)
    cid = UUID((await client.get(f"{C}/me", headers=h)).json()["id"])
    order = await settled_order(db, cid)
    promo = await live(client, admin_headers, audience="qualified", qualification=ONE)
    order.status = "refunded"
    await db.flush()
    assert (await _apply(client, h, cart, promo["code"])).status_code == 422


async def test_a_qualified_code_is_not_limited_by_how_many_qualify(client, admin_headers, db):
    h, cart, _, _, _ = await _shop(client, admin_headers, db)
    cid = UUID((await client.get(f"{C}/me", headers=h)).json()["id"])
    await settled_order(db, cid)
    promo = await live(client, admin_headers, audience="qualified", qualification=ONE, total_cap=1)
    assert (await _apply(client, h, cart, promo["code"])).status_code == 200
    assert (await _apply(client, h, cart, promo["code"])).status_code == 200  # same customer


# -- hidden finds ---------------------------------------------------------------------------


async def egg_for(client, admin_headers, **over) -> tuple[dict, str, str]:
    pid, (vid,) = await _product(client, admin_headers)
    rule = {"match": "all", "rules": [{"type": "purchased_product", "product_id": pid}]}
    promo = await live(
        client,
        admin_headers,
        audience="egg",
        qualification=rule,
        max_discoveries=over.pop("max_discoveries", 5),
        **over,
    )
    return promo, pid, vid


async def test_a_hidden_find_is_made_by_buying_the_product_and_comes_with_an_email(
    client, admin_headers, db
):
    promo, _, vid = await egg_for(client, admin_headers, title="A little something extra")
    h, cid, email = await customer(client)
    await settled_order(db, cid, variant_id=UUID(vid))
    _, bystander, bystander_email = await customer(client)
    await settled_order(db, bystander)

    assert (await sweep(db))["eggs_found"] == 1
    found = await wallet(client, h)
    assert [c["title"] for c in found] == ["A little something extra"]
    assert templates(await mails(db, email)) == ["egg_discovered"]
    assert await mails(db, bystander_email) == []
    assert (await sweep(db))["eggs_found"] == 0
    assert promo["audience"] == "egg"


async def test_a_hidden_find_runs_out_and_then_says_nothing(client, admin_headers, db):
    promo, _, vid = await egg_for(client, admin_headers, max_discoveries=2)
    people = []
    for _ in range(3):
        h, cid, email = await customer(client)
        await settled_order(db, cid, variant_id=UUID(vid))
        people.append((h, email))
    assert (await sweep(db))["eggs_found"] == 2
    held = [len(await wallet(client, h)) for h, _ in people]
    assert sorted(held) == [0, 1, 1]
    quiet = next(email for (h, email), n in zip(people, held, strict=True) if n == 0)
    assert await mails(db, quiet) == []

    seen = (await client.get(f"{A}/{promo['id']}/audience", headers=admin_headers)).json()
    assert (seen["discovered"], seen["discoveries_left"], seen["granted"]) == (2, 0, 2)
    assert (await sweep(db))["eggs_found"] == 0


async def test_a_hidden_find_without_a_rule_is_found_by_entering_its_code(
    client, admin_headers, db
):
    promo = await live(client, admin_headers, audience="egg", qualification=None, max_discoveries=1)
    assert (await sweep(db))["eggs_found"] == 0  # never handed out by the sweep
    first, cart1, _, _, _ = await _shop(client, admin_headers, db)
    second, cart2, _, _, _ = await _shop(client, admin_headers, db)
    ok = await _apply(client, first, cart1, promo["code"])
    assert ok.status_code == 200, ok.text[:300]
    assert len(await wallet(client, first)) == 1
    full = await _apply(client, second, cart2, promo["code"])
    assert full.status_code == 422 and full.json()["error"]["code"] == "code_invalid"
    assert await wallet(client, second) == []


async def test_entering_the_code_does_not_find_an_egg_without_earning_it(client, admin_headers, db):
    promo, _, _ = await egg_for(client, admin_headers)
    h, cart, _, _, _ = await _shop(client, admin_headers, db)
    r = await _apply(client, h, cart, promo["code"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "code_invalid"
    assert await wallet(client, h) == []


async def test_no_email_says_why_a_customer_qualified(client, admin_headers, db):
    promo, _, vid = await egg_for(client, admin_headers)
    _, cid, email = await customer(client)
    await settled_order(db, cid, variant_id=UUID(vid))
    await sweep(db)
    text = (await mails(db, email))[0]["text"]
    for hidden in ("orders_count", "qualif", "rule", "settled", "lifetime"):
        assert hidden not in text.lower()
    assert promo["code"] in text


# -- announcements --------------------------------------------------------------------------


async def test_an_announcement_goes_once_to_the_qualifying_who_agreed_to_mail(
    client, admin_headers, db
):
    ids = {}
    for name, marketing, orders in (
        ("a", True, 1),
        ("b", True, 1),
        ("c", False, 1),
        ("d", True, 0),
    ):
        _, cid, email = await customer(client, marketing=marketing)
        for _ in range(orders):
            await settled_order(db, cid)
        ids[name] = email
    promo = await live(
        client, admin_headers, audience="qualified", qualification=ONE, send_email=True
    )

    assert (await sweep(db))["announced"] == 2
    assert templates(await mails(db, ids["a"])) == ["promotion_announcement"]
    assert templates(await mails(db, ids["b"])) == ["promotion_announcement"]
    assert await mails(db, ids["c"]) == [] and await mails(db, ids["d"]) == []
    assert (await sweep(db))["announced"] == 0
    shown = (await client.get(f"{A}/{promo['id']}", headers=admin_headers)).json()
    assert shown["announced_at"] is not None


async def test_a_public_announcement_reaches_everyone_who_agreed_to_mail(client, admin_headers, db):
    _, _, yes = await customer(client)
    _, _, no = await customer(client, marketing=False)
    await live(client, admin_headers, audience="public", qualification=None, send_email=True)
    await sweep(db)
    assert templates(await mails(db, yes)) == ["promotion_announcement"]
    assert await mails(db, no) == []


async def test_the_tick_decides_whether_a_promotion_emails_its_audience(client, admin_headers, db):
    _, cid, email = await customer(client)
    await settled_order(db, cid)
    ticked = await live(
        client, admin_headers, audience="qualified", qualification=ONE, send_email=True
    )
    assert ticked["send_email"] is True
    unticked = await live(client, admin_headers, audience="qualified", qualification=ONE)
    assert unticked["send_email"] is False  # nobody is mailed unless the admin ticks it
    assert (await sweep(db))["announced"] == 1
    assert templates(await mails(db, email)) == ["promotion_announcement"]


async def test_an_open_code_is_not_emailed_unless_ticked(client, admin_headers, db):
    _, _, email = await customer(client)
    quiet = await live(client, admin_headers, audience="public", qualification=None)  # unticked
    assert quiet["send_email"] is False
    assert (await sweep(db))["announced"] == 0 and await mails(db, email) == []


async def test_a_promotion_that_starts_later_is_announced_now_and_says_when(
    client, admin_headers, db
):
    _, cid, email = await customer(client)
    await settled_order(db, cid)
    await live(
        client,
        admin_headers,
        audience="qualified",
        qualification=ONE,
        send_email=True,
        starts_at=iso(3),
        ends_at=iso(20),
    )
    assert (await sweep(db))["announced"] == 1
    text = (await mails(db, email))[0]["text"]
    assert "It starts on" in text and "and ends on" in text


async def test_an_unticked_promotion_sends_no_reminders_either(client, admin_headers, db):
    _, cid, email = await customer(client)
    await settled_order(db, cid)
    await live(
        client,
        admin_headers,
        audience="qualified",
        qualification=ONE,
        send_email=False,
        ends_at=iso(10),
    )
    assert await notices.remind_audience(db, now() + timedelta(days=6)) == 0
    assert await mails(db, email) == []


async def test_reminders_do_not_wait_for_the_announcement_to_finish(client, admin_headers, db):
    _, cid, email = await customer(client)
    await settled_order(db, cid)
    await live(
        client,
        admin_headers,
        audience="qualified",
        qualification=ONE,
        send_email=True,
        ends_at=iso(10),
    )
    assert await notices.remind_audience(db, now() + timedelta(days=6)) == 1
    assert templates(await mails(db, email)) == ["promotion_reminder"]


async def test_a_large_audience_is_announced_in_batches(client, admin_headers, db):
    emails = []
    for _ in range(3):
        _, cid, email = await customer(client)
        await settled_order(db, cid)
        emails.append(email)
    promo = await live(
        client, admin_headers, audience="qualified", qualification=ONE, send_email=True
    )
    sent = 0
    for _ in range(6):
        sent += (await notices.announce(db, now(), limit=2))["announced"]
        await db.flush()
    assert sent == 3
    row = await db.get(Promotion, UUID(promo["id"]))
    assert row is not None and row.announced_at is not None
    for email in emails:
        assert templates(await mails(db, email)) == ["promotion_announcement"]


# -- reminders ------------------------------------------------------------------------------


async def test_those_who_have_not_used_a_code_are_reminded_halfway_and_near_the_end(
    client, admin_headers, db
):
    _, waiting, waiting_mail = await customer(client)
    _, used, used_mail = await customer(client)
    _, silent, silent_mail = await customer(client, marketing=False)
    for cid in (waiting, used, silent):
        await settled_order(db, cid)
    promo = await live(
        client,
        admin_headers,
        audience="qualified",
        qualification=ONE,
        send_email=True,
        ends_at=(now() + timedelta(days=10)).isoformat(),
    )
    await sweep(db)  # the announcement
    order = await settled_order(db, used)
    db.add(
        PromotionRedemption(
            promotion_id=UUID(promo["id"]),
            customer_id=used,
            order_id=order.id,
            discount_minor=100,
            currency="USD",
            status="consumed",
        )
    )
    await db.flush()

    assert (await notices.remind_audience(db, now() + timedelta(days=2))) == 0
    assert (await notices.remind_audience(db, now() + timedelta(days=6))) == 1
    assert (await notices.remind_audience(db, now() + timedelta(days=6.5))) == 0
    assert (await notices.remind_audience(db, now() + timedelta(days=9))) == 1
    assert (await notices.remind_audience(db, now() + timedelta(days=9.5))) == 0
    assert templates(await mails(db, waiting_mail)) == [
        "promotion_announcement",
        "promotion_reminder",
        "promotion_reminder",
    ]
    assert templates(await mails(db, used_mail)) == ["promotion_announcement"]
    assert await mails(db, silent_mail) == []


async def test_a_sweep_that_was_down_sends_one_reminder_not_two(client, admin_headers, db):
    _, cid, email = await customer(client)
    await settled_order(db, cid)
    await live(
        client,
        admin_headers,
        audience="qualified",
        qualification=ONE,
        send_email=True,
        ends_at=(now() + timedelta(days=10)).isoformat(),
    )
    await sweep(db)
    assert await notices.remind_audience(db, now() + timedelta(days=9)) == 1
    assert await notices.remind_audience(db, now() + timedelta(days=9.2)) == 0
    reminders = [m for m in await mails(db, email) if m["template"] == "promotion_reminder"]
    assert len(reminders) == 1


async def test_a_short_promotion_gets_only_the_halfway_reminder(client, admin_headers, db):
    _, cid, email = await customer(client)
    await settled_order(db, cid)
    await live(
        client,
        admin_headers,
        audience="qualified",
        qualification=ONE,
        send_email=True,
        ends_at=(now() + timedelta(days=3)).isoformat(),
    )
    await sweep(db)
    assert await notices.remind_audience(db, now() + timedelta(days=2)) == 1
    assert await notices.remind_audience(db, now() + timedelta(days=2.8)) == 0
    assert len([m for m in await mails(db, email) if m["template"] == "promotion_reminder"]) == 1


async def test_a_holder_of_an_unused_coupon_is_reminded_and_a_used_one_is_not(
    client, admin_headers, db
):
    _, keeps, keeps_mail = await customer(client)
    _, spends, spends_mail = await customer(client)
    for cid in (keeps, spends):
        await settled_order(db, cid)
    promo = await live(
        client, admin_headers, qualification=ONE, ends_at=(now() + timedelta(days=10)).isoformat()
    )
    await sweep(db)
    grant = (
        await db.execute(
            select(PromotionGrant).where(
                PromotionGrant.promotion_id == UUID(promo["id"]),
                PromotionGrant.customer_id == spends,
            )
        )
    ).scalar_one()
    grant.status = "used"
    await db.flush()

    assert await notices.remind_coupon_holders(db, now() + timedelta(days=1)) == 0
    assert await notices.remind_coupon_holders(db, now() + timedelta(days=6)) == 1
    assert await notices.remind_coupon_holders(db, now() + timedelta(days=6.2)) == 0
    assert await notices.remind_coupon_holders(db, now() + timedelta(days=9)) == 1
    assert [m["template"] for m in await mails(db, keeps_mail)].count("promotion_reminder") == 2
    assert "promotion_reminder" not in templates(await mails(db, spends_mail))


async def test_every_notice_is_recorded_once_per_stage(client, admin_headers, db):
    _, cid, _ = await customer(client)
    await settled_order(db, cid)
    promo = await live(
        client, admin_headers, audience="qualified", qualification=ONE, send_email=True
    )
    await sweep(db)
    await sweep(db)
    count = await db.scalar(
        select(func.count())
        .select_from(PromotionNotice)
        .where(PromotionNotice.promotion_id == UUID(promo["id"]))
    )
    assert count == 1


# -- what the admin sees --------------------------------------------------------------------


async def test_the_admin_sees_who_qualifies_before_and_after_activating_and_who_used_it(
    client, admin_headers, db
):
    shoppers = []
    for _ in range(2):
        h, cart, addr, _, _ = await _shop(client, admin_headers, db)
        cid = UUID((await client.get(f"{C}/me", headers=h)).json()["id"])
        await settled_order(db, cid)
        shoppers.append((h, cart, addr))
    await client.patch(
        f"{C}/me/preferences", json={"marketing_emails": True}, headers=shoppers[0][0]
    )
    _, nobody, _ = await customer(client)
    await customer(client, marketing=False)
    _ = nobody

    made = await create(client, admin_headers, audience="qualified", qualification=ONE)
    assert made.status_code == 201
    pid = made.json()["id"]
    before = (await client.get(f"{A}/{pid}/audience", headers=admin_headers)).json()
    assert before["state"] == "draft" and before["qualifying_now"] == 2
    assert before["emailable"] == 1 and before["redeemed"] == 0

    await client.post(f"{A}/{pid}/activate", headers=admin_headers)
    code = made.json()["code"]
    h, cart, addr = shoppers[0]
    assert (await _apply(client, h, cart, code)).status_code == 200
    order = await _checkout(client, h, cart, address_id=addr)
    assert order.status_code in (200, 201), order.text[:300]
    paid = await _pay(client, h, order.json()["id"])
    assert paid.status_code == 201, paid.text[:300]

    after = (await client.get(f"{A}/{pid}/audience", headers=admin_headers)).json()
    assert after["state"] == "live" and after["qualifying_now"] == 2
    assert (after["granted"], after["redeemed"], after["held"]) == (1, 1, 0)


async def test_the_admin_numbers_for_a_public_code(client, admin_headers):
    await customer(client)
    made = await live(client, admin_headers, audience="public", qualification=None)
    seen = (await client.get(f"{A}/{made['id']}/audience", headers=admin_headers)).json()
    assert seen["qualifying_now"] is None and seen["emailable"] >= 1
    assert seen["discovered"] is None and seen["discoveries_left"] is None


async def test_the_rules_never_reach_a_customer(client, admin_headers, db):
    h, cid, _ = await customer(client)
    await settled_order(db, cid)
    await live(client, admin_headers, qualification=ONE)
    await sweep(db)
    text = (await client.get(W, headers=h)).text
    for hidden in ("qualification", "orders_count", "max_discoveries", "send_email"):
        assert hidden not in text


# -- the birthday month ---------------------------------------------------------------------


async def test_the_birthday_month_is_set_on_the_profile_with_its_purpose_stated(client):
    h, _, _ = await customer(client)
    before = (await client.get(f"{C}/me", headers=h)).json()
    assert before["birthday_month"] is None and before["birthday_can_change_after"] is None
    assert "reward" in before["birthday_notice"].lower()
    r = await client.patch(f"{C}/me/preferences", json={"birthday_month": 7}, headers=h)
    assert r.status_code == 200, r.text[:300]
    assert r.json()["birthday_month"] == 7 and r.json()["birthday_can_change_after"] is not None


@pytest.mark.parametrize("month", [0, 13, -1, "july", 7.5])
async def test_only_a_real_month_is_accepted(client, month):
    h, _, _ = await customer(client)
    r = await client.patch(f"{C}/me/preferences", json={"birthday_month": month}, headers=h)
    assert r.status_code == 422


async def test_the_birthday_month_changes_once_a_year(client, db):
    h, cid, _ = await customer(client)
    await client.patch(f"{C}/me/preferences", json={"birthday_month": 7}, headers=h)
    locked = await client.patch(f"{C}/me/preferences", json={"birthday_month": 8}, headers=h)
    assert locked.status_code == 409 and locked.json()["error"]["code"] == "birthday_locked"
    assert "can_change_after" in locked.json()["error"]["meta"]
    same = await client.patch(f"{C}/me/preferences", json={"birthday_month": 7}, headers=h)
    assert same.status_code == 200

    row = await db.get(Customer, cid)
    row.birthday_set_at = now() - timedelta(days=366)
    await db.flush()
    again = await client.patch(f"{C}/me/preferences", json={"birthday_month": 8}, headers=h)
    assert again.status_code == 200 and again.json()["birthday_month"] == 8


async def test_clearing_the_birthday_is_always_allowed_but_does_not_reset_the_lock(client):
    h, _, _ = await customer(client)
    await client.patch(f"{C}/me/preferences", json={"birthday_month": 7}, headers=h)
    cleared = await client.patch(f"{C}/me/preferences", json={"birthday_month": None}, headers=h)
    assert cleared.status_code == 200 and cleared.json()["birthday_month"] is None
    retry = await client.patch(f"{C}/me/preferences", json={"birthday_month": 9}, headers=h)
    assert retry.status_code == 409


async def test_other_preferences_leave_the_birthday_alone(client):
    h, _, _ = await customer(client)
    await client.patch(f"{C}/me/preferences", json={"birthday_month": 7}, headers=h)
    r = await client.patch(f"{C}/me/preferences", json={"marketing_emails": False}, headers=h)
    assert r.status_code == 200 and r.json()["birthday_month"] == 7


async def test_deleting_the_account_clears_the_birthday_and_the_export_includes_it(client, db):
    h, cid, _ = await customer(client)
    await client.patch(f"{C}/me/preferences", json={"birthday_month": 7}, headers=h)
    export = await client.post(f"{C}/me/export", json={"password": "correct-horse-12"}, headers=h)
    assert export.status_code == 200, export.text[:300]
    assert export.json()["profile"]["birthday_month"] == 7
    gone = await client.post(
        f"{C}/me/deletion", json={"password": "correct-horse-12", "confirm": True}, headers=h
    )
    assert gone.status_code in (200, 204), gone.text[:300]
    row = await db.get(Customer, cid)
    await db.refresh(row)
    assert row.birthday_month is None and row.deleted_at is not None


# -- the sweep, the schedule and the money --------------------------------------------------


async def test_the_serverless_mirror_and_schedule_for_the_rewards_sweep(client, monkeypatch):
    import inspect

    from workers import scheduler
    from workers.taskiq_app import broker
    from workers.tasks import sync

    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    assert broker.find_task("sync.promotion_rewards") is sync.promotion_rewards
    assert 'sync.promotion_rewards.schedule_by_cron(source, "3,18,33,48 * * * *")' in (
        inspect.getsource(scheduler.main)
    )
    assert (await client.post("/internal/sync/promotion-rewards")).status_code == 401
    ok = await client.post(
        "/internal/sync/promotion-rewards", headers={"X-Task-Secret": "pull-secret-for-tests"}
    )
    assert ok.status_code == 200
    assert set(ok.json()) == {
        "announced",
        "loyalty_issued",
        "eggs_found",
        "reminders",
        "holds_released",
    }


async def test_an_order_keeps_its_worth_in_dollars_whatever_currency_it_was_paid_in(
    client, admin_headers, db
):
    await _set_rate(client, admin_headers, "EUR", "0.9", 1)
    h, cart, addr, _, _ = await _shop(client, admin_headers, db, price=5000, cost=500)
    placed = await _checkout(client, h, cart, address_id=addr, currency="EUR")
    assert placed.status_code in (200, 201), placed.text[:300]
    order = await db.get(Order, UUID(placed.json()["id"]))
    assert order is not None and order.currency == "EUR"
    assert order.total_usd_minor == int(order.total_minor * 10 / 9)
    assert order.total_usd_minor > order.total_minor


async def test_an_admin_price_override_moves_the_dollar_worth_with_it(client, admin_headers, db):
    from tests.support import make_order, register

    h = await register(client)
    order = await make_order(client, h, admin_headers)
    r = await client.post(
        f"/api/v1/admin/orders/{order['id']}/override-total",
        json={"new_total_minor": 1000, "reason": "goodwill discount", "confirmed": True},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text[:300]
    row = await db.get(Order, UUID(order["id"]))
    assert row is not None
    await db.refresh(row)
    assert row.total_minor == 1000 and row.total_usd_minor == 1000


async def test_body_defaults_are_a_loyalty_percent_code():
    made = body()
    assert made["audience"] == "loyalty" and made["qualification"]["rules"][0]["min"] == 2
