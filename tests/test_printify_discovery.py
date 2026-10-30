"""Tests for Printify catalog discovery and sync."""

from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from sqlalchemy import select

from domains.catalog.models import Product
from domains.fulfillment.adapters import registry
from domains.ops.models import TaskOutbox


class _StubDiscoveryAdapter:
    def __init__(self, products: list[dict]) -> None:
        self.products = products

    async def list_shop_products(self, *, page: int = 1, limit: int = 10) -> dict:
        start = (page - 1) * limit
        page_items = self.products[start : start + limit]
        last_page = max(1, (len(self.products) + limit - 1) // limit)
        return {
            "current_page": page,
            "data": page_items,
            "last_page": last_page,
            "total": len(self.products),
        }

    async def iter_shop_products(self, *, limit: int = 50) -> AsyncIterator[dict]:
        for item in self.products:
            yield item


@pytest.fixture
def mock_shop(monkeypatch):
    products = [
        {"id": "printify_prod_1", "title": "Spring Poster"},
        {"id": "printify_prod_2", "title": "Summer Mug"},
    ]
    stub = _StubDiscoveryAdapter(products)
    monkeypatch.setattr(registry, "get", lambda name: stub if name == "printify" else None)
    return stub


async def test_discover_missing_products_when_db_empty(client, admin_headers, mock_shop, db):
    """When DB is cleared/empty, discovery finds Printify products and queues them for import."""
    url = "/api/v1/admin/sync/printify/discover"
    body = {"reason": "Initial discovery on clean database", "confirmed": True}

    res = await client.post(url, json=body, headers=admin_headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["discovered"] == 2
    assert data["imported_queued"] == 2
    assert data["refreshed_queued"] == 0
    assert data["already_queued"] == 0

    outbox_rows = (
        (
            await db.execute(
                select(TaskOutbox)
                .where(TaskOutbox.task_name == "sync.printify_import")
                .order_by(TaskOutbox.dedupe_key)
            )
        )
        .scalars()
        .all()
    )
    assert len(outbox_rows) == 2
    assert outbox_rows[0].dedupe_key == "printify-import:printify_prod_1"
    assert outbox_rows[0].payload["printify_product_id"] == "printify_prod_1"
    assert outbox_rows[1].dedupe_key == "printify-import:printify_prod_2"
    assert outbox_rows[1].payload["printify_product_id"] == "printify_prod_2"


async def test_discover_skips_existing_products_by_default(client, admin_headers, mock_shop, db):
    """By default, products already in the local DB are skipped to save compute/bandwidth."""
    existing = Product(
        id=uuid4(),
        title="Existing Spring Poster",
        slug="existing-spring-poster",
        metafields={"provider": {"printify_product_id": "printify_prod_1"}},
    )
    db.add(existing)
    await db.commit()

    url = "/api/v1/admin/sync/printify/discover"
    body = {"reason": "Discover only missing products", "confirmed": True}

    res = await client.post(url, json=body, headers=admin_headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["discovered"] == 2
    assert data["imported_queued"] == 1  # prod_2
    assert data["refreshed_queued"] == 0  # prod_1 skipped
    assert data["skipped_existing"] == 1
    assert data["already_queued"] == 0


async def test_discover_routes_existing_products_to_refresh(client, admin_headers, mock_shop, db):
    """When refresh_existing=True, products already in the local DB are routed to refresh."""
    existing = Product(
        id=uuid4(),
        title="Existing Spring Poster",
        slug="existing-spring-poster",
        metafields={"provider": {"printify_product_id": "printify_prod_1"}},
    )
    db.add(existing)
    await db.commit()

    url = "/api/v1/admin/sync/printify/discover"
    body = {
        "reason": "Reconcile catalog against Printify",
        "confirmed": True,
        "refresh_existing": True,
    }

    res = await client.post(url, json=body, headers=admin_headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["discovered"] == 2
    assert data["imported_queued"] == 1  # prod_2
    assert data["refreshed_queued"] == 1  # prod_1
    assert data["skipped_existing"] == 0
    assert data["already_queued"] == 0

    # Calling a second time leaves already-queued items intact
    again = await client.post(url, json=body, headers=admin_headers)
    assert again.status_code == 200
    assert again.json()["already_queued"] == 2
    assert again.json()["imported_queued"] == 0
    assert again.json()["refreshed_queued"] == 0


async def test_discover_sync_now_executes_inline(client, admin_headers, mock_shop, monkeypatch):
    """sync_now=True runs imports/refreshes inline and reports execution counts."""
    imported_ids = []

    async def fake_import(db, pid, reason, confirmed, actor, **kwargs):
        imported_ids.append(pid)
        return None, {"imported": True}

    monkeypatch.setattr("domains.admin.service.printify_import", fake_import)

    url = "/api/v1/admin/sync/printify/discover"
    body = {
        "reason": "Immediate sync after database purge",
        "confirmed": True,
        "sync_now": True,
    }

    res = await client.post(url, json=body, headers=admin_headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["discovered"] == 2
    assert data["imported"] == 2
    assert data["imported_queued"] == 0
    assert data["failed"] == []
    assert imported_ids == ["printify_prod_1", "printify_prod_2"]


async def test_discover_guards(client, admin_headers):
    """Unauthorized or unconfirmed requests are refused."""
    url = "/api/v1/admin/sync/printify/discover"

    # Missing auth
    unauth = await client.post(url, json={"reason": "Test without auth token", "confirmed": True})
    assert unauth.status_code in (401, 403)

    # Unconfirmed
    unconfirmed = await client.post(
        url,
        json={"reason": "Test without confirmation", "confirmed": False},
        headers=admin_headers,
    )
    assert unconfirmed.status_code == 422
    assert unconfirmed.json()["error"]["code"] == "unconfirmed"


def test_printify_import_task_runner_and_relay_parity():
    """sync.printify_import must be registered in both runner and relay for dual-runner parity."""
    from workers import runner
    from workers.tasks import relay

    assert "sync.printify_import" in runner._LOCAL
    assert "sync.printify_import" in relay._TASKS
    assert relay._TASKS["sync.printify_import"] == "sync.printify_import"


async def test_discover_sync_now_updates_local_cache(client, admin_headers, monkeypatch):
    """When a product ID appears multiple times in the stream, the second occurrence routes to refresh."""
    actions = []

    class DummyProduct:
        def __init__(self, pid: str) -> None:
            self.id = uuid4()
            self.pid = pid

    async def fake_import(db, pid, reason, confirmed, actor, **kwargs):
        actions.append(("import", pid))
        return DummyProduct(pid), {"imported": True}

    async def fake_refresh(db, product_id, reason, confirmed, actor, **kwargs):
        actions.append(("refresh", str(product_id)))
        return DummyProduct("refreshed"), {"refreshed": True}

    monkeypatch.setattr("domains.admin.service.printify_import", fake_import)
    monkeypatch.setattr("domains.admin.service.printify_refresh", fake_refresh)

    # Shop with duplicate product ID in stream
    duplicate_products = [
        {"id": "prod_dup", "title": "First occurrence"},
        {"id": "prod_dup", "title": "Second occurrence"},
    ]
    stub = _StubDiscoveryAdapter(duplicate_products)
    monkeypatch.setattr(registry, "get", lambda name: stub if name == "printify" else None)

    url = "/api/v1/admin/sync/printify/discover"
    body = {
        "reason": "Test duplicate handling inline",
        "confirmed": True,
        "sync_now": True,
        "refresh_existing": True,
    }

    res = await client.post(url, json=body, headers=admin_headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["discovered"] == 2
    assert data["imported"] == 1
    assert data["refreshed"] == 1
    assert data["failed"] == []
    assert len(actions) == 2
    assert actions[0][0] == "import"
    assert actions[1][0] == "refresh"
