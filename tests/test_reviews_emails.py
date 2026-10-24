"""The review emails and the jobs behind them: the request a week after delivery, the one
reminder, the thank-you, the choices that switch them off, and the nightly repair of counters."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update

from domains.catalog.models import Product
from domains.ops.models import TaskOutbox
from domains.reviews import sweeps
from domains.reviews.models import Review, ReviewRequest, ReviewStatus
from tests.reviews_support import (
    R,
    delivered_order,
    product_in_sizes,
    products,
    rating_of,
    review_body,
    shopper,
)
from tests.rewards_support import C

PREFS = f"{C}/me/email-preferences"
NOW = datetime.now(UTC)
AFFIRMING = (
    "good choice",
    "sound choice",
    "chose well",
    "good call",
    "good decision",
    "good way",
    "a good one",
    "worth feeling good",
    "worth the wait",
    "how a good purchase is made",
)
SELLING_WORDS = ("sale", "% off", "save ", "offer", "deal", "buy ", "shop now", "you might like")


async def sent(db, template: str, to_email: str | None = None) -> list[dict]:
    rows = (
        await db.execute(select(TaskOutbox).where(TaskOutbox.task_name == "notify.send_email"))
    ).scalars()
    found = [r.payload for r in rows if r.payload["template"] == template]
    return found if to_email is None else [m for m in found if m["to_email"] == to_email]


async def email_of(client, h) -> str:
    return (await client.get(f"{C}/me", headers=h)).json()["email"]


async def sweep(db, at=None) -> dict:
    report = await sweeps.run_requests(db, at or datetime.now(UTC))
    await db.flush()
    return report


# -- the request ----------------------------------------------------------------------------------


async def test_the_request_goes_out_a_week_after_delivery_and_not_before(client, admin_headers, db):
    (a, b) = await products(client, admin_headers, 2)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await delivered_order(db, cid, [a[1], b[1]], days_ago=6)
    assert (await sweep(db))["review_requests"] == 0
    await db.execute(update(ReviewRequest).values(opens_at=NOW - timedelta(days=8)))
    await db.flush()
    assert (await sweep(db))["review_requests"] == 1
    (mail,) = await sent(db, "review_request", email)
    assert "Tee" in mail["text"] and "Stop review emails" in mail["text"]
    assert mail["unsubscribe_url"] is None or "token=" in mail["unsubscribe_url"]
    assert (await sweep(db))["review_requests"] == 0  # once per order
    assert len(await sent(db, "review_request", email)) == 1


async def test_the_request_offers_nothing_and_recommends_nothing(client, admin_headers, db):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await delivered_order(db, cid, [a[1]], days_ago=8)
    await sweep(db)
    (mail,) = await sent(db, "review_request", email)
    for word in SELLING_WORDS:
        assert word not in (mail["text"] + mail["html"]).lower(), word


async def test_only_unreviewed_products_are_listed(client, admin_headers, db):
    (a, b) = await products(client, admin_headers, 2)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await delivered_order(db, cid, [a[1], b[1]], days_ago=8)
    await client.post(R, json=review_body(a[0]), headers=h)
    await db.execute(
        update(Product).where(Product.id == UUID(a[0])).values(title="Already Reviewed Mug")
    )
    await db.flush()
    await sweep(db)
    (mail,) = await sent(db, "review_request", email)
    assert "Already Reviewed Mug" not in mail["text"]


async def test_a_product_in_two_sizes_is_listed_once(client, admin_headers, db):
    pid, (small, large) = await product_in_sizes(client, admin_headers)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await delivered_order(db, cid, [small, large], days_ago=8)
    await db.execute(update(Product).where(Product.id == UUID(pid)).values(title="Twin Size Tee"))
    await db.flush()
    await sweep(db)
    (mail,) = await sent(db, "review_request", email)
    assert mail["text"].count("Twin Size Tee") == 1


async def test_a_fully_reviewed_order_gets_no_request_and_is_not_asked_again(
    client, admin_headers, db
):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [a[1]], days_ago=8)
    await client.post(R, json=review_body(a[0]), headers=h)
    report = await sweep(db)
    assert report["review_requests"] == 0 and report["skipped"] == 1
    assert (await sweep(db))["skipped"] == 0  # decided once


async def test_a_customer_who_turned_review_mail_off_is_not_emailed_or_retried(
    client, admin_headers, db
):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    assert (await client.patch(PREFS, json={"reviews": False}, headers=h)).status_code == 200
    await delivered_order(db, cid, [a[1]], days_ago=8)
    assert (await sweep(db))["review_requests"] == 0
    assert await sent(db, "review_request", email) == []
    assert (await sweep(db))["skipped"] == 0


async def test_cancelled_orders_and_deleted_accounts_are_not_asked(client, admin_headers, db):
    from domains.customers.models import Customer
    from domains.orders.models import OrderStatus

    (a, b) = await products(client, admin_headers, 2)
    _, cid = await shopper(client)
    _, cid2 = await shopper(client)
    await delivered_order(db, cid, [a[1]], days_ago=8, status=OrderStatus.REFUNDED)
    await delivered_order(db, cid2, [b[1]], days_ago=8)
    await db.execute(update(Customer).where(Customer.id == cid2).values(deleted_at=NOW))
    await db.flush()
    report = await sweep(db)
    assert report["review_requests"] == 0 and report["skipped"] == 2


# -- the reminder ---------------------------------------------------------------------------------


async def test_one_reminder_follows_if_something_is_still_unreviewed(client, admin_headers, db):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await delivered_order(db, cid, [a[1]], days_ago=8)
    await sweep(db)
    assert (await sweep(db, NOW + timedelta(days=10)))["review_reminders"] == 0  # day 18
    await db.execute(
        update(ReviewRequest).values(
            opens_at=NOW - timedelta(days=31), request_handled_at=NOW - timedelta(days=24)
        )
    )
    await db.flush()
    report = await sweep(db, NOW + timedelta(days=22))
    assert report["review_reminders"] == 1
    (mail,) = await sent(db, "review_reminder", email)
    assert "Tee" in mail["text"]
    assert (await sweep(db, NOW + timedelta(days=23)))["review_reminders"] == 0


async def test_a_reminder_is_not_sent_the_same_run_as_the_request(client, admin_headers, db):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await delivered_order(db, cid, [a[1]], days_ago=35)  # a sweep that was down for weeks
    report = await sweep(db)
    assert report["review_requests"] == 1 and report["review_reminders"] == 0
    assert await sent(db, "review_reminder", email) == []


async def test_no_reminder_once_the_customer_has_reviewed(client, admin_headers, db):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [a[1]], days_ago=8)
    await sweep(db)
    await client.post(R, json=review_body(a[0]), headers=h)
    await db.execute(
        update(ReviewRequest).values(
            opens_at=NOW - timedelta(days=31), request_handled_at=NOW - timedelta(days=24)
        )
    )
    await db.flush()
    assert (await sweep(db))["review_reminders"] == 0


async def test_nothing_is_sent_after_the_window_has_closed(client, admin_headers, db):
    (a,) = await products(client, admin_headers)
    _, cid = await shopper(client)
    await delivered_order(db, cid, [a[1]], days_ago=65)
    report = await sweep(db)
    assert report["review_requests"] == 0 and report["review_reminders"] == 0


# -- the thank-you --------------------------------------------------------------------------------


async def test_the_thank_you_sells_nothing(client, admin_headers, db):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await delivered_order(db, cid, [a[1]])
    await client.post(R, json=review_body(a[0], 5), headers=h)
    (mail,) = await sent(db, "review_thanks", email)
    for word in (*SELLING_WORDS, "discount", "coupon", "% off", "recommend"):
        assert word not in (mail["text"] + mail["html"]).lower(), word
    assert "Stop review emails" in mail["text"]


async def test_one_thank_you_per_submission_and_a_bulk_call_sends_one(client, admin_headers, db):
    (a, b) = await products(client, admin_headers, 2)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    order = await delivered_order(db, cid, [a[1], b[1]])
    await client.post(
        f"{R}/bulk",
        json={"order_id": str(order.id), "reviews": [review_body(a[0]), review_body(b[0], 4)]},
        headers=h,
    )
    assert len(await sent(db, "review_thanks", email)) == 1


async def test_the_thank_you_respects_the_reviews_choice(client, admin_headers, db):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await client.patch(PREFS, json={"reviews": False}, headers=h)
    await delivered_order(db, cid, [a[1]])
    assert (await client.post(R, json=review_body(a[0]), headers=h)).status_code == 201
    assert await sent(db, "review_thanks", email) == []


async def test_the_emailed_review_notice_always_reaches_the_customer(client, admin_headers, db):
    from domains.orders.models import OrderItem

    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await client.patch(PREFS, json={"reviews": False}, headers=h)
    order = await delivered_order(db, cid, [a[1]])
    item = (
        (await db.execute(select(OrderItem.id).where(OrderItem.order_id == order.id)))
        .scalars()
        .first()
    )
    r = await client.post(
        "/api/v1/admin/reviews/inject",
        json={
            "order_item_id": str(item),
            "rating": 5,
            "body": "Sent to us by email: the print is lovely and the fabric is soft.",
            "note": "email from the customer",
            "customer_consented": True,
        },
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text[:300]
    (mail,) = await sent(db, "review_added", email)
    assert mail["unsubscribe_url"] is None


# -- delivery opens the window --------------------------------------------------------------------


async def test_marking_an_order_delivered_opens_a_window_for_each_product(
    client, db, admin_headers, scripted
):
    from domains.fulfillment import service as fulfillment_service
    from domains.fulfillment.models import Fulfillment
    from tests.support import register
    from tests.test_order_hold import _aware, _paid, _row

    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    due = _aware((await _row(db, order["id"])).fulfillment_release_at)
    await fulfillment_service.release_order(db, UUID(order["id"]), due + timedelta(minutes=1))
    fulfillment = (await db.execute(select(Fulfillment))).scalar_one()

    async def update_to(status):
        await fulfillment_service.apply_update(
            db,
            fulfillment.provider,
            fulfillment.provider_order_id,
            status,
            actor="provider:test",
            tracking_number="TRK1",
            carrier="DHL",
        )

    await update_to("shipped")
    assert await db.scalar(select(func.count()).select_from(ReviewRequest)) == 0
    await update_to("delivered")
    (request,) = (await db.execute(select(ReviewRequest))).scalars().all()
    span = request.expires_at.replace(tzinfo=UTC) - request.opens_at.replace(tzinfo=UTC)
    assert span == timedelta(days=60) and str(request.order_id) == order["id"]
    await update_to("delivered")  # a repeated provider message does not open it twice
    assert await db.scalar(select(func.count()).select_from(ReviewRequest)) == 1


# -- the nightly repair ---------------------------------------------------------------------------


async def test_the_nightly_pass_repairs_drifted_counters_and_leaves_good_ones(
    client, admin_headers, db
):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [a[1]])
    created = (await client.post(R, json=review_body(a[0], 4), headers=h)).json()
    await client.post(
        f"/api/v1/admin/reviews/{created['id']}/moderate",
        json={"to_status": "approved"},
        headers=admin_headers,
    )
    assert (await sweeps.run_reconcile(db))["repaired"] == 0
    await db.execute(update(Product).where(Product.id == UUID(a[0])).values(rating_5_count=7))
    await db.flush()
    assert (await rating_of(db, a[0]))[1] == 8
    report = await sweeps.run_reconcile(db)
    assert report["repaired"] == 1
    assert await rating_of(db, a[0]) == (4.0, 1)
    assert (await sweeps.run_reconcile(db))["repaired"] == 0
    review = (await db.execute(select(Review))).scalar_one()
    assert review.status == ReviewStatus.APPROVED


# -- the thank-you wording ------------------------------------------------------------------------


def _compose(seed, ratings=(5,), titles=("Sunset Tee",)):
    from domains.reviews import thanks_copy

    return thanks_copy.compose(
        seed=seed, name="Ada", titles=list(titles), order_number="P-1", ratings=list(ratings)
    )


def test_each_kind_of_review_has_at_least_ten_versions_to_choose_from():
    from domains.reviews import thanks_copy

    for tone in ("positive", "critical"):
        assert len(thanks_copy.pool(tone)) >= 10, tone


def test_different_reviews_get_different_wording_and_one_review_always_gets_the_same():
    for rating in (5, 1):
        seen = {_compose(f"review-{i}", (rating,))[1][1] for i in range(300)}
        assert len(seen) >= 10, rating
    assert _compose("review-7") == _compose("review-7")


def test_a_good_review_is_told_it_was_a_good_choice_and_a_critical_one_never_is():
    from domains.reviews import thanks_copy

    assert thanks_copy.tone_for([5]) == "positive" and thanks_copy.tone_for([3, 4]) == "positive"
    assert thanks_copy.tone_for([3]) == "critical" and thanks_copy.tone_for([1, 5, 2]) == "critical"
    for version in thanks_copy.pool("positive"):
        assert any(w in " ".join(version.lines).lower() for w in AFFIRMING), version.subject
    critical_text = " ".join(
        " ".join(v.lines) + v.subject for v in thanks_copy.pool("critical")
    ).lower()
    for word in (*AFFIRMING, "glad", "went the way", "lovely", "happy to be part"):
        assert word not in critical_text, word
    assert all("support" in " ".join(v.lines).lower() for v in thanks_copy.pool("critical"))


def test_every_version_is_filled_in_and_sells_nothing_and_flatters_no_one():
    from domains.reviews import thanks_copy

    banned = (
        "print on demand",
        "print-on-demand",
        "printed to order",
        "printed after",
        "made to order",
        "printify",
        "printful",
        "discount",
        "coupon",
        "% off",
        "sale",
        "offer",
        "deal",
        "buy ",
        "shop now",
        "recommend",
        "you might like",
        "next order",
        "amazing",
        "awesome",
        "incredible",
        "best customer",
        "wonderful person",
        "so smart",
        "great taste",
        "excellent taste",
        chr(0x2014),
    )
    for version in thanks_copy.VERSIONS:
        rating = 5 if version.tone == "positive" else 1
        for titles in (["Sunset Tee"], ["Sunset Tee", "Dusk Poster"], ["A", "B", "C", "D"]):
            subject, lines = _compose("x", (rating,), titles)
            for subject, lines in [
                thanks_copy.compose(
                    seed=str(i), name="Ada", titles=titles, order_number="P-1", ratings=[rating]
                )
                for i in range(40)
            ]:
                text = (subject + " " + " ".join(lines)).lower()
                assert "{" not in text and "}" not in text
                assert not any(word in text for word in banned), (version.subject, text)
    one = (
        thanks_copy.VERSIONS[4]
        .lines[1]
        .format(name="Ada", product="A and B", order="P-1", was="were")
    )
    assert one.startswith("A and B were chosen with a person or a moment in mind")


async def test_the_sent_thank_you_for_a_good_review_affirms_the_choice(client, admin_headers, db):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await delivered_order(db, cid, [a[1]])
    await client.post(R, json=review_body(a[0], 5), headers=h)
    (mail,) = await sent(db, "review_thanks", email)
    assert "Hi Ada" in mail["text"] and "{" not in mail["subject"] + mail["text"]
    assert any(w in mail["text"].lower() for w in AFFIRMING)
    assert "support" not in mail["text"].lower()


async def test_the_sent_thank_you_for_a_critical_review_is_honest_and_points_to_support(
    client, admin_headers, db
):
    (a,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    email = await email_of(client, h)
    await delivered_order(db, cid, [a[1]])
    await client.post(R, json=review_body(a[0], 1), headers=h)
    (mail,) = await sent(db, "review_thanks", email)
    assert "support" in mail["text"].lower() and "glad" not in mail["text"].lower()
