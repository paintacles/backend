"""A direct refund and closing a review as "handled outside Paintacles" are owner-only.

Neither has a customer request or a second person's evidence behind it. Every other admin
action on the refund and review desks stays open to any admin.
"""

from sqlalchemy import func, select

from domains.payments.models import PaymentTransaction
from tests.support import add_admin, register
from tests.test_payment_reviews import (
    ADMIN,
    DECISION,
    _decide,
    _flag_mismatch,
    _refund_txns,
)
from tests.test_payments_async import _paid


async def _member(db):
    """An active admin who is not an owner."""
    _, headers = await add_admin(db, role="admin")
    return headers


async def _refunds(db) -> int:
    return (
        await db.scalar(
            select(func.count())
            .select_from(PaymentTransaction)
            .where(PaymentTransaction.kind == "refund")
        )
        or 0
    )


DIRECT = {"amount_minor": 500, "refund_reason": "lost", **DECISION}


async def test_a_non_owner_cannot_refund_directly(client, db, admin_headers, scripted):
    h = await register(client)
    _order, pay = await _paid(client, db, h, admin_headers)
    member = await _member(db)
    refused = await client.post(f"{ADMIN}/{pay['id']}/refunds", json=DIRECT, headers=member)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "owner_required"
    assert scripted.refund_calls == [] and await _refunds(db) == 0  # nothing recorded or sent


async def test_an_owner_can_refund_directly_and_it_names_them(client, db, admin_headers, scripted):
    h = await register(client)
    _order, pay = await _paid(client, db, h, admin_headers)
    done = await client.post(f"{ADMIN}/{pay['id']}/refunds", json=DIRECT, headers=admin_headers)
    assert done.status_code == 201
    assert done.json()["decided_by"].startswith("admin:")
    assert len(scripted.refund_calls) == 1 and len(await _refund_txns(db, pay["id"])) == 1


async def test_a_non_owner_cannot_close_a_review_as_handled_externally(
    client, db, admin_headers, scripted
):
    h = await register(client)
    _o, _p, _t, review = await _flag_mismatch(
        client, db, scripted, h, admin_headers, amount_minor=1
    )
    member = await _member(db)
    refused = await _decide(client, member, review.id, "close-external")
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "owner_required"
    await db.refresh(review)
    assert review.status.value == "open" and review.decided_by is None


async def test_an_owner_can_close_a_review_as_handled_externally(
    client, db, admin_headers, scripted
):
    h = await register(client)
    _o, _p, _t, review = await _flag_mismatch(
        client, db, scripted, h, admin_headers, amount_minor=1
    )
    done = await _decide(client, admin_headers, review.id, "close-external")
    assert done.status_code == 200 and done.json()["status"] == "closed_external"


async def test_other_desk_actions_stay_open_to_any_admin(client, db, admin_headers, scripted):
    h = await register(client)
    _o, _p, _t, review = await _flag_mismatch(
        client, db, scripted, h, admin_headers, amount_minor=1
    )
    member = await _member(db)
    assert (await client.get(f"{ADMIN}/reviews", headers=member)).status_code == 200
    assert (await client.get(f"{ADMIN}/refund-requests", headers=member)).status_code == 200
    # refunding a flagged charge through the provider is still any admin's call
    refunded = await _decide(client, member, review.id, "refund")
    assert refunded.status_code == 200 and refunded.json()["status"] == "refunding"


async def test_an_ordinary_request_can_still_be_approved_and_rejected_by_any_admin(
    client, db, admin_headers, scripted
):
    h = await register(client)
    _order, pay = await _paid(client, db, h, admin_headers)
    member = await _member(db)
    ask = "/api/v1/payments/{}/refund-requests".format(pay["id"])
    first = (
        await client.post(ask, json={"amount_minor": 100, "reason": "defect"}, headers=h)
    ).json()
    second = (
        await client.post(ask, json={"amount_minor": 100, "reason": "defect"}, headers=h)
    ).json()
    approved = await client.post(
        f"{ADMIN}/refund-requests/{first['id']}/approve", json=DECISION, headers=member
    )
    rejected = await client.post(
        f"{ADMIN}/refund-requests/{second['id']}/reject", json=DECISION, headers=member
    )
    assert approved.status_code == 200 and rejected.status_code == 200


async def test_customers_and_anonymous_callers_are_still_turned_away_first(
    client, db, admin_headers
):
    h = await register(client)
    _order, pay = await _paid(client, db, h, admin_headers)
    assert (await client.post(f"{ADMIN}/{pay['id']}/refunds", json=DIRECT)).status_code == 401
    cust = await client.post(f"{ADMIN}/{pay['id']}/refunds", json=DIRECT, headers=h)
    assert cust.status_code == 403 and cust.json()["error"]["code"] == "forbidden_role"
