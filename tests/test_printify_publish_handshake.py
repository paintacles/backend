"""Publish handshake: `product:publish:started` must be answered.

Printify's channel contract: publishing locks the listing until the channel
mirrors the product into the storefront and confirms the outcome (success or
failure with a reason). Before this contract existed the backend only recorded
the event, so every dashboard publish hung and quietly reverted.
"""

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select

from domains.catalog import repository
from domains.catalog.models import Product, ProductStatus
from domains.fulfillment.adapters import registry
from domains.fulfillment.adapters.printify import PrintifyAdapter
from domains.ops.models import OutboxStatus, SyncWarning, TaskOutbox
from tests.support import add_admin, map_variant

HEADERS = {"Content-Type": "application/json"}
RAWFILE = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)


def started_event(event_id: str = "e-start-1", pid: str = "6112337") -> dict:
    return {
        "id": event_id,
        "type": "product:publish:started",
        "created_at": "2022-05-17 15:00:00+00:00",
        "resource": {"id": pid, "type": "product", "data": {"shop_id": 815256}},
    }


def succeeded_event(event_id: str = "e-done-1", pid: str = "6112337") -> dict:
    return {
        "id": event_id,
        "type": "product:publish:succeeded",
        "created_at": "2022-05-17 15:00:00+00:00",
        "resource": {"id": pid, "type": "product", "data": {}},
    }


async def _post(client, body: dict) -> object:
    return await client.post(
        "/api/v1/webhooks/printify",
        content=json.dumps(body).encode(),
        headers=HEADERS,
    )


class _Handshake:
    """Records what the backend reports to Printify."""

    def __init__(self) -> None:
        self.succeeded: list[tuple[str, dict]] = []
        self.failed: list[tuple[str, str]] = []


class _StubAdapter:
    """Real webhook parsing (the reader uses no client state); recorded
    confirmations; serves a shop-product payload for the mirror step."""

    def __init__(self, handshake: _Handshake, payload: dict | None = None) -> None:
        self._handshake = handshake
        self._payload = payload

    def parse_webhook(self, body: dict):
        return PrintifyAdapter.__new__(PrintifyAdapter).parse_webhook(body)

    async def get_shop_product(self, *, printify_product_id: str) -> dict:
        return self._payload or {}

    async def get_size_guide(self, *, blueprint_id: int) -> dict | None:
        return None

    async def confirm_publish_succeeded(self, *, printify_product_id: str, external: dict) -> None:
        self._handshake.succeeded.append((printify_product_id, external))

    async def confirm_publish_failed(self, *, printify_product_id: str, reason: str) -> None:
        self._handshake.failed.append((printify_product_id, reason))


@pytest.fixture
def no_refresh(monkeypatch):
    """Found-product tests that are not about the refresh step: the content refresh
    is neutralised and hands back the product as it stands."""

    async def _pass_through(db, product_id, reason, confirmed, actor, **kwargs):
        _ = reason, confirmed, actor, kwargs
        product = await repository.get_product(db, product_id)
        _ = product.variants
        return product, {"unchanged": True, "print_files_wired": 0}

    monkeypatch.setattr("domains.admin.service.printify_refresh", _pass_through)


@pytest.fixture
def serve(monkeypatch):
    """Registry serves the stub; returns the recording handshake."""
    recorded = _Handshake()

    def _serve(payload: dict | None = None) -> _Handshake:
        monkeypatch.setattr(registry, "get", lambda name: _StubAdapter(recorded, payload))
        return recorded

    return _serve


@pytest.fixture
def raw():
    return json.loads(RAWFILE.read_text())


async def _link(db, local_product_id: str, pid: str) -> None:
    """Point a local product at a Printify id (what the import flow writes)."""
    product = await repository.get_product(db, uuid.UUID(local_product_id))
    metafields = dict(product.metafields or {})
    metafields["provider"] = {**(metafields.get("provider") or {}), "printify_product_id": pid}
    product.metafields = metafields
    await db.flush()


async def _make_draft(db, client, admin: dict, pid: str = "6112337") -> str:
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
    await map_variant(client, admin, rp.json()["variants"][0]["id"])
    await _link(db, rp.json()["id"], pid)
    return rp.json()["id"]


async def _handshake_warnings(db) -> int:
    return (
        await db.execute(
            select(func.count())
            .select_from(SyncWarning)
            .where(SyncWarning.kind == "publish_handshake")
        )
    ).scalar_one()


# --- started: unknown product is imported on the spot (the mirror step) ---------


async def test_started_imports_an_unknown_product_then_confirms_succeeded(
    client, db, raw, monkeypatch, serve
):
    handshake = serve(raw)

    # The artwork step needs sources over the network; simulate its success (the
    # artwork flow owns print_files) so the readiness gate can pass.
    async def fake_sync_artwork(db, product, norm):
        from domains.fulfillment import repository as fulfillment_repo

        for v in product.variants:
            attrs = v.attributes or {}
            if attrs.get("provider") == "printify" and attrs.get("provider_variant_id"):
                await fulfillment_repo.upsert_map(
                    db,
                    v.id,
                    "printify",
                    attrs["provider_variant_id"],
                    {"urls": ["https://fake/a.png"]},
                )
        return {"artwork_fetched": 1, "artwork_failed": []}

    from domains.catalog import printify_sync

    monkeypatch.setattr(printify_sync, "sync_artwork", fake_sync_artwork)

    r = await _post(client, started_event(pid=raw["id"]))
    assert r.status_code == 202
    products = (await db.execute(select(Product))).scalars().all()
    assert len(products) == 1
    product = products[0]
    assert product.status == ProductStatus.ACTIVE  # imported through the gates
    assert handshake.succeeded == [
        (raw["id"], {"id": str(product.id), "handle": product.uid}),
    ]
    assert handshake.failed == []
    assert await _handshake_warnings(db) == 0


# --- started: the mirror import itself is rejected ------------------------------


async def test_started_reports_an_unimportable_product(client, db, raw, serve):
    handshake = serve(
        {**raw, "variants": [{**raw["variants"][0], "price": 0}]}
    )  # no positive price
    r = await _post(client, started_event(pid=raw["id"]))
    assert r.status_code == 202
    assert handshake.failed and handshake.failed[0][0] == raw["id"]
    assert handshake.failed[0][1].startswith("import rejected: ")
    assert handshake.succeeded == []
    assert await _handshake_warnings(db) == 1
    # a rejected import writes nothing: the catalog is untouched
    assert (await db.execute(select(func.count()).select_from(Product))).scalar_one() == 0


# --- started: imported but not sellable ------------------------------------------


async def test_started_refuses_when_not_sellable(client, db, serve, no_refresh):
    handshake = serve()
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
    await _link(db, local_id, "6112337")
    r = await _post(client, started_event())
    assert r.status_code == 202
    assert handshake.failed and handshake.failed[0][0] == "6112337"
    assert "not sellable" in handshake.failed[0][1]
    assert handshake.succeeded == []
    assert await _handshake_warnings(db) == 1
    product = await repository.get_product(db, uuid.UUID(local_id))
    assert product.status == ProductStatus.DRAFT


# --- started: known and sellable activates and confirms --------------------------


async def test_started_activates_and_confirms_succeeded(client, db, serve, no_refresh):
    handshake = serve()
    _admin, headers = await add_admin(db)
    local_id = await _make_draft(db, client, headers)
    r = await _post(client, started_event())
    assert r.status_code == 202
    product = await repository.get_product(db, uuid.UUID(local_id))
    # the draft went live through the storefront's own publish gates, and
    # Printify is told so with the storefront's listing reference
    assert product.status == ProductStatus.ACTIVE
    assert handshake.succeeded == [("6112337", {"id": local_id, "handle": product.uid})]
    assert handshake.failed == []


# --- started: a pre-wiring import is repaired before activation -------------------


async def test_started_rewires_empty_print_files_then_activates(
    client, db, raw, monkeypatch, serve
):
    """A product imported before the print-file wiring existed (its artwork is stored
    but every provider map is empty) publishes now: the handshake's refresh wires the
    files from the stored artwork and the sellability gate passes."""
    handshake = serve(raw)
    _admin, headers = await add_admin(db)

    # The artwork step needs sources over the network; simulate its success by
    # storing asset rows (storage keys only), the shape a real fetch produces.
    async def store_artwork(db, product, norm):
        from datetime import UTC, datetime

        from domains.catalog.models import ArtworkAsset

        for art in norm["artwork"]:
            db.add(
                ArtworkAsset(
                    owner_type="product",
                    owner_id=product.id,
                    placement=art["placement"],
                    source="printify",
                    storage_key=f"art/{product.uid}/{art['placement']}.png",
                    sha256="a" * 64,
                    byte_size=10,
                    content_type=art["type"],
                    meta={"printify_image_id": art["printify_image_id"]},
                    created_at=datetime.now(UTC).replace(tzinfo=None),
                )
            )
        await db.flush()
        return {"artwork_fetched": len(norm["artwork"]), "artwork_failed": []}

    from domains.catalog import printify_sync

    monkeypatch.setattr(printify_sync, "sync_artwork", store_artwork)
    monkeypatch.setattr("shared.storage.r2.public_url", lambda key: f"https://files.test/{key}")

    # Import through the admin route (linked product, maps, artwork), then strip the
    # map files back to the state a pre-wiring import left behind.
    r = await client.post(
        "/api/v1/admin/sync/printify/import",
        json={
            "printify_product_id": raw["id"],
            "reason": "publish handshake test",
            "confirmed": True,
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text[:200]
    assert r.json()["report"]["print_files_wired"] > 0  # import wiring works too
    from domains.fulfillment.models import ProviderVariantMap

    maps = (await db.execute(select(ProviderVariantMap))).scalars().all()
    assert maps and all((m.print_files or {}).get("urls") for m in maps)
    for m in maps:
        m.print_files = {"urls": []}
    await db.flush()

    r = await _post(client, started_event(pid=raw["id"]))
    assert r.status_code == 202
    product = (await db.execute(select(Product))).scalars().one()
    assert product.status == ProductStatus.ACTIVE  # the gate passed once files were wired
    assert handshake.succeeded == [(raw["id"], {"id": str(product.id), "handle": product.uid})]
    assert handshake.failed == []
    assert await _handshake_warnings(db) == 0
    maps = (await db.execute(select(ProviderVariantMap))).scalars().all()
    assert all(
        (m.print_files or {}).get("urls")
        == [
            f"https://files.test/art/{product.uid}/{placement}.png"
            for placement in ("back", "front")  # the fixture's designed positions
        ]
        for m in maps
    )


# --- started: already active (idempotent) ----------------------------------------


async def test_started_for_an_active_product_confirms_succeeded_unchanged(
    client, db, serve, no_refresh
):
    from domains.catalog.models import ProductStatus

    handshake = serve()
    _admin, headers = await add_admin(db)
    local_id = await _make_draft(db, client, headers)
    product = await repository.get_product(db, uuid.UUID(local_id))
    product.status = ProductStatus.ACTIVE  # already live; the handshake must still be closed
    await db.flush()
    r = await _post(client, started_event())
    assert r.status_code == 202
    assert handshake.succeeded == [
        ("6112337", {"id": local_id, "handle": product.uid}),
    ]
    assert handshake.failed == []
    assert await _handshake_warnings(db) == 0


# --- succeeded: the old refresh contract keeps working ---------------------------


async def test_succeeded_enqueues_the_refresh_outbox_row(client, db, serve):
    handshake = serve()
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


# --- an unexpected local error must not leave the listing locked -----------------


async def test_started_unexpected_error_refuses_the_publish_and_rolls_back(
    client, db, raw, serve, monkeypatch
):
    handshake = serve(raw)

    async def _boom(db, *args, **kwargs):
        # A write lands before the failure: the savepoint must take it back.
        db.add(Product(slug="half-imported", uid="halfimp1", title="Half", metafields={}))
        await db.flush()
        raise KeyError("blueprint_id")

    monkeypatch.setattr("domains.admin.service.printify_import", _boom)
    r = await _post(client, started_event(pid=raw["id"]))
    assert r.status_code == 202  # a 5xx would be retried, then block the webhook for an hour
    assert handshake.succeeded == []
    assert handshake.failed == [(raw["id"], "channel error: KeyError")]
    assert await _handshake_warnings(db) == 1
    assert (await db.execute(select(func.count()).select_from(Product))).scalar_one() == 0


async def test_started_provider_failure_still_asks_for_a_retry(client, db, raw, serve, monkeypatch):
    from shared.providers import ProviderError

    handshake = serve(raw)

    async def _down(db, *args, **kwargs):
        raise ProviderError("503: printify is down")

    monkeypatch.setattr("domains.admin.service.printify_import", _down)
    with pytest.raises(ProviderError):
        await _post(client, started_event(pid=raw["id"]))
    assert handshake.succeeded == [] and handshake.failed == []  # nothing was decided
