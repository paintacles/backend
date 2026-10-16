"""Card payments end to end on the TestProvider: confirm path, retries, saved cards."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select

from domains.billing.models import Invoice, SavedCard
from domains.ops.models import DeadLetter, TaskOutbox
from domains.payments.models import Payment, PaymentTransaction
from tests.support import DECLINE_CARD, GOOD_CARD, make_order, pay_body, register


async def _pay(client, headers, order_id, body):
    return await client.post(f"/api/v1/payments/orders/{order_id}/pay", json=body, headers=headers)


async def test_new_card_confirms_order_and_issues_invoice(client, db, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)

    r = await _pay(client, h, order["id"], pay_body())
    assert r.status_code == 201, r.text
    pay = r.json()
    assert pay["status"] == "confirmed" and pay["amount_minor"] == order["total_minor"]
    assert pay["attempt"] == 1 and pay["failure_code"] is None and pay["next_action"] is None

    o = await client.get(f"/api/v1/orders/{order['id']}", headers=h)
    assert o.json()["status"] == "paid"
    assert [e["kind"] for e in o.json()["events"]] == ["created", "paid", "adjustment"]

    inv = await client.get(f"/api/v1/billing/orders/{order['id']}/invoice", headers=h)
    assert inv.status_code == 200, inv.text
    body = inv.json()
    assert (
        body["total_minor"]
        == order["total_minor"]
        == (
            body["subtotal_minor"]
            - body["discount_minor"]
            + body["shipping_minor"]
            + body["tax_minor"]
        )
    )
    assert body["number"].startswith("INV-") and len(body["lines"]) == 1
    assert (
        body["lines"][0]["line_total_minor"]
        == body["lines"][0]["quantity"] * body["lines"][0]["unit_minor"]
    )

    txn = (
        await db.execute(select(PaymentTransaction).where(PaymentTransaction.kind == "charge"))
    ).scalar_one()
    assert txn.status == "succeeded" and txn.reference == f"{pay['id']}-1"
    assert "4242424242424242" not in str(txn.raw) and "cvv" not in str(txn.raw).lower()
    assert txn.raw["payment_method"]["last4"] == "4242"  # display fields only
    receipts = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.dedupe_key == f"invoice:{body['id']}:receipt")
            )
        )
        .scalars()
        .all()
    )
    assert len(receipts) == 1 and receipts[0].task_name == "notify.send_email"
    assert "Receipt" in receipts[0].payload["subject"]


async def test_double_pay_is_idempotent(client, db, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    a = await _pay(client, h, order["id"], pay_body())
    b = await _pay(client, h, order["id"], pay_body())
    assert a.status_code == b.status_code == 201 and a.json()["id"] == b.json()["id"]
    assert await db.scalar(select(func.count()).select_from(PaymentTransaction)) == 1
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 1


async def test_decline_then_retry_uses_new_reference_and_one_invoice(client, db, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    r = await _pay(client, h, order["id"], pay_body(DECLINE_CARD))
    assert r.status_code == 201 and r.json()["status"] == "failed"
    assert r.json()["failure_code"] == "declined"
    o = await client.get(f"/api/v1/orders/{order['id']}", headers=h)
    assert o.json()["status"] == "pending_payment"
    assert [e["kind"] for e in o.json()["events"]] == ["created", "payment_failed"]
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 0

    r2 = await _pay(client, h, order["id"], pay_body())
    assert r2.json()["status"] == "confirmed" and r2.json()["attempt"] == 2
    assert r2.json()["id"] == r.json()["id"]
    refs = (
        (
            await db.execute(
                select(PaymentTransaction.reference).order_by(PaymentTransaction.reference)
            )
        )
        .scalars()
        .all()
    )
    assert refs == [f"{r.json()['id']}-1", f"{r.json()['id']}-2"]
    assert await db.scalar(select(func.count()).select_from(Invoice)) == 1


async def test_attempt_cap(client, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    for _ in range(5):
        r = await _pay(client, h, order["id"], pay_body(DECLINE_CARD))
        assert r.json()["status"] == "failed"
    r = await _pay(client, h, order["id"], pay_body())
    assert r.status_code == 409 and r.json()["error"]["code"] == "too_many_attempts"


async def test_cross_owner_and_unknown_order_not_payable(client, admin_headers):
    h, other = await register(client), await register(client)
    order = await make_order(client, h, admin_headers)
    r = await _pay(client, other, order["id"], pay_body())
    assert r.status_code == 409 and r.json()["error"]["code"] == "order_not_payable"
    r = await _pay(client, h, str(uuid.uuid4()), pay_body())
    assert r.status_code == 409 and r.json()["error"]["code"] == "order_not_payable"


async def test_non_usd_order_refused_before_any_provider_call(client, db, admin_headers, scripted):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    await db.execute(
        __import__("sqlalchemy")
        .update(__import__("domains.orders.models", fromlist=["Order"]).Order)
        .values(currency="JPY")
    )
    r = await _pay(client, h, order["id"], pay_body())
    assert r.status_code == 422 and r.json()["error"]["code"] == "unsupported_currency"
    assert scripted.charge_calls == []


async def test_request_validation_rejects_bad_bodies(client, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    url = f"/api/v1/payments/orders/{order['id']}/pay"
    for body in (
        {},  # neither card nor saved card
        {"card": GOOD_CARD, "saved_card_id": str(uuid.uuid4())},  # both
        {"saved_card_id": str(uuid.uuid4()), "save_card": True},  # save_card needs a new card
        {"card": {**GOOD_CARD, "number": "4242424242424241"}},  # bad Luhn
        {"card": {**GOOD_CARD, "expiry_year": "2001"}},  # expired
        {"card": {**GOOD_CARD, "cvv": "12"}},
        {"card": GOOD_CARD, "amount_minor": 1},  # client totals are not an input
        {"card": GOOD_CARD, "redirect_url": "https://evil.example"},
    ):
        r = await client.post(url, json=body, headers=h)
        assert r.status_code == 422, (body, r.status_code)
        assert "4242" not in r.text and GOOD_CARD["cvv"] not in r.text.replace("123456", "")


async def test_pay_requires_customer_auth(client, admin_headers):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    url = f"/api/v1/payments/orders/{order['id']}/pay"
    assert (await client.post(url, json=pay_body())).status_code == 401
    assert (await client.post(url, json=pay_body(), headers=admin_headers)).status_code == 403


async def test_saved_card_lifecycle(client, db, admin_headers):
    h, other = await register(client), await register(client)
    o1 = await make_order(client, h, admin_headers)
    # not saved unless the customer opts in
    assert (await _pay(client, h, o1["id"], pay_body())).json()["status"] == "confirmed"
    assert (await client.get("/api/v1/billing/cards", headers=h)).json()["total"] == 0

    o2 = await make_order(client, h, admin_headers)
    assert (await _pay(client, h, o2["id"], pay_body(save_card=True))).json()[
        "status"
    ] == "confirmed"
    cards = (await client.get("/api/v1/billing/cards", headers=h)).json()
    assert cards["total"] == 1
    card = cards["items"][0]
    assert card["last4"] == "4242" and card["expiry_year"] == 2099
    assert set(card) == {
        "id",
        "last4",
        "expiry_month",
        "expiry_year",
        "created_at",
    }  # no provider ids

    o3 = await make_order(client, h, admin_headers)
    r = await _pay(client, h, o3["id"], {"saved_card_id": card["id"]})
    assert r.status_code == 201 and r.json()["status"] == "confirmed"

    # another customer can neither see, use, nor delete it: one indistinguishable 404
    o4 = await make_order(client, other, admin_headers)
    assert (await _pay(client, other, o4["id"], {"saved_card_id": card["id"]})).status_code == 404
    assert (
        await client.delete(f"/api/v1/billing/cards/{card['id']}", headers=other)
    ).status_code == 404

    assert (
        await client.delete(f"/api/v1/billing/cards/{card['id']}", headers=h)
    ).status_code == 204
    assert (
        await client.delete(f"/api/v1/billing/cards/{card['id']}", headers=h)
    ).status_code == 204
    assert (await client.get("/api/v1/billing/cards", headers=h)).json()["total"] == 0
    o5 = await make_order(client, h, admin_headers)
    r = await _pay(client, h, o5["id"], {"saved_card_id": card["id"]})
    assert r.status_code == 404 and r.json()["error"]["code"] == "card_not_found"
    row = (await db.execute(select(SavedCard))).scalar_one()
    assert row.status.value == "deleted" and row.deleted_at is not None


async def test_expired_saved_card_unusable(client, db, admin_headers):
    h = await register(client)
    o1 = await make_order(client, h, admin_headers)
    await _pay(client, h, o1["id"], pay_body(save_card=True))
    row = (await db.execute(select(SavedCard))).scalar_one()
    row.expiry_year = datetime.now(UTC).year - 1
    await db.flush()
    o2 = await make_order(client, h, admin_headers)
    r = await _pay(client, h, o2["id"], {"saved_card_id": str(row.id)})
    assert r.status_code == 404 and r.json()["error"]["code"] == "card_not_found"


async def test_no_card_data_persisted_anywhere(client, db, admin_headers):
    h = await register(client)
    o = await make_order(client, h, admin_headers)
    await _pay(client, h, o["id"], pay_body(save_card=True))
    parts: list[str] = []
    for model in (PaymentTransaction, Payment, SavedCard, DeadLetter, TaskOutbox):
        for row in (await db.execute(select(model))).scalars():
            parts.extend(str(v) for v in vars(row).values())
    dump = " ".join(parts)
    assert "4242424242424242" not in dump and "'cvv'" not in dump


async def test_card_route_is_rate_limited_per_customer_not_per_ip(
    client, admin_headers, rate_limits_on
):
    a, b = await register(client), await register(client)
    order_a = await make_order(client, a, admin_headers)
    order_b = await make_order(client, b, admin_headers)
    url_a = f"/api/v1/payments/orders/{order_a['id']}/pay"
    codes = [
        (await client.post(url_a, json=pay_body(DECLINE_CARD), headers=a)).status_code
        for _ in range(5)  # five declines then the cap, all counted against customer A
    ]
    assert codes[:5] == [201] * 5
    for _ in range(5):
        await client.post(url_a, json=pay_body(), headers=a)  # attempt cap 409s still count
    r = await client.post(url_a, json=pay_body(), headers=a)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert int(r.headers["Retry-After"]) > 0
    # same IP, different customer: unaffected
    other = await client.post(
        f"/api/v1/payments/orders/{order_b['id']}/pay", json=pay_body(), headers=b
    )
    assert other.status_code == 201 and other.json()["status"] == "confirmed"
