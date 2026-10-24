"""Verified-buyer reviews: who may write one, the 60 day window, the one edit, and what is shown."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update

from domains.reviews.models import Review, ReviewEvent, ReviewRequest, ReviewStatus
from tests.reviews_support import (
    GOOD,
    R,
    delivered_order,
    name_customer,
    product_in_sizes,
    products,
    rating_of,
    review_body,
    shopper,
)


async def write(client, h, product_id, rating=5, **over):
    return await client.post(R, json=review_body(product_id, rating, **over), headers=h)


# -- who may review -------------------------------------------------------------------------------


async def test_a_buyer_of_a_delivered_order_can_review_and_it_waits_for_a_check(
    client, admin_headers, db
):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid])
    r = await write(client, h, pid, 4, title="Lovely")
    assert r.status_code == 201, r.text[:300]
    body = r.json()
    assert body["status"] == "pending" and body["rating"] == 4 and body["can_edit"] is True
    assert body["edit_used"] is False and body["bulk_checkout"] is False
    assert await rating_of(db, pid) == (None, 0)  # not public, not counted


async def test_someone_who_never_bought_it_is_told_there_is_nothing_to_review(
    client, admin_headers, db
):
    ((pid, _),) = await products(client, admin_headers)
    h, _ = await shopper(client)
    r = await write(client, h, pid)
    assert r.status_code == 404 and r.json()["error"]["code"] == "review_target_not_found"


async def test_someone_elses_order_gives_the_same_answer(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    _, owner = await shopper(client)
    other, _ = await shopper(client)
    await delivered_order(db, owner, [vid])
    r = await write(client, other, pid)
    assert r.status_code == 404 and r.json()["error"]["code"] == "review_target_not_found"


async def test_an_order_that_was_not_delivered_has_no_review_window(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid], fulfillment=None, open_window=False)
    assert (await write(client, h, pid)).status_code == 404


async def test_a_cancelled_or_refunded_order_cannot_be_reviewed(client, admin_headers, db):
    from domains.orders.models import OrderStatus

    ((pid, vid), (pid2, vid2)) = await products(client, admin_headers, 2)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid], status=OrderStatus.REFUNDED)
    await delivered_order(db, cid, [vid2], status=OrderStatus.CANCELLED)
    for product in (pid, pid2):
        r = await write(client, h, product)
        assert r.status_code == 409 and r.json()["error"]["code"] == "review_order_not_eligible"


async def test_one_review_per_product_even_across_two_orders(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid], days_ago=30)
    await delivered_order(db, cid, [vid], days_ago=2)
    assert (await write(client, h, pid)).status_code == 201
    again = await write(client, h, pid, 1)
    assert again.status_code == 409 and again.json()["error"]["code"] == "review_exists"


# -- the 60 day window ----------------------------------------------------------------------------


async def test_the_window_is_sixty_days_from_delivery(client, admin_headers, db):
    ((pid, vid), (pid2, vid2)) = await products(client, admin_headers, 2)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid], days_ago=59)
    await delivered_order(db, cid, [vid2], days_ago=61)
    assert (await write(client, h, pid)).status_code == 201
    late = await write(client, h, pid2)
    assert late.status_code == 409 and late.json()["error"]["code"] == "review_window_closed"


async def test_a_second_delivery_of_the_same_product_reopens_the_window(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid], days_ago=90)
    assert (await write(client, h, pid)).status_code == 409
    await delivered_order(db, cid, [vid], days_ago=3)
    assert (await write(client, h, pid)).status_code == 201


async def test_the_requests_list_shows_only_what_can_still_be_reviewed(client, admin_headers, db):
    (a, b, c) = await products(client, admin_headers, 3)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [a[1]], days_ago=10)
    await delivered_order(db, cid, [b[1]], days_ago=70)
    await delivered_order(db, cid, [c[1]], days_ago=5)
    await write(client, h, c[0])  # already reviewed
    body = (await client.get(f"{R}/requests", headers=h)).json()
    assert body["total"] == 1
    (order,) = body["items"]
    assert [i["product_id"] for i in order["items"]] == [a[0]]
    assert 49 <= order["items"][0]["days_left"] <= 50


async def test_two_sizes_of_one_product_are_listed_once_in_an_order(client, admin_headers, db):
    pid, (small, large) = await product_in_sizes(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [small, large], days_ago=3)
    body = (await client.get(f"{R}/requests", headers=h)).json()
    assert body["total"] == 1
    (order,) = body["items"]
    assert [i["product_id"] for i in order["items"]] == [pid]
    assert order["bulk_checkout"] is False  # one product, however many lines it took


async def test_the_requests_pages_and_total_count_products(client, admin_headers, db):
    pid_a, (a_small, a_large) = await product_in_sizes(client, admin_headers)
    ((pid_b, vid_b),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [a_small, a_large, vid_b], days_ago=3)
    seen = []
    for page in (1, 2):
        body = (
            await client.get(f"{R}/requests", params={"page": page, "page_size": 1}, headers=h)
        ).json()
        assert body["total"] == 2 and body["pages"] == 2
        seen += [i["product_id"] for o in body["items"] for i in o["items"]]
    assert sorted(seen) == sorted([pid_a, pid_b])
    empty = (
        await client.get(f"{R}/requests", params={"page": 3, "page_size": 1}, headers=h)
    ).json()
    assert empty["items"] == []


async def test_the_listed_request_is_the_one_that_closes_last(client, admin_headers, db):
    _pid, (small, large) = await product_in_sizes(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [small, large], days_ago=1)
    soon, later = (await db.execute(select(ReviewRequest))).scalars().all()
    soon.expires_at = datetime.now(UTC) + timedelta(days=5)
    later.expires_at = datetime.now(UTC) + timedelta(days=40)
    await db.flush()
    (order,) = (await client.get(f"{R}/requests", headers=h)).json()["items"]
    (item,) = order["items"]
    assert 39 <= item["days_left"] <= 40


async def test_a_product_bought_twice_is_listed_in_each_order_until_it_is_reviewed(
    client, admin_headers, db
):
    pid, (small, large) = await product_in_sizes(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [small], days_ago=5)
    await delivered_order(db, cid, [large], days_ago=2)
    body = (await client.get(f"{R}/requests", headers=h)).json()
    assert body["total"] == 2 and len(body["items"]) == 2
    assert (await write(client, h, pid)).status_code == 201
    body = (await client.get(f"{R}/requests", headers=h)).json()
    assert body["total"] == 0 and body["items"] == []


# -- what is stored -------------------------------------------------------------------------------


async def test_the_shown_name_is_first_name_and_last_initial(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await name_customer(db, cid, "Ada", "Lovelace")
    await delivered_order(db, cid, [vid])
    await write(client, h, pid)
    review = (await db.execute(select(Review))).scalar_one()
    assert review.author_name == "Ada L."
    await name_customer(db, cid, None, None)


async def test_a_customer_with_no_name_is_a_verified_buyer(client, admin_headers, db):
    from domains.reviews.rules import public_name

    assert public_name(None, None) == "Verified buyer"
    assert public_name("Ada", None) == "Ada"
    assert public_name("  ada ", " lovelace") == "ada L."
    assert public_name("", "Lovelace") == "Verified buyer"


async def test_links_and_blocked_words_flag_a_review_but_do_not_reject_it(
    client, admin_headers, db
):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid])
    r = await write(client, h, pid, body="Great, visit www.cheap-deals.shop for casino bonuses!")
    assert r.status_code == 201 and r.json()["status"] == "pending"
    flags = (await db.execute(select(Review.flag_reasons))).scalar_one()
    assert flags == ["blocked_term", "contains_link"]


async def test_input_limits_are_enforced(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid])
    for bad in (
        {"rating": 0},
        {"rating": 6},
        {"body": "too short"},
        {"body": "x" * 2001},
        {"title": "t" * 121},
        {"photos": ["x"]},
    ):
        r = await client.post(R, json={**review_body(pid), **bad}, headers=h)
        assert r.status_code == 422, bad
    assert (await db.execute(select(Review))).first() is None


async def test_writes_need_a_customer_sign_in(client, admin_headers):
    ((pid, _),) = await products(client, admin_headers)
    assert (await client.post(R, json=review_body(pid))).status_code == 401
    assert (await client.get(f"{R}/mine")).status_code == 401


# -- bulk checkout --------------------------------------------------------------------------------


async def test_bulk_review_stores_each_product_on_its_own_with_the_bulk_flag(
    client, admin_headers, db
):
    (a, b, c) = await products(client, admin_headers, 3)
    h, cid = await shopper(client)
    order = await delivered_order(db, cid, [a[1], b[1], c[1]])
    r = await client.post(
        f"{R}/bulk",
        json={"order_id": str(order.id), "reviews": [review_body(a[0], 5), review_body(b[0], 3)]},
        headers=h,
    )
    assert r.status_code == 200, r.text[:300]
    assert [i["result"] for i in r.json()["items"]] == ["created", "created"]
    rows = (await db.execute(select(Review).order_by(Review.rating))).scalars().all()
    assert [x.rating for x in rows] == [3, 5] and all(x.bulk_checkout for x in rows)
    assert len({x.product_id for x in rows}) == 2


async def test_a_single_product_order_is_not_a_bulk_checkout(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid])
    await write(client, h, pid)
    assert (await db.execute(select(Review.bulk_checkout))).scalar_one() is False


async def test_one_bad_product_in_a_bulk_call_does_not_block_the_rest(client, admin_headers, db):
    (a, b) = await products(client, admin_headers, 2)
    (outsider,) = await products(client, admin_headers, 1)
    h, cid = await shopper(client)
    order = await delivered_order(db, cid, [a[1], b[1]])
    await write(client, h, a[0])  # a is already reviewed
    r = await client.post(
        f"{R}/bulk",
        json={
            "order_id": str(order.id),
            "reviews": [review_body(a[0]), review_body(outsider[0]), review_body(b[0], 2)],
        },
        headers=h,
    )
    assert [i["result"] for i in r.json()["items"]] == [
        "review_exists",
        "review_target_not_found",
        "created",
    ]


async def test_bulk_on_someone_elses_order_is_not_found(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    _, owner = await shopper(client)
    other, _ = await shopper(client)
    order = await delivered_order(db, owner, [vid])
    r = await client.post(
        f"{R}/bulk", json={"order_id": str(order.id), "reviews": [review_body(pid)]}, headers=other
    )
    assert r.status_code == 404 and r.json()["error"]["code"] == "review_target_not_found"


async def test_a_bulk_call_naming_a_product_twice_is_refused(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    order = await delivered_order(db, cid, [vid])
    r = await client.post(
        f"{R}/bulk",
        json={"order_id": str(order.id), "reviews": [review_body(pid), review_body(pid, 1)]},
        headers=h,
    )
    assert r.status_code == 422


# -- the one edit ---------------------------------------------------------------------------------


async def test_the_customer_can_edit_once_and_then_must_contact_support(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid])
    created = (await write(client, h, pid, 3)).json()
    first = await client.patch(
        f"{R}/{created['id']}",
        json={"rating": 5, "body": GOOD + " Even better after a wash."},
        headers=h,
    )
    assert first.status_code == 200, first.text[:300]
    assert (
        first.json()["rating"] == 5 and first.json()["edit_used"] and not first.json()["can_edit"]
    )
    second = await client.patch(f"{R}/{created['id']}", json={"rating": 1}, headers=h)
    assert second.status_code == 409 and second.json()["error"]["code"] == "review_edit_used"
    assert "support" in second.json()["error"]["message"].lower()


async def test_the_edit_window_is_fourteen_days(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid])
    created = (await write(client, h, pid)).json()
    await db.execute(update(Review).values(edit_until=datetime.now(UTC) - timedelta(minutes=1)))
    await db.flush()
    db.expire_all()
    r = await client.patch(f"{R}/{created['id']}", json={"rating": 2}, headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "review_edit_window_closed"
    mine = (await client.get(f"{R}/mine", headers=h)).json()["items"][0]
    assert mine["can_edit"] is False and mine["edit_used"] is False
    assert (await db.execute(select(Review.edit_count))).scalar_one() == 0


async def test_edit_deadline_is_set_fourteen_days_after_submitting(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid])
    await write(client, h, pid)
    review = (await db.execute(select(Review))).scalar_one()
    gap = review.edit_until.replace(tzinfo=UTC) - review.submitted_at.replace(tzinfo=UTC)
    assert gap == timedelta(days=14)


async def test_nobody_else_can_edit_a_review_and_a_hidden_one_cannot_be_edited(
    client, admin_headers, db
):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    other, _ = await shopper(client)
    await delivered_order(db, cid, [vid])
    created = (await write(client, h, pid)).json()
    r = await client.patch(f"{R}/{created['id']}", json={"rating": 1}, headers=other)
    assert r.status_code == 404 and r.json()["error"]["code"] == "review_not_found"
    await db.execute(update(Review).values(status=ReviewStatus.HIDDEN))
    await db.flush()
    db.expire_all()
    r = await client.patch(f"{R}/{created['id']}", json={"rating": 1}, headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "review_not_editable"


async def test_an_edit_needs_something_to_change(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid])
    created = (await write(client, h, pid)).json()
    assert (await client.patch(f"{R}/{created['id']}", json={}, headers=h)).status_code == 422
    assert (
        await client.patch(f"{R}/{created['id']}", json={"body": None}, headers=h)
    ).status_code == 422


async def test_every_step_is_in_the_history(client, admin_headers, db):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid])
    created = (await write(client, h, pid)).json()
    await client.patch(f"{R}/{created['id']}", json={"rating": 2}, headers=h)
    kinds = (
        (
            await db.execute(
                select(ReviewEvent.kind).where(ReviewEvent.review_id == UUID(created["id"]))
            )
        )
        .scalars()
        .all()
    )
    assert sorted(kinds) == ["created", "edit"]


async def test_review_writes_are_rate_limited_per_customer(
    client, admin_headers, db, rate_limits_on
):
    ((pid, vid),) = await products(client, admin_headers)
    h, cid = await shopper(client)
    await delivered_order(db, cid, [vid])
    created = (await write(client, h, pid)).json()
    codes = [
        (await client.patch(f"{R}/{created['id']}", json={"rating": 2}, headers=h)).status_code
        for _ in range(12)
    ]
    assert 429 in codes


# -- the blocked words ----------------------------------------------------------------------------


def test_the_blocked_list_flags_phrases_as_whole_words_in_any_case_and_spelling():
    from domains.reviews import filters

    def reasons(text):
        return filters.flag_reasons(text)

    assert "blocked_term" in reasons("Great print. Click HERE for cheap followers")
    assert "blocked_term" in reasons("what the f*ck is this")
    assert "blocked_term" in reasons("Ｃａｓｉｎｏ bonus")  # fullwidth letters
    assert "blocked_term" in reasons("buy\u200b followers now")  # zero width space inside
    assert "blocked_term" in reasons("In exchange for a review I got this")
    assert reasons("The Essex coast print is lovely and the tweed texture shows well") == []
    assert reasons("Sat on the wall for a month. The colour is a soft nude shade, very nice.") == []
    assert (
        reasons("Printed beautifully and arrived well packed. The colours match the photos.") == []
    )


def test_every_line_of_the_blocked_file_is_usable():
    from domains.reviews import filters

    lines = [
        ln.strip()
        for ln in filters.BLOCKED_TERMS_FILE.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.startswith("#")
    ]
    assert len(lines) >= 250 and len(lines) == len(set(lines))
    for term in lines:
        assert filters.normalize(term) == term, f"{term!r} must be written lower case and plain"
        assert "blocked_term" in filters.flag_reasons(f"a review with {term} in it"), term
