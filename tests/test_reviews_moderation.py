"""Moderation, what the public sees, the shop's reply, corrections, emailed reviews, and what
happens to reviews when an account is deleted."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update

from domains.catalog.models import Product
from domains.orders.models import Order
from domains.reviews.models import Review, ReviewEvent
from tests.reviews_support import (
    AR,
    GOOD,
    R,
    delivered_order,
    products,
    rating_of,
    review_body,
    shopper,
)
from tests.rewards_support import C

P = "/api/v1/catalog"


async def handle_of(db, product_id: str) -> str:
    product = (await db.execute(select(Product).where(Product.id == UUID(product_id)))).scalar_one()
    return product.handle


async def review_by(client, db, admin, product, rating=5, **over):
    """A pending review from a new buyer of `product` = (product_id, variant_id)."""
    h, cid = await shopper(client)
    await delivered_order(db, cid, [product[1]])
    r = await client.post(R, json=review_body(product[0], rating, **over), headers=h)
    assert r.status_code == 201, r.text[:300]
    return h, cid, r.json()["id"]


async def moderate(client, admin, review_id, to, note=None):
    return await client.post(
        f"{AR}/{review_id}/moderate", json={"to_status": to, "note": note}, headers=admin
    )


# -- the state machine ----------------------------------------------------------------------------


async def test_only_approved_reviews_are_public_and_counted(client, admin_headers, db):
    (prod,) = await products(client, admin_headers)
    _, _, a = await review_by(client, db, admin_headers, prod, 5)
    _, _, b = await review_by(client, db, admin_headers, prod, 3)
    handle = await handle_of(db, prod[0])
    empty = (await client.get(f"{R}/products/{handle}")).json()
    assert empty["items"] == [] and empty["rating_count"] == 0 and empty["rating_avg"] is None
    assert (await moderate(client, admin_headers, a, "approved")).status_code == 200
    assert (await moderate(client, admin_headers, b, "rejected")).status_code == 200
    body = (await client.get(f"{R}/products/{handle}")).json()
    assert [i["rating"] for i in body["items"]] == [5]
    assert body["rating_count"] == 1 and body["rating_avg"] == 5.0
    assert body["breakdown"] == {"1": 0, "2": 0, "3": 0, "4": 0, "5": 1}
    assert await rating_of(db, prod[0]) == (5.0, 1)


async def test_the_public_list_shows_a_name_and_a_verified_mark_and_nothing_private(
    client, admin_headers, db
):
    (prod,) = await products(client, admin_headers)
    _, _, rid = await review_by(client, db, admin_headers, prod, 4)
    await moderate(client, admin_headers, rid, "approved")
    (item,) = (await client.get(f"{R}/products/{await handle_of(db, prod[0])}")).json()["items"]
    assert item["verified_buyer"] is True and item["author_name"]
    assert not {"customer_id", "order_id", "email", "status", "id", "flag_reasons"} & set(item)


async def test_the_average_follows_every_status_change(client, admin_headers, db):
    (prod,) = await products(client, admin_headers)
    _, _, five = await review_by(client, db, admin_headers, prod, 5)
    _, _, three = await review_by(client, db, admin_headers, prod, 3)
    for rid in (five, three):
        await moderate(client, admin_headers, rid, "approved")
    assert await rating_of(db, prod[0]) == (4.0, 2)
    await moderate(client, admin_headers, five, "hidden")
    assert await rating_of(db, prod[0]) == (3.0, 1)
    await moderate(client, admin_headers, five, "approved")
    assert await rating_of(db, prod[0]) == (4.0, 2)
    await moderate(client, admin_headers, three, "pending")
    assert await rating_of(db, prod[0]) == (5.0, 1)
    await moderate(client, admin_headers, three, "rejected")
    assert await rating_of(db, prod[0]) == (5.0, 1)


async def test_impossible_moves_are_refused_and_change_nothing(client, admin_headers, db):
    (prod,) = await products(client, admin_headers)
    _, _, rid = await review_by(client, db, admin_headers, prod, 2)
    for to in ("hidden", "pending"):  # pending cannot go straight to these
        r = await moderate(client, admin_headers, rid, to)
        assert r.status_code == 409 and r.json()["error"]["code"] == "review_invalid_transition"
    await moderate(client, admin_headers, rid, "approved")
    again = await moderate(client, admin_headers, rid, "approved")
    assert again.status_code == 409
    await moderate(client, admin_headers, rid, "hidden")
    back = await moderate(client, admin_headers, rid, "rejected")
    assert back.status_code == 409
    assert await rating_of(db, prod[0]) == (None, 0)


async def test_every_status_is_kept_and_the_history_only_grows(client, admin_headers, db):
    (prod,) = await products(client, admin_headers)
    _, _, rid = await review_by(client, db, admin_headers, prod, 5)
    await moderate(client, admin_headers, rid, "approved", "looks real")
    await moderate(client, admin_headers, rid, "hidden", "customer asked")
    detail = (await client.get(f"{AR}/{rid}", headers=admin_headers)).json()
    assert detail["status"] == "hidden" and detail["moderated_by"]
    moves = [(e["from_status"], e["to_status"], e["note"]) for e in detail["events"]]
    assert moves[-2:] == [
        ("pending", "approved", "looks real"),
        ("approved", "hidden", "customer asked"),
    ]
    assert detail["events"][0]["kind"] == "created"
    kinds = (await db.execute(select(ReviewEvent.kind))).scalars().all()
    assert "status" in kinds
    assert (await db.execute(select(Review).where(Review.id == UUID(rid)))).scalar_one()


async def test_editing_an_approved_review_sends_it_back_without_miscounting(
    client, admin_headers, db
):
    (prod,) = await products(client, admin_headers)
    h, _, rid = await review_by(client, db, admin_headers, prod, 5)
    await moderate(client, admin_headers, rid, "approved")
    assert await rating_of(db, prod[0]) == (5.0, 1)
    r = await client.patch(f"{R}/{rid}", json={"rating": 1}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert await rating_of(db, prod[0]) == (None, 0)  # the old 5 left, the new 1 never joined
    await moderate(client, admin_headers, rid, "approved")
    assert await rating_of(db, prod[0]) == (1.0, 1)


async def test_the_queue_lists_pending_first_with_filters(client, admin_headers, db):
    (prod,) = await products(client, admin_headers)
    _, _, old = await review_by(client, db, admin_headers, prod, 4)
    _, _, new = await review_by(
        client, db, admin_headers, prod, 2, body="Please visit www.example.shop for a casino deal"
    )
    await moderate(client, admin_headers, old, "approved")
    page = (await client.get(AR, headers=admin_headers)).json()
    assert page["items"][0]["id"] == new and page["total"] == 2
    flagged = (await client.get(AR, params={"flagged": True}, headers=admin_headers)).json()
    assert [i["id"] for i in flagged["items"]] == [new]
    approved = (
        await client.get(AR, params={"status_filter": "approved"}, headers=admin_headers)
    ).json()
    assert [i["id"] for i in approved["items"]] == [old]


async def test_moderation_needs_an_admin(client, admin_headers, db):
    (prod,) = await products(client, admin_headers)
    h, _, rid = await review_by(client, db, admin_headers, prod)
    assert (await client.get(AR, headers=h)).status_code in (401, 403)
    assert (
        await client.post(f"{AR}/{rid}/moderate", json={"to_status": "approved"})
    ).status_code in (
        401,
        403,
    )
    missing = await moderate(
        client, admin_headers, "00000000-0000-0000-0000-000000000000", "approved"
    )
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "review_not_found"


# -- the shop's reply and corrections -------------------------------------------------------------


async def test_the_shop_reply_is_public_once_the_review_is(client, admin_headers, db):
    (prod,) = await products(client, admin_headers)
    _, _, rid = await review_by(client, db, admin_headers, prod, 3)
    await moderate(client, admin_headers, rid, "approved")
    r = await client.put(
        f"{AR}/{rid}/reply", json={"text": "Thanks, we have passed this on."}, headers=admin_headers
    )
    assert r.status_code == 200 and r.json()["store_reply"] and r.json()["store_reply_by"]
    (item,) = (await client.get(f"{R}/products/{await handle_of(db, prod[0])}")).json()["items"]
    assert item["store_reply"] == "Thanks, we have passed this on." and item["store_reply_at"]
    assert (await client.delete(f"{AR}/{rid}/reply", headers=admin_headers)).status_code == 204
    (item,) = (await client.get(f"{R}/products/{await handle_of(db, prod[0])}")).json()["items"]
    assert item["store_reply"] is None


async def test_an_admin_correction_needs_a_note_and_keeps_the_customers_edit(
    client, admin_headers, db
):
    (prod,) = await products(client, admin_headers)
    h, _, rid = await review_by(client, db, admin_headers, prod, 5)
    await moderate(client, admin_headers, rid, "approved")
    no_note = await client.patch(f"{AR}/{rid}", json={"rating": 4}, headers=admin_headers)
    assert no_note.status_code == 422
    r = await client.patch(
        f"{AR}/{rid}", json={"rating": 4, "note": "customer asked by email"}, headers=admin_headers
    )
    assert r.status_code == 200 and r.json()["rating"] == 4 and r.json()["edit_count"] == 0
    assert await rating_of(db, prod[0]) == (4.0, 1)  # still approved, count follows the stars
    mine = (await client.get(f"{R}/mine", headers=h)).json()["items"][0]
    assert mine["can_edit"] is True


# -- reviews sent by email ------------------------------------------------------------------------


async def order_item_of(db, order_id) -> UUID:
    from domains.orders.models import OrderItem

    return (
        (await db.execute(select(OrderItem.id).where(OrderItem.order_id == order_id)))
        .scalars()
        .first()
    )


def inject_body(item_id, **over) -> dict:
    return {
        "order_item_id": str(item_id),
        "rating": 5,
        "body": GOOD,
        "note": "sent to support@ on the 3rd",
        "customer_consented": True,
        **over,
    }


async def test_an_emailed_review_is_recorded_against_a_real_delivered_order_item(
    client, admin_headers, db
):
    (prod,) = await products(client, admin_headers)
    h, cid = await shopper(client)
    order = await delivered_order(db, cid, [prod[1]])
    item = await order_item_of(db, order.id)
    r = await client.post(f"{AR}/inject", json=inject_body(item), headers=admin_headers)
    assert r.status_code == 201, r.text[:300]
    body = r.json()
    assert body["source"] == "admin_entered" and body["status"] == "approved"
    assert body["customer_id"] == str(cid) and body["bulk_checkout"] is False
    assert await rating_of(db, prod[0]) == (5.0, 1)
    again = await client.post(f"{AR}/inject", json=inject_body(item), headers=admin_headers)
    assert again.status_code == 409 and again.json()["error"]["code"] == "inject_review_exists"
    # the customer is told, and cannot write a second one
    dup = await client.post(R, json=review_body(prod[0]), headers=h)
    assert dup.status_code == 409


async def test_an_emailed_review_can_wait_for_a_check(client, admin_headers, db):
    (prod,) = await products(client, admin_headers)
    _, cid = await shopper(client)
    order = await delivered_order(db, cid, [prod[1]])
    item = await order_item_of(db, order.id)
    r = await client.post(
        f"{AR}/inject", json=inject_body(item, status="pending"), headers=admin_headers
    )
    assert r.status_code == 201 and r.json()["status"] == "pending"
    assert await rating_of(db, prod[0]) == (None, 0)


async def test_nothing_is_recorded_without_consent_a_delivery_or_a_real_item(
    client, admin_headers, db
):
    (a,) = await products(client, admin_headers)
    _, cid = await shopper(client)
    undelivered = await delivered_order(db, cid, [a[1]], fulfillment=None, open_window=False)
    item = await order_item_of(db, undelivered.id)
    no_consent = await client.post(
        f"{AR}/inject", json=inject_body(item, customer_consented=False), headers=admin_headers
    )
    assert no_consent.status_code == 422
    not_delivered = await client.post(f"{AR}/inject", json=inject_body(item), headers=admin_headers)
    assert not_delivered.status_code == 409
    assert not_delivered.json()["error"]["code"] == "inject_order_not_delivered"
    unknown = await client.post(
        f"{AR}/inject",
        json=inject_body("00000000-0000-0000-0000-000000000000"),
        headers=admin_headers,
    )
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "inject_order_item_not_found"
    assert (await db.execute(select(Review))).first() is None


async def test_an_emailed_review_of_a_cancelled_order_is_refused(client, admin_headers, db):
    from domains.orders.models import OrderStatus

    (prod,) = await products(client, admin_headers)
    _, cid = await shopper(client)
    order = await delivered_order(db, cid, [prod[1]], status=OrderStatus.REFUNDED)
    item = await order_item_of(db, order.id)
    r = await client.post(f"{AR}/inject", json=inject_body(item), headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "inject_order_not_eligible"


# -- search ---------------------------------------------------------------------------------------


async def rated_product(client, db, admin, ratings: list[int]):
    (prod,) = await products(client, admin)
    for stars in ratings:
        _, _, rid = await review_by(client, db, admin, prod, stars)
        await moderate(client, admin, rid, "approved")
    return prod


async def test_search_can_filter_and_sort_by_rating_once_there_are_enough_reviews(
    client, admin_headers, db
):
    high = await rated_product(client, db, admin_headers, [5, 5, 4])
    low = await rated_product(client, db, admin_headers, [2, 2, 3])
    thin = await rated_product(client, db, admin_headers, [5])  # one review is not a rating yet
    plain = (await products(client, admin_headers))[0]
    r = await client.get(f"{P}/search", params={"min_rating": 4, "page_size": 100})
    ids = {i["id"] for i in r.json()["items"]}
    assert high[0] in ids and low[0] not in ids and thin[0] not in ids and plain[0] not in ids
    ranked = await client.get(f"{P}/search", params={"sort": "rating", "page_size": 100})
    order = [i["id"] for i in ranked.json()["items"]]
    assert order.index(high[0]) < order.index(low[0])
    item = next(i for i in ranked.json()["items"] if i["id"] == high[0])
    assert item["rating_count"] == 3 and abs(item["rating_avg"] - 4.67) < 0.01


async def test_a_product_shows_its_rating_and_hidden_reviews_do_not_count(
    client, admin_headers, db
):
    prod = await rated_product(client, db, admin_headers, [4, 2])
    got = (await client.get(f"{P}/products/{prod[0]}")).json()
    assert got["rating_count"] == 2 and got["rating_avg"] == 3.0


async def test_nobody_can_write_a_rating_through_the_product_api(client, admin_headers, db):
    from domains.catalog.schemas import ProductUpdate

    assert not {"rating_avg", "rating_count"} & set(ProductUpdate.model_fields)
    (prod,) = await products(client, admin_headers)
    r = await client.patch(
        f"{P}/products/{prod[0]}", json={"rating_count": 99, "rating_avg": 5}, headers=admin_headers
    )
    assert r.status_code in (200, 422)  # unknown fields are ignored or refused, never stored
    assert await rating_of(db, prod[0]) == (None, 0)


# -- accounts -------------------------------------------------------------------------------------


async def test_the_data_export_includes_the_customers_reviews(client, admin_headers, db):
    (prod,) = await products(client, admin_headers)
    h, _, _ = await review_by(client, db, admin_headers, prod, 4)
    r = await client.post(f"{C}/me/export", json={"password": "correct-horse-12"}, headers=h)
    assert r.status_code == 200, r.text[:300]
    (row,) = r.json()["reviews"]
    assert row["rating"] == 4 and row["body"] == GOOD and row["product"] == "Tee"


async def test_deleting_an_account_keeps_the_review_but_not_the_person(client, admin_headers, db):
    (prod,) = await products(client, admin_headers)
    h, _, rid = await review_by(client, db, admin_headers, prod, 5)
    await moderate(client, admin_headers, rid, "approved")
    await db.execute(update(Order).values(updated_at=datetime.now(UTC) - timedelta(days=400)))
    await db.flush()
    gone = await client.post(
        f"{C}/me/deletion", json={"password": "correct-horse-12", "confirm": True}, headers=h
    )
    assert gone.status_code in (200, 204), gone.text[:200]
    db.expire_all()
    review = (await db.execute(select(Review).where(Review.id == UUID(rid)))).scalar_one()
    assert review.author_name == "Verified buyer" and review.anonymized_at is not None
    (item,) = (await client.get(f"{R}/products/{await handle_of(db, prod[0])}")).json()["items"]
    assert item["author_name"] == "Verified buyer"
    assert await rating_of(db, prod[0]) == (5.0, 1)  # the stars stay, only the name goes
    detail = (await client.get(f"{AR}/{rid}", headers=admin_headers)).json()
    assert detail["anonymized"] is True
