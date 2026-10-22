"""Publish handshake: `product:publish:started` must be answered.

For an API-linked shop Printify holds the product unpublished until the channel
reports the listing outcome (`publishing_succeeded.json` / `publishing_failed.json`).
Before this contract existed the backend only recorded the event, so every dashboard
publish hung and quietly reverted to unpublished.
"""

import uuid

import pytest
from sqlalchemy import func, select

from domains.catalog import repository
from domains.catalog.models import ProductStatus
from domains.fulfillment.adapters import registry
from domains.fulfillment.adapters.printify import PrintifyAdapter
from domains.ops.models import OutboxStatus, SyncWarning, TaskOutbox
from tests.support import add_admin, map_variant

HEADERS = {"Content-Type": "application/json"}
PID = "6112337"  # a Printify product id (their ids are numeric strings)


def started_event(event_id: str = "e-start-1", pid: str = PID) -> dict:
    return {
        "id": event_id,
        "type": "product:publish:started",
        "created_at": "2022-05-17 15:00:00+00:00",
        "resource": {"id": pid, "type": "product", "data": {"shop_id": 815256}},
    }


def succeeded_event(event_id: str = "e-done-1", pid: str = PID) -> dict:
    return {
        "id": event_id,
        "type": "product:publish:succeeded",
        "created_at": "2022-05-17 15:00:00+00:00",
        "resource": {"id": pid, "type": "product", "data": {}},
    }


async def _post(client, body: dict) -> object:
    import json

    return await client.post(
        "/api/v1/webhooks/printify", content=json.dumps(body).encode(), headers=HEADERS
    )


class _Handshake:
    """Records what the backend reports to Printify."""

    def __init__(self) -> None:
        self.succeeded: list[tuple[str, dict]] = []
        self.failed: list[tuple[str, str]] = []


class _StubAdapter:
    """Real webhook parsing (share the contract), recorded confirmations."""

    def __init__(self, handshake: _Handshake) -> None:
        self._handshake = handshake

    def parse_webhook(self, body: dict):
        parser = PrintifyAdapter.__new__(PrintifyAdapter)  # parse_webhook reads no other state
        return parser.parse_webhook(body)

    async def confirm_publish_succeeded(self, *, printify_product_id: str, external: dict) -> None:
        self._handshake.succeeded.append((printify_product_id, external))

    async def confirm_publish_failed(self, *, printify_product_id: str, reason: str) -> None:
        self._handshake.failed.append((printify_product_id, reason))


@pytest.fixture
def handshake(monkeypatch):
    recorded = _Handshake()
    monkeypatch.setattr(registry, "get", lambda name: _StubAdapter(recorded))
    return recorded


async def _link(db, local_product_id: str) -> None:
    """Point a local product at a Printify id (what the import flow writes)."""
    product = await repository.get_product(db, uuid.UUID(local_product_id))
    metafields = dict(product.metafields or {})
    metafields["provider"] = {
        **(metafields.get("provider") or {}),
        "printify_product_id": PID,
    }
    product.metafields = metafields
    await db.flush()


async def _make_draft(db, client, admin: dict) -> str:
    """A sellable-but-draft local product; returns its id."""
    key = uuid.uuid4().hex[:10]
    rp = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"tee-{key}",
            "title": "Tee",
            "variants": [{"sku": f"T-{key}", "title": "M", "price_minor": 2500, "position": 0}],
        },
        headers=admin,
    )
    assert rp.status_code == 201, rp.text[:200]
    body = rp.json()
    await map_variant(client, admin, body["variants"][0]["id"])
    await _link(db, body["id"])
    return body["id"]


async def _handshake_warnings(db) -> int:
    return (
        await db.execute(
            select(func.count())
            .select_from(SyncWarning)
            .where(SyncWarning.kind == "publish_handshake")
        )
    ).scalar_one()


# --- started: not imported --------------------------------------------------------------------------------------


async def test_started_for_an_unknown_product_confirms_failed(client, db, handshake):
    r = await _post(client, started_event())
    assert r.status_code == 202
    assert handshake.failed == [(PID, "not imported yet")]
    assert handshake.succeeded == []
    assert await _handshake_warnings(db) == 1


# --- started: imported and sellable -----------------------------------------------------------------------------


async def test_started_activates_and_confirms_succeeded(client, db, handshake):
    _admin, headers = await add_admin(db)
    local_id = await _make_draft(db, client, headers)
    r = await _post(client, started_event())
    assert r.status_code == 202
    product = await repository.get_product(db, uuid.UUID(local_id))
    # the draft went live through the storefront's own publish gates, and
    # Printify is told so with the storefront's listing reference
    assert product.status == ProductStatus.ACTIVE
    assert handshake.succeeded == [
        (PID, {"id": local_id, "handle": product.uid}),
    ]
    assert handshake.failed == []


# --- started: imported but not sellable -------------------------------------------------------------------------


async def test_started_refuses_when_not_sellable(client, db, handshake):
    _admin, headers = await add_admin(db)
    key = uuid.uuid4().hex[:10]
    rp = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"tee-{key}",
            "title": "Tee",
            "variants": [{"sku": f"T-{key}", "title": "M", "price_minor": 2500, "position": 0}],
        },
        headers=headers,
    )
    assert rp.status_code == 201, rp.text[:200]
    local_id = rp.json()["id"]  # no provider mapping: the readiness gate will refuse
    await _link(db, local_id)
    r = await _post(client, started_event())
    assert r.status_code == 202
    assert handshake.failed and handshake.failed[0][0] == PID
    assert "not sellable" in handshake.failed[0][1]
    assert handshake.succeeded == []
    assert await _handshake_warnings(db) == 1
    product = await repository.get_product(db, uuid.UUID(local_id))
    assert product.status == ProductStatus.DRAFT


# --- started: already active (idempotent) -----------------------------------------------------------------------


async def test_started_for_an_active_product_confirms_succeeded_unchanged(client, db, handshake):
    _admin, headers = await add_admin(db)
    local_id = await _make_draft(db, client, headers)
    product = await repository.get_product(db, uuid.UUID(local_id))
    product.status = ProductStatus.ACTIVE  # already live; the handshake must still be closed
    await db.flush()
    r = await _post(client, started_event())
    assert r.status_code == 202
    assert handshake.succeeded == [
        (PID, {"id": local_id, "handle": product.uid}),
    ]
    assert handshake.failed == []
    assert await _handshake_warnings(db) == 0


# --- succeeded: the old refresh contract keeps working ----------------------------------------------------------


async def test_succeeded_enqueues_the_refresh_outbox_row(client, db, handshake):
    _admin, headers = await add_admin(db)
    await _make_draft(db, client, headers)
    r = await _post(client, succeeded_event())
    assert r.status_code == 202
    assert handshake.succeeded == [] and handshake.failed == []  # record-only, no calls
    rows = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.task_name == "sync.printify_refresh")
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].status == OutboxStatus.PENDING
