"""Admin quote review and lifecycle tests."""

import pytest
from sqlalchemy import select

from domains.admin.models import AdminAuditLog
from tests.category_support import make_category
from tests.rewards_support import customer
from tests.test_cart_quote_checkout import _product

Q = "/api/v1/quotes"
AQ = "/api/v1/admin/quotes"


async def shopper(client):
    headers, cid, _ = await customer(client, marketing=False)
    return headers, cid


@pytest.mark.asyncio
async def test_admin_can_list_quotes_with_filters(client, admin_headers):
    pid, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)

    await client.post(
        f"{Q}/personalisation",
        json={"variant_id": vid, "category": "text_or_graphic", "note": "Initial test note"},
        headers=h,
    )
    await client.post(
        f"{Q}/bulk",
        json={
            "product_id": pid,
            "quantity": 30,
            "destination_country": "US",
            "breakdown_notes": "Bulk notes",
        },
        headers=h,
    )

    # All
    r_all = await client.get(AQ, headers=admin_headers)
    assert r_all.status_code == 200
    assert r_all.json()["total"] >= 2

    # Filter personalisation
    r_p = await client.get(f"{AQ}?quote_type=personalisation", headers=admin_headers)
    assert r_p.status_code == 200
    for item in r_p.json()["items"]:
        assert item["quote_type"] == "personalisation"

    # Filter bulk
    r_b = await client.get(f"{AQ}?quote_type=bulk", headers=admin_headers)
    assert r_b.status_code == 200
    for item in r_b.json()["items"]:
        assert item["quote_type"] == "bulk"


@pytest.mark.asyncio
async def test_admin_can_complete_quote(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)

    res = await client.post(
        f"{Q}/personalisation",
        json={"variant_id": vid, "category": "text_or_graphic", "note": "Complete me"},
        headers=h,
    )
    qid = res.json()["id"]

    patch_res = await client.patch(
        f"{AQ}/personalisation/{qid}",
        json={
            "status": "completed",
            "admin_notes": "Agreed price $45 by email; paid via Flutterwave link.",
        },
        headers=admin_headers,
    )
    assert patch_res.status_code == 200
    data = patch_res.json()
    assert data["status"] == "completed"


@pytest.mark.asyncio
async def test_admin_can_decline_quote_with_notification(client, admin_headers, db):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)

    res = await client.post(
        f"{Q}/personalisation",
        json={"variant_id": vid, "category": "text_or_graphic", "note": "Decline me"},
        headers=h,
    )
    qid = res.json()["id"]

    patch_res = await client.patch(
        f"{AQ}/personalisation/{qid}",
        json={
            "status": "declined",
            "decline_reason": "infeasible",
            "customer_message": "Print area cannot fit 5 lines of text.",
            "admin_notes": "Explained limitation to customer.",
            "notify_customer": True,
        },
        headers=admin_headers,
    )
    assert patch_res.status_code == 200
    data = patch_res.json()
    assert data["status"] == "declined"
    assert data["decline_reason"] == "infeasible"
    assert data["customer_message"] == "Print area cannot fit 5 lines of text."

    # Verify audit log was recorded
    audit_row = (
        await db.execute(
            select(AdminAuditLog).where(
                AdminAuditLog.target_type == "personalisation_quote",
                AdminAuditLog.target_id == str(qid),
            )
        )
    ).scalar_one_or_none()
    assert audit_row is not None
    assert audit_row.action == "quote_handled"


@pytest.mark.asyncio
async def test_admin_decline_requires_reason(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)

    res = await client.post(
        f"{Q}/personalisation",
        json={"variant_id": vid, "category": "text_or_graphic", "note": "Must supply reason"},
        headers=h,
    )
    qid = res.json()["id"]

    patch_res = await client.patch(
        f"{AQ}/personalisation/{qid}",
        json={"status": "declined"},
        headers=admin_headers,
    )
    assert patch_res.status_code == 422
    assert patch_res.json()["error"]["code"] == "decline_reason_required"


@pytest.mark.asyncio
async def test_admin_cannot_transition_resolved_quote(client, admin_headers):
    _, (vid,) = await _product(client, admin_headers)
    h, _ = await shopper(client)

    res = await client.post(
        f"{Q}/personalisation",
        json={"variant_id": vid, "category": "text_or_graphic", "note": "Resolve me"},
        headers=h,
    )
    qid = res.json()["id"]

    # Mark completed
    c_res = await client.patch(
        f"{AQ}/personalisation/{qid}",
        json={"status": "completed"},
        headers=admin_headers,
    )
    assert c_res.status_code == 200

    # Attempt transition from completed to declined must return 409
    d_res = await client.patch(
        f"{AQ}/personalisation/{qid}",
        json={"status": "declined", "decline_reason": "infeasible"},
        headers=admin_headers,
    )
    assert d_res.status_code == 409
    assert d_res.json()["error"]["code"] == "invalid_quote_transition"


@pytest.mark.asyncio
async def test_admin_quote_not_found_field(client, admin_headers):
    fake_id = "00000000-0000-0000-0000-000000000000"
    r = await client.get(f"{AQ}/personalisation/{fake_id}", headers=admin_headers)
    assert r.status_code == 404
    err = r.json()["error"]
    assert err["code"] == "quote_not_found"
    assert err["field"] == "quote_id"


@pytest.mark.asyncio
async def test_admin_routes_reject_non_admin(client):
    h, _ = await shopper(client)
    r = await client.get(AQ, headers=h)
    assert r.status_code in (401, 403)


@pytest.mark.asyncio
async def test_admin_list_says_which_bulk_quotes_are_custom_and_names_the_product(
    client, admin_headers, db
):
    mugs = await make_category(db, "Mugs", ["mug"])
    pid, _ = await _product(client, admin_headers)
    h, _ = await shopper(client)
    await client.post(
        f"{Q}/bulk",
        json={
            "product_id": pid,
            "quantity": 30,
            "destination_country": "US",
            "breakdown_notes": "All in navy.",
        },
        headers=h,
    )
    await client.post(
        f"{Q}/bulk",
        json={
            "custom_design": True,
            "product_kind": mugs.handle,
            "quantity": 25,
            "destination_country": "GB",
            "breakdown_notes": "A mug with the shop's old street map on it.",
        },
        headers=h,
    )

    r = await client.get(f"{AQ}?quote_type=bulk", headers=admin_headers)

    by_custom = {item["details"]["custom_design"]: item["details"] for item in r.json()["items"]}
    # The builder link needs the product's id, so a catalog request carries it.
    assert by_custom[False]["product_id"] == pid
    assert by_custom[True]["product_id"] is None
    assert by_custom[True]["product_kind"] == mugs.handle
    assert by_custom[True]["product_title"] == "Custom design (Mugs)"
