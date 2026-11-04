"""Tests for IndexNow protocol integration: API client, outbox queuing, and worker runner."""

import uuid
from datetime import UTC, datetime

import httpx2
import pytest
from sqlalchemy import select

from core.config import frontend_base_url
from domains.catalog import repository as catalog_repo
from domains.catalog import service as catalog_service
from domains.catalog.models import Product, ProductStatus, Variant
from domains.catalog.schemas import ProductUpdate
from domains.ops.models import OutboxStatus, TaskOutbox
from shared import indexnow
from shared.indexnow import IndexNowError
from workers.runner import run_pulled
from workers.tasks.sync import run_indexnow_submit

TEST_KEY = "502ed8d3db4044e68d2faa2026554c4b"


def _mock_client(status: int = 200, captured_requests: list | None = None) -> httpx2.AsyncClient:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if captured_requests is not None:
            captured_requests.append(request)
        return httpx2.Response(status, json={"success": True})

    return httpx2.AsyncClient(transport=httpx2.MockTransport(handler))


# --- 1. Client Unit Tests ---


@pytest.mark.asyncio
async def test_submit_urls_noop_when_empty_or_unconfigured(monkeypatch):
    monkeypatch.delenv("INDEXNOW_KEY", raising=False)
    # Empty list
    assert await indexnow.submit_urls([], key=TEST_KEY) == 0

    # Unconfigured key
    assert (
        await indexnow.submit_urls(["https://paintacles.com/products/blue-mug-k3x9q2m7"], key="")
        == 0
    )


@pytest.mark.asyncio
async def test_submit_urls_successful_post():
    recorded = []
    client = _mock_client(status=200, captured_requests=recorded)
    urls = [
        "https://paintacles.com/products/mug-k3x9q2m7",
        "https://paintacles.com/products/shirt-p9m2x4k1",
    ]

    count = await indexnow.submit_urls(urls, key=TEST_KEY, client=client)
    assert count == 2
    assert len(recorded) == 1
    req = recorded[0]
    assert req.url == httpx2.URL(indexnow.INDEXNOW_ENDPOINT)
    import json

    body = json.loads(req.content.decode("utf-8"))
    assert body["host"] == "paintacles.com"
    assert body["key"] == TEST_KEY
    assert body["keyLocation"] == f"https://paintacles.com/{TEST_KEY}.txt"
    assert set(body["urlList"]) == set(urls)


@pytest.mark.asyncio
async def test_submit_urls_accepts_202():
    client = _mock_client(status=202)
    count = await indexnow.submit_urls(
        ["https://paintacles.com/products/test-uid12345"], key=TEST_KEY, client=client
    )
    assert count == 1


@pytest.mark.asyncio
async def test_submit_urls_deduplicates_and_ignores_invalid():
    recorded = []
    client = _mock_client(status=200, captured_requests=recorded)
    urls = [
        "https://paintacles.com/products/same-uid12345",
        "https://paintacles.com/products/same-uid12345",  # duplicate
        "not-a-valid-url",  # invalid
        "",
    ]
    count = await indexnow.submit_urls(urls, key=TEST_KEY, client=client)
    assert count == 1
    import json

    body = json.loads(recorded[0].content.decode("utf-8"))
    assert body["urlList"] == ["https://paintacles.com/products/same-uid12345"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [400, 403, 422, 429, 500])
async def test_submit_urls_raises_on_http_errors(status_code):
    client = _mock_client(status=status_code)
    with pytest.raises(IndexNowError):
        await indexnow.submit_urls(
            ["https://paintacles.com/products/test-uid12345"], key=TEST_KEY, client=client
        )


# --- 2. Catalog Service Hook Tests ---


async def _make_product(
    db, *, status: ProductStatus = ProductStatus.DRAFT, slug: str = "tee"
) -> Product:
    product = Product(
        id=uuid.uuid4(),
        slug=slug,
        uid=await catalog_repo.free_uid(db, Product),
        title="Test Tee",
        status=status,
    )
    db.add(product)
    db.add(
        Variant(
            product_id=product.id,
            sku=f"SKU-{uuid.uuid4().hex[:8]}",
            title="Default",
            price_minor=3000,
            attributes={"cost_minor": 1500},
            position=0,
        )
    )
    await db.flush()
    return product


@pytest.mark.asyncio
async def test_slug_update_on_active_product_enqueues_outbox(db):
    product = await _make_product(db, status=ProductStatus.ACTIVE, slug="old-slug")

    await catalog_service.update(db, product.id, ProductUpdate(slug="new-slug"))

    rows = (
        (
            await db.execute(
                select(TaskOutbox).where(
                    TaskOutbox.task_name == "catalog.indexnow_submit",
                    TaskOutbox.dedupe_key == f"indexnow:product:{product.id}",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.status == OutboxStatus.PENDING
    assert row.payload["product_id"] == str(product.id)
    assert row.payload["url"].endswith(f"/products/new-slug-{product.uid}")
    row_run_at = row.run_at.replace(tzinfo=UTC) if row.run_at.tzinfo is None else row.run_at
    assert row_run_at > datetime.now(UTC)


@pytest.mark.asyncio
async def test_slug_update_on_draft_product_does_not_enqueue(db):
    product = await _make_product(db, status=ProductStatus.DRAFT, slug="draft-slug")

    await catalog_service.update(db, product.id, ProductUpdate(slug="new-draft-slug"))

    rows = (
        (
            await db.execute(
                select(TaskOutbox).where(
                    TaskOutbox.task_name == "catalog.indexnow_submit",
                    TaskOutbox.dedupe_key == f"indexnow:product:{product.id}",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 0


@pytest.mark.asyncio
async def test_slug_update_unchanged_does_not_enqueue(db):
    product = await _make_product(db, status=ProductStatus.ACTIVE, slug="constant-slug")

    await catalog_service.update(db, product.id, ProductUpdate(title="New Title"))

    rows = (
        (
            await db.execute(
                select(TaskOutbox).where(
                    TaskOutbox.task_name == "catalog.indexnow_submit",
                    TaskOutbox.dedupe_key == f"indexnow:product:{product.id}",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 0


@pytest.mark.asyncio
async def test_transition_to_active_enqueues_outbox(db, monkeypatch):
    # Stub _assert_sellable so transition succeeds
    async def noop_sellable(session, prod):
        pass

    monkeypatch.setattr(catalog_service, "_assert_sellable", noop_sellable)

    product = await _make_product(db, status=ProductStatus.DRAFT, slug="fresh-product")
    await catalog_service.transition(db, product.id, ProductStatus.ACTIVE)

    rows = (
        (
            await db.execute(
                select(TaskOutbox).where(
                    TaskOutbox.task_name == "catalog.indexnow_submit",
                    TaskOutbox.dedupe_key == f"indexnow:product:{product.id}",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].payload["url"].endswith(f"/products/fresh-product-{product.uid}")


# --- 3. Worker Execution Tests ---


@pytest.mark.asyncio
async def test_run_indexnow_submit_resolves_and_posts(db, monkeypatch):
    product = await _make_product(db, status=ProductStatus.ACTIVE, slug="active-item")

    submitted_urls = []

    async def fake_submit(urls, **kwargs):
        submitted_urls.extend(urls)
        return len(urls)

    monkeypatch.setattr(indexnow, "submit_urls", fake_submit)

    result = await run_indexnow_submit(db, product_id=str(product.id))
    assert result["submitted"] == 1
    expected_url = f"{frontend_base_url().rstrip('/')}/products/{product.handle}"
    assert submitted_urls == [expected_url]


@pytest.mark.asyncio
async def test_run_indexnow_submit_skips_when_archived(db, monkeypatch):
    product = await _make_product(db, status=ProductStatus.ARCHIVED, slug="archived-item")

    submitted_urls = []

    async def fake_submit(urls, **kwargs):
        submitted_urls.extend(urls)
        return len(urls)

    monkeypatch.setattr(indexnow, "submit_urls", fake_submit)

    result = await run_indexnow_submit(db, product_id=str(product.id))
    assert result["submitted"] == 0
    assert result["status"] == "skipped"
    assert len(submitted_urls) == 0


@pytest.mark.asyncio
async def test_run_pulled_executes_indexnow_outbox(db, monkeypatch):
    product = await _make_product(db, status=ProductStatus.ACTIVE, slug="pulled-item")
    expected_url = f"{frontend_base_url().rstrip('/')}/products/{product.handle}"

    submitted_urls = []

    async def fake_submit(urls, **kwargs):
        submitted_urls.extend(urls)
        return len(urls)

    monkeypatch.setattr(indexnow, "submit_urls", fake_submit)

    # Insert an outbox row due right now
    outbox_row = TaskOutbox(
        task_name="catalog.indexnow_submit",
        dedupe_key=f"indexnow:product:{product.id}",
        payload={"product_id": str(product.id), "url": expected_url},
        run_at=datetime.now(UTC),
        status=OutboxStatus.PENDING,
    )
    db.add(outbox_row)
    await db.flush()

    report = await run_pulled(db, worker_id="test-runner", limit=10)
    assert report["executed"] >= 1
    assert report["failed"] == 0
    assert submitted_urls == [expected_url]

    # Verify the outbox row is now DONE
    await db.refresh(outbox_row)
    assert outbox_row.status == OutboxStatus.DONE


@pytest.mark.asyncio
async def test_apply_content_sync_enqueues_indexnow_when_active(db):
    import json
    from pathlib import Path

    from domains.catalog import printify_sync

    raw_path = (
        Path(__file__).parent.parent
        / ".printify_raw"
        / "product.69cc23178b0a6595e1041a36.v1.raw.json"
    )
    if not raw_path.exists():
        pytest.skip("raw printify json not present")
    raw = json.loads(raw_path.read_text(encoding="utf-8"))

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    product.status = ProductStatus.ACTIVE
    await catalog_repo.save(db, product)
    product = await catalog_service.get_by_id(db, product.id)

    changed = json.loads(json.dumps(raw))
    enabled_idx = [i for i, v in enumerate(changed["variants"]) if v["is_enabled"]]
    v1 = changed["variants"][enabled_idx[1]]
    v1["is_available"] = not v1["is_available"]
    report = await printify_sync.apply_content_sync(db, product, changed, None)
    assert report["unchanged"] is False

    rows = (
        (
            await db.execute(
                select(TaskOutbox).where(
                    TaskOutbox.task_name == "catalog.indexnow_submit",
                    TaskOutbox.dedupe_key == f"indexnow:product:{product.id}",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].status == OutboxStatus.PENDING
