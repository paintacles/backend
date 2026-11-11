"""Retirement of event products: seven days after an admin-created order is fulfilled or
cancelled, its product, its copy at the print provider and the design file addresses stored for
its lines are deleted. The order itself still reads."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from sqlalchemy import select

from domains.admin.models import AdminAuditLog
from domains.catalog.models import Product, ProductStatus, Variant
from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.adapters import registry
from domains.fulfillment.adapters.printify import PrintifyAdapter
from domains.fulfillment.adapters.test_adapter import TestAdapter
from domains.fulfillment.models import OrderPrintFile
from domains.ops.models import DeadLetter
from domains.orders import bulk_retention
from domains.orders import service as orders_service
from domains.orders.models import Order, OrderItem
from domains.payments.models import PaymentTransaction
from shared.providers import ProviderError, ProviderNotFound, ProviderRateLimited
from tests.support import register
from tests.test_bulk_offline_payments import OFFLINE, PAY
from tests.test_bulk_orders import (  # noqa: F401  (the autouse shipping fixture comes too)
    ADMIN,
    _provider_shipping,
    body,
    buyer,
    create,
    event_product,
)

DESIGN = "https://files.example.com/design.png"


class FakePrintify(TestAdapter):
    """The in-memory adapter plus a product delete that records its calls and fails as scripted."""

    def __init__(self) -> None:
        self.deleted: list[str] = []
        self.fail_with: Exception | None = None

    async def delete_product(self, *, product_id: str) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.deleted.append(product_id)


@pytest.fixture
def printify(monkeypatch) -> FakePrintify:
    fake = FakePrintify()
    monkeypatch.setattr(registry, "get", lambda name: fake)
    return fake


async def _event_order(client, db, admin_headers, *, units: int = 20, pf_id: str = "pf-1"):
    """An unpaid order for one new event product linked to a Printify product id."""
    headers, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    variant = await db.get(Variant, uuid.UUID(vid))
    product = await db.get(Product, variant.product_id)
    product.metafields = {**(product.metafields or {}), "provider": {"printify_product_id": pf_id}}
    await db.flush()
    created = (await create(client, admin_headers, body(cid, [(vid, units, 3500)]))).json()
    return headers, created, product.id, vid


async def _fulfilled(client, db, admin_headers, **kw):
    headers, created, pid, vid = await _event_order(client, db, admin_headers, **kw)
    r = await client.post(
        f"{PAY}/orders/{created['id']}/offline",
        # One transfer pays one order, so each order gets its own reference.
        json={**OFFLINE, "reference": f"TRF-{uuid.uuid4().hex[:10]}"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text[:300]
    oid = uuid.UUID(created["id"])
    assert await fulfillment_service.release_order(db, oid) == "routed"
    await orders_service.mark_fulfilled(db, oid, "provider:test")
    return headers, created, pid, vid


def _after(days: float) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)


async def _urls(db, order_id: uuid.UUID) -> list[list]:
    rows = await db.execute(
        select(OrderPrintFile.urls)
        .join(OrderItem, OrderItem.id == OrderPrintFile.order_item_id)
        .where(OrderItem.order_id == order_id)
    )
    return [r[0] for r in rows]


# -- the sweep --------------------------------------------------------------------------------------


async def test_nothing_is_deleted_before_the_delay_and_everything_after(
    client, db, admin_headers, printify
):
    _, created, pid, _ = await _fulfilled(client, db, admin_headers)
    oid = uuid.UUID(created["id"])
    assert await _urls(db, oid) == [[DESIGN]]

    early = await bulk_retention.retire_event_products(db, _after(6.9))
    assert early == {"retired": 0, "waiting": 0, "failed": 0}
    assert printify.deleted == [] and await db.get(Product, pid) is not None

    due = await bulk_retention.retire_event_products(db, _after(7.1))
    assert due == {"retired": 1, "waiting": 0, "failed": 0}
    assert printify.deleted == ["pf-1"]  # called once, with the provider's product id
    assert await db.get(Product, pid) is None
    assert await _urls(db, oid) == [[]]
    order = await db.get(Order, oid)
    await db.refresh(order)
    assert order.bulk_meta["retired_at"]
    assert await db.scalar(
        select(AdminAuditLog.id).where(AdminAuditLog.action == "bulk_product_retired")
    )


async def test_the_buyer_is_told_after_the_design_is_deleted_and_only_once(
    client, db, admin_headers, printify
):
    from domains.ops.models import TaskOutbox

    _, created, _, _ = await _fulfilled(client, db, admin_headers)
    key = f"%order:{created['id']}:bulk-design-deleted"
    assert (
        await db.execute(select(TaskOutbox).where(TaskOutbox.dedupe_key.like(key)))
    ).first() is None
    await bulk_retention.retire_event_products(db, _after(6))
    assert (
        await db.execute(select(TaskOutbox).where(TaskOutbox.dedupe_key.like(key)))
    ).first() is None
    await bulk_retention.retire_event_products(db, _after(8))
    await bulk_retention.retire_event_products(db, _after(9))
    (mail,) = (
        await db.execute(select(TaskOutbox).where(TaskOutbox.dedupe_key.like(key)))
    ).scalars()
    text = mail.payload["text"]
    assert "has been deleted" in mail.payload["subject"] and "7 days after" in text
    assert "printify" not in text.lower() and "print on demand" not in text.lower()


async def test_a_second_run_changes_nothing(client, db, admin_headers, printify):
    await _fulfilled(client, db, admin_headers)
    assert (await bulk_retention.retire_event_products(db, _after(8)))["retired"] == 1
    again = await bulk_retention.retire_event_products(db, _after(8))
    assert again == {"retired": 0, "waiting": 0, "failed": 0}
    assert printify.deleted == ["pf-1"]


async def test_a_cancelled_order_is_retired_the_same_way(client, db, admin_headers, printify):
    headers, created, pid, _ = await _event_order(client, db, admin_headers)
    oid = uuid.UUID(created["id"])
    me = (await client.get("/api/v1/customers/me", headers=headers)).json()
    await orders_service.cancel(db, uuid.UUID(me["id"]), oid, f"customer:{me['id']}")
    assert (await bulk_retention.retire_event_products(db, _after(6)))["retired"] == 0
    assert (await bulk_retention.retire_event_products(db, _after(7.1)))["retired"] == 1
    assert await db.get(Product, pid) is None and printify.deleted == ["pf-1"]


async def test_an_order_still_in_progress_is_never_retired(client, db, admin_headers, printify):
    _, _created, pid, _ = await _event_order(client, db, admin_headers)  # unpaid
    assert (await bulk_retention.retire_event_products(db, _after(30)))["retired"] == 0
    assert await db.get(Product, pid) is not None and printify.deleted == []


async def test_a_product_another_open_order_still_uses_is_kept(client, db, admin_headers, printify):
    _, created, pid, vid = await _fulfilled(client, db, admin_headers)
    _other_headers, other_cid = await buyer(client)
    await create(client, admin_headers, body(other_cid, [(vid, 20, 3500)]))  # unpaid, same product
    stats = await bulk_retention.retire_event_products(db, _after(8))
    assert stats == {"retired": 0, "waiting": 1, "failed": 0}
    assert await db.get(Product, pid) is not None and printify.deleted == []
    order = await db.get(Order, uuid.UUID(created["id"]))
    assert "retired_at" not in order.bulk_meta


async def test_a_product_in_a_cart_is_kept(client, db, admin_headers, printify):
    from domains.orders.models import Cart, CartItem

    _, _created, pid, vid = await _fulfilled(client, db, admin_headers)
    cart = Cart(customer_id=uuid.UUID((await _me(client, await register(client, "c")))["id"]))
    db.add(cart)
    await db.flush()
    db.add(CartItem(cart_id=cart.id, variant_id=uuid.UUID(vid), quantity=1))
    await db.flush()
    assert (await bulk_retention.retire_event_products(db, _after(8)))["waiting"] == 1
    assert await db.get(Product, pid) is not None


async def _me(client, headers):
    return (await client.get("/api/v1/customers/me", headers=headers)).json()


async def test_a_product_that_is_no_longer_a_draft_is_never_deleted(
    client, db, admin_headers, printify
):
    _, _created, pid, _ = await _fulfilled(client, db, admin_headers)
    (await db.get(Product, pid)).status = ProductStatus.ACTIVE
    await db.flush()
    stats = await bulk_retention.retire_event_products(db, _after(8))
    assert stats["retired"] == 0 and stats["waiting"] == 1
    assert await db.get(Product, pid) is not None and printify.deleted == []


async def test_orders_that_stay_stuck_do_not_starve_the_ones_behind_them(
    client, db, admin_headers, printify, monkeypatch
):
    """The batch is small. An order whose product was published by hand can never be retired, so
    it must not be picked first on every run and keep a later order waiting forever."""
    monkeypatch.setattr(bulk_retention, "RETIRE_BATCH", 1)
    _, stuck, stuck_pid, _ = await _fulfilled(client, db, admin_headers, pf_id="pf-stuck")
    (await db.get(Product, stuck_pid)).status = ProductStatus.ACTIVE
    _, fine, fine_pid, _ = await _fulfilled(client, db, admin_headers, pf_id="pf-fine")
    # Both are made in one transaction, so say which is older instead of leaving it to chance.
    (await db.get(Order, uuid.UUID(stuck["id"]))).created_at = _after(-2)
    (await db.get(Order, uuid.UUID(fine["id"]))).created_at = _after(-1)
    await db.flush()

    first = await bulk_retention.retire_event_products(db, _after(8))
    assert first == {"retired": 0, "waiting": 1, "failed": 0}  # the older, stuck one
    second = await bulk_retention.retire_event_products(db, _after(8))
    assert second == {"retired": 1, "waiting": 0, "failed": 0}  # the next one gets its turn
    assert printify.deleted == ["pf-fine"] and await db.get(Product, fine_pid) is None
    assert await db.get(Product, stuck_pid) is not None
    order = await db.get(Order, uuid.UUID(stuck["id"]))
    await db.refresh(order)
    assert order.bulk_meta["retire_checked_at"] and "retired_at" not in order.bulk_meta
    assert uuid.UUID(fine["id"])


async def test_an_open_refund_request_holds_the_order_back(client, db, admin_headers, printify):
    headers, created, pid, _ = await _fulfilled(client, db, admin_headers)
    pay = (await client.get(f"/api/v1/payments/orders/{created['id']}", headers=headers)).json()
    asked = await client.post(
        f"/api/v1/payments/{pay['id']}/refund-requests",
        json={"amount_minor": 1000, "reason": "defect", "note": "A misprint"},
        headers=headers,
    )
    assert asked.status_code == 201, asked.text[:300]
    stats = await bulk_retention.retire_event_products(db, _after(8))
    assert stats == {"retired": 0, "waiting": 1, "failed": 0}
    assert await db.get(Product, pid) is not None


async def test_a_manual_refund_still_waiting_to_be_sent_holds_the_order_back(
    client, db, admin_headers, printify
):
    headers, created, pid, _ = await _fulfilled(client, db, admin_headers)
    pay = (await client.get(f"/api/v1/payments/orders/{created['id']}", headers=headers)).json()
    direct = {
        "amount_minor": 1000,
        "refund_reason": "defect",
        "reason": "A misprinted shirt, refund it",
        "confirmed": True,
    }
    assert (
        await client.post(f"{PAY}/{pay['id']}/refunds", json=direct, headers=admin_headers)
    ).status_code == 201
    txn = (
        await db.execute(select(PaymentTransaction).where(PaymentTransaction.kind == "refund"))
    ).scalar_one()
    assert txn.status == "pending"
    assert (await bulk_retention.retire_event_products(db, _after(8)))["waiting"] == 1
    assert await db.get(Product, pid) is not None


async def test_a_provider_failure_leaves_the_product_and_the_next_run_finishes_it(
    client, db, admin_headers, printify
):
    _, created, pid, _ = await _fulfilled(client, db, admin_headers)
    oid = uuid.UUID(created["id"])
    printify.fail_with = ProviderError("500: boom")
    failed = await bulk_retention.retire_event_products(db, _after(8))
    assert failed == {"retired": 0, "waiting": 0, "failed": 1}
    assert await db.get(Product, pid) is not None and await _urls(db, oid) == [[DESIGN]]
    letters = (
        (await db.execute(select(DeadLetter).where(DeadLetter.task_name == "bulk.retire_product")))
        .scalars()
        .all()
    )
    assert len(letters) == 1

    printify.fail_with = ProviderRateLimited(30.0, {})
    assert (await bulk_retention.retire_event_products(db, _after(8)))["failed"] == 1
    printify.fail_with = None
    done = await bulk_retention.retire_event_products(db, _after(8))
    assert done == {"retired": 1, "waiting": 0, "failed": 0}
    assert await db.get(Product, pid) is None and await _urls(db, oid) == [[]]


async def test_a_product_already_gone_is_not_a_problem(client, db, admin_headers, printify):
    _, _created, pid, _ = await _fulfilled(client, db, admin_headers)
    await db.delete(await db.get(Product, pid))  # deleted by hand earlier
    await db.flush()
    stats = await bulk_retention.retire_event_products(db, _after(8))
    assert stats == {"retired": 1, "waiting": 0, "failed": 0} and printify.deleted == []


async def test_the_order_still_reads_in_full_after_retirement(client, db, admin_headers, printify):
    headers, created, _pid, _ = await _fulfilled(client, db, admin_headers)
    before = (await client.get(f"/api/v1/orders/{created['id']}", headers=headers)).json()
    await bulk_retention.retire_event_products(db, _after(8))
    after = (await client.get(f"/api/v1/orders/{created['id']}", headers=headers)).json()
    (line,) = after["items"]
    # The link to the variant goes with the product (SET NULL in Postgres, which SQLite does
    # not enforce); nothing here needs it to read the order.
    assert line["variant_id"] in (None, before["items"][0]["variant_id"])
    assert (line["sku"], line["title"], line["quantity"]) == (
        before["items"][0]["sku"],
        before["items"][0]["title"],
        20,
    )
    assert line["unit_minor"] == 3500 and after["total_minor"] == before["total_minor"]

    detail = (await client.get(f"{ADMIN}/orders/{created['id']}", headers=admin_headers)).json()
    assert detail["bulk"]["retired_at"] is not None and detail["bulk"]["retire_on"] is None
    assert detail["items"][0]["quantity"] == 20
    invoice = await client.get(f"/api/v1/billing/orders/{created['id']}/invoice", headers=headers)
    assert invoice.status_code == 200, invoice.text[:300]
    export = await client.post(
        "/api/v1/customers/me/export", json={"password": "correct-horse-12"}, headers=headers
    )
    assert export.status_code == 200
    for document in (json.dumps(after), json.dumps(detail), invoice.text, export.text):
        assert DESIGN not in document and "files.example.com" not in document


async def test_the_admin_sees_when_the_product_will_go(client, db, admin_headers, printify):
    _, created, _, _ = await _fulfilled(client, db, admin_headers)
    detail = (await client.get(f"{ADMIN}/orders/{created['id']}", headers=admin_headers)).json()
    due = datetime.fromisoformat(detail["bulk"]["retire_on"])
    assert timedelta(days=6.9) < due - datetime.now(UTC) < timedelta(days=7.1)
    assert detail["bulk"]["retired_at"] is None


async def test_the_delay_is_configurable(client, db, admin_headers, printify, monkeypatch):
    monkeypatch.setenv("BULK_RETIRE_AFTER_DAYS", "3")
    await _fulfilled(client, db, admin_headers)
    assert (await bulk_retention.retire_event_products(db, _after(2.9)))["retired"] == 0
    assert (await bulk_retention.retire_event_products(db, _after(3.1)))["retired"] == 1


async def test_the_internal_route_runs_the_sweep_and_needs_the_secret(
    client, db, admin_headers, printify, monkeypatch
):
    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    await _fulfilled(client, db, admin_headers)
    refused = await client.post("/internal/sync/retire-event-products")
    assert refused.status_code in (401, 403)
    r = await client.post(
        "/internal/sync/retire-event-products", headers={"X-Task-Secret": "pull-secret-for-tests"}
    )
    assert r.status_code == 200 and r.json() == {
        "retired": 0,
        "waiting": 0,
        "failed": 0,
    }  # too soon


# -- the Printify adapter ---------------------------------------------------------------------------


def _adapter(handler) -> PrintifyAdapter:
    adapter = PrintifyAdapter.__new__(PrintifyAdapter)
    adapter._shop_id = "shop-1"
    adapter._client = httpx2.AsyncClient(
        transport=httpx2.MockTransport(handler), base_url="https://api.printify.com/v1"
    )
    return adapter


async def test_deleting_a_product_calls_the_shop_endpoint_and_tolerates_a_missing_one():
    seen: list[tuple[str, str]] = []

    def ok(request):
        seen.append((request.method, request.url.path))
        return httpx2.Response(200, json={})

    await _adapter(ok).delete_product(product_id="abc123")
    assert seen == [("DELETE", "/v1/shops/shop-1/products/abc123.json")]
    await _adapter(lambda r: httpx2.Response(404, json={})).delete_product(product_id="abc123")


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_a_busy_or_failing_provider_raises_so_the_sweep_retries(status):
    adapter = _adapter(lambda r: httpx2.Response(status, json={"error": "x"}))
    with pytest.raises(ProviderError):
        await adapter.delete_product(product_id="abc123")


async def test_a_timeout_raises_so_the_sweep_retries():
    def slow(request):
        raise httpx2.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderError):
        await _adapter(slow).delete_product(product_id="abc123")


async def test_a_refusal_for_credentials_is_not_hidden():
    from shared.providers import ProviderAuthError

    with pytest.raises(ProviderAuthError):
        await _adapter(lambda r: httpx2.Response(401, json={})).delete_product(product_id="x")


def test_not_found_is_a_provider_error_subclass_the_adapter_swallows():
    assert issubclass(ProviderNotFound, ProviderError)
