"""Printify image reconcile: one row per mockup, changed sources, and dead R2 objects."""

import json
from inspect import signature
from pathlib import Path

import pytest
from sqlalchemy import select

from domains.catalog import image_service, printify_sync
from domains.catalog import service as catalog_service
from domains.catalog.errors import ProviderPayloadError
from domains.ops.models import TaskOutbox
from tests.fake_r2 import FakeBucket

RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)
CDN = "https://cdn.test"


@pytest.fixture(scope="module")
def raw():
    return json.loads(RAW.read_text())


def _small(raw: dict, count: int = 3) -> dict:
    """A copy with a few mockups: the full capture has 225, enough to make every test slow."""
    payload = json.loads(json.dumps(raw))
    payload["images"] = payload["images"][:count]
    return payload


async def _cleanup_outbox(db) -> list[TaskOutbox]:
    return list(
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.task_name == image_service.CLEANUP_TASK)
            )
        )
        .scalars()
        .all()
    )


def _mirror(monkeypatch, monkeypatch_env=True) -> dict[str, str]:
    """A deterministic fake mirror under the configured public base."""
    if monkeypatch_env:
        monkeypatch.setenv("R2_PUBLIC_BASE", CDN)
    seen: dict[str, str] = {}

    async def fake_mirror(url: str) -> str:
        if url not in seen:
            seen[url] = f"{CDN}/printify/{len(seen)}.jpg"
        return seen[url]

    monkeypatch.setattr(printify_sync, "_mirror_image", fake_mirror)
    return seen


async def test_a_mockup_added_later_is_not_duplicated(db, raw):
    product, _ = await printify_sync.import_printify_product(db, _small(raw), None)
    changed = _small(raw)
    extra = json.loads(json.dumps(changed["images"][0]))
    extra["mockup_id"] = f"{raw['id']}_99999_99999_extra"
    extra["src"] = extra["src"].replace("camera_label=person-3-context", "camera_label=extra")
    changed["images"].append(extra)

    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, changed, None)

    # A later content change must update the row the first refresh inserted, not insert it again.
    changed2 = json.loads(json.dumps(changed))
    changed2["description"] = changed2["description"] + " <p>edited</p>"
    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, changed2, None)

    reloaded = await catalog_service.get_by_id(db, product.id)
    mockups = [i.provider_mockup_id for i in reloaded.images]
    assert len(mockups) == len(set(mockups))
    assert mockups.count(extra["mockup_id"]) == 1
    assert set(mockups) == {i["mockup_id"] for i in changed2["images"]}


async def test_a_changed_source_replaces_the_row_and_queues_the_old_objects(db, monkeypatch, raw):
    seen = _mirror(monkeypatch)
    product, _ = await printify_sync.import_printify_product(
        db, _small(raw), None, mirror_images=True
    )
    row = product.images[0]
    old_url = row.url
    old_key = old_url.removeprefix(f"{CDN}/")
    row.renditions = [{"width": 320, "height": 200, "url": f"{CDN}/renditions/abc/320.webp"}]
    row.rendition_status = "ready"
    await db.flush()

    changed = _small(raw)
    changed["images"][0]["src"] = changed["images"][0]["src"].replace(
        "camera_label=person-3-context", "camera_label=changed"
    )
    new_source = changed["images"][0]["src"]
    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, changed, None, mirror_images=True)

    reloaded = await catalog_service.get_by_id(db, product.id)
    updated = next(i for i in reloaded.images if i.id == row.id)
    assert updated.source_url == new_source
    assert updated.url == seen[new_source]
    assert updated.url != old_url
    assert updated.renditions == [] and updated.rendition_status == "pending"

    queued = await _cleanup_outbox(db)
    assert len(queued) == 1
    assert set(queued[0].payload["keys"]) == {
        old_key,
        "renditions/abc/320.webp",
    }
    assert queued[0].payload["image_id"] == str(updated.id)


async def test_a_changed_source_with_mirror_off_uses_the_new_source(db, monkeypatch, raw):
    monkeypatch.setenv("R2_PUBLIC_BASE", CDN)
    product, _ = await printify_sync.import_printify_product(db, _small(raw), None)
    row = product.images[0]
    row.renditions = [{"width": 320, "height": 200, "url": f"{CDN}/renditions/old/320.webp"}]
    row.rendition_status = "ready"
    await db.flush()

    changed = _small(raw)
    changed["images"][0]["src"] = changed["images"][0]["src"].replace(
        "camera_label=person-3-context", "camera_label=changed"
    )
    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, changed, None)

    reloaded = await catalog_service.get_by_id(db, product.id)
    updated = next(i for i in reloaded.images if i.id == row.id)
    assert updated.url == changed["images"][0]["src"]
    assert updated.source_url == changed["images"][0]["src"]
    assert updated.renditions == [] and updated.rendition_status == "pending"
    queued = await _cleanup_outbox(db)
    assert [r.payload["keys"] for r in queued] == [["renditions/old/320.webp"]]


async def test_an_unchanged_source_downloads_and_deletes_nothing(db, monkeypatch, raw):
    _mirror(monkeypatch)
    product, _ = await printify_sync.import_printify_product(
        db, _small(raw), None, mirror_images=True
    )
    row = product.images[0]
    row.renditions = [{"width": 320, "height": 200, "url": f"{CDN}/renditions/x/320.webp"}]
    row.rendition_status = "ready"
    await db.flush()

    report = await printify_sync.apply_content_sync(
        db, product, _small(raw), None, mirror_images=True
    )
    assert report["unchanged"] is True
    assert await _cleanup_outbox(db) == []

    reloaded = await catalog_service.get_by_id(db, product.id)
    unchanged = next(i for i in reloaded.images if i.id == row.id)
    assert unchanged.renditions == [
        {"width": 320, "height": 200, "url": f"{CDN}/renditions/x/320.webp"}
    ]


async def test_a_removed_mockup_deletes_its_row_and_queues_its_objects(db, monkeypatch, raw):
    monkeypatch.setenv("R2_PUBLIC_BASE", CDN)
    product, _ = await printify_sync.import_printify_product(db, _small(raw), None)
    dropped = product.images[0]
    dropped.renditions = [
        {"width": 320, "height": 200, "url": f"{CDN}/renditions/dropped/320.webp"}
    ]
    dropped.rendition_status = "ready"
    await db.flush()

    changed = _small(raw)
    changed["images"] = [
        i for i in changed["images"] if i["mockup_id"] != dropped.provider_mockup_id
    ]
    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, changed, None)

    reloaded = await catalog_service.get_by_id(db, product.id)
    assert dropped.provider_mockup_id not in {i.provider_mockup_id for i in reloaded.images}
    queued = await _cleanup_outbox(db)
    assert [r.payload["keys"] for r in queued] == [["renditions/dropped/320.webp"]]


async def test_a_shared_rendition_survives_cleanup(db, monkeypatch, raw):
    bucket = FakeBucket().install(monkeypatch)
    _mirror(monkeypatch)
    product, _ = await printify_sync.import_printify_product(
        db, _small(raw), None, mirror_images=True
    )
    shared = f"{CDN}/renditions/shared/320.webp"
    first, second = product.images[0], product.images[1]
    for row in (first, second):
        row.renditions = [{"width": 320, "height": 200, "url": shared}]
        row.rendition_status = "ready"
    bucket.put("renditions/shared/320.webp", b"rendition")
    await db.flush()

    changed = _small(raw)
    changed["images"] = [i for i in changed["images"] if i["mockup_id"] != first.provider_mockup_id]
    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, changed, None, mirror_images=True)

    queued = await _cleanup_outbox(db)
    assert len(queued) == 1
    from workers.tasks.sync import run_image_cleanup

    report = await run_image_cleanup(db, **queued[0].payload)
    assert report["kept"] == 1
    assert "renditions/shared/320.webp" in bucket.objects


async def test_cleanup_waits_for_a_pending_rebuild_then_deletes(db, monkeypatch, raw):
    monkeypatch.setenv("R2_PUBLIC_BASE", CDN)
    bucket = FakeBucket().install(monkeypatch)
    product, _ = await printify_sync.import_printify_product(db, _small(raw), None)
    row = product.images[0]
    row.rendition_status = "pending"
    row.rendition_attempts = 0
    await db.flush()
    key = "renditions/pending/320.webp"
    bucket.put(key, b"old")

    from workers.tasks.sync import run_image_cleanup

    deferred = await run_image_cleanup(db, image_id=str(row.id), keys=[key], attempt=0)
    assert deferred["deferred"] == 1
    assert key in bucket.objects
    waiting = await _cleanup_outbox(db)
    assert waiting and waiting[-1].payload["attempt"] == 1

    row.rendition_status = "ready"
    await db.flush()
    done = await run_image_cleanup(db, image_id=str(row.id), keys=[key], attempt=1)
    assert done["deleted"] == 1
    assert key not in bucket.objects


async def test_an_empty_payload_never_empties_the_gallery(db, raw):
    product, _ = await printify_sync.import_printify_product(db, _small(raw), None)
    before = {i.alt for i in product.images}
    changed = _small(raw)
    changed["images"] = []

    with pytest.raises(ProviderPayloadError):
        await printify_sync.apply_content_sync(db, product, changed, None)

    reloaded = await catalog_service.get_by_id(db, product.id)
    assert {i.alt for i in reloaded.images} == before


async def test_a_deleted_tombstone_keeps_the_last_gallery(db, raw):
    product, _ = await printify_sync.import_printify_product(db, _small(raw), None)
    before = {i.alt for i in product.images}
    changed = _small(raw)
    changed["is_deleted"] = True
    changed["images"] = []

    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, changed, None)

    reloaded = await catalog_service.get_by_id(db, product.id)
    assert {i.alt for i in reloaded.images} == before


async def test_a_legacy_row_backfills_its_source_without_rebuilding(db, raw):
    product, _ = await printify_sync.import_printify_product(db, _small(raw), None)
    row = product.images[0]
    row.source_url = None
    row.renditions = [{"width": 320, "height": 200, "url": f"{CDN}/renditions/legacy/320.webp"}]
    row.rendition_status = "ready"
    meta = dict(product.metafields)
    meta["sync"] = {**meta["sync"], "last_content_hash": "from-before-source-url"}
    product.metafields = meta
    await db.flush()

    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, _small(raw), None)

    reloaded = await catalog_service.get_by_id(db, product.id)
    updated = next(i for i in reloaded.images if i.id == row.id)
    assert updated.source_url == updated.url
    assert updated.renditions == [
        {"width": 320, "height": 200, "url": f"{CDN}/renditions/legacy/320.webp"}
    ]


async def test_a_legacy_mirror_is_verified_without_rebuilding(db, monkeypatch, raw):
    _mirror(monkeypatch)
    product, _ = await printify_sync.import_printify_product(
        db, _small(raw), None, mirror_images=True
    )
    row = product.images[0]
    row.source_url = None  # as imported before the column existed
    row.renditions = [{"width": 320, "height": 200, "url": f"{CDN}/renditions/old/320.webp"}]
    row.rendition_status = "ready"
    await db.flush()

    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, _small(raw), None)  # mirror off

    reloaded = await catalog_service.get_by_id(db, product.id)
    updated = next(i for i in reloaded.images if i.id == row.id)
    source = next(
        i["src"] for i in _small(raw)["images"] if i["mockup_id"] == row.provider_mockup_id
    )
    assert updated.source_url == source
    assert updated.url == row.url  # the content-addressed mirror was already current
    assert updated.renditions == [
        {"width": 320, "height": 200, "url": f"{CDN}/renditions/old/320.webp"}
    ]
    assert await _cleanup_outbox(db) == []


async def test_a_legacy_mirror_survives_a_failed_verification(db, monkeypatch, raw):
    _mirror(monkeypatch)
    product, _ = await printify_sync.import_printify_product(
        db, _small(raw), None, mirror_images=True
    )
    row = product.images[0]
    row.source_url = None
    row.renditions = [{"width": 320, "height": 200, "url": f"{CDN}/renditions/old/320.webp"}]
    row.rendition_status = "ready"
    old_url = row.url
    await db.flush()

    async def fail(_url: str) -> str:
        raise RuntimeError("cdn down")

    monkeypatch.setattr(printify_sync, "_mirror_image", fail)
    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, _small(raw), None)

    reloaded = await catalog_service.get_by_id(db, product.id)
    updated = next(i for i in reloaded.images if i.id == row.id)
    assert updated.source_url is None  # a later refresh retries
    assert updated.url == old_url
    assert updated.renditions == [
        {"width": 320, "height": 200, "url": f"{CDN}/renditions/old/320.webp"}
    ]
    assert await _cleanup_outbox(db) == []


async def test_product_updated_enqueues_one_refresh_per_delivery(db, monkeypatch, raw):
    from domains.fulfillment.adapters import registry
    from domains.fulfillment.adapters.printify import PrintifyAdapter
    from domains.webhooks import service as webhooks_service

    product, _ = await printify_sync.import_printify_product(db, _small(raw), None)

    class _Adapter:
        def parse_webhook(self, body: dict):
            return PrintifyAdapter.__new__(PrintifyAdapter).parse_webhook(body)

    monkeypatch.setattr(registry, "get", lambda name: _Adapter())

    body = {
        "id": "evt-product-updated-1",
        "type": "product:updated",
        "created_at": "2022-05-17 15:00:00+00:00",
        "resource": {"id": raw["id"], "type": "product", "data": {"shop_id": 26681050}},
    }
    applied, note = await webhooks_service.ingest(db, "printify", body, actor="test")
    assert (applied, note) == (True, "applied")

    rows = [
        r
        for r in ((await db.execute(select(TaskOutbox))).scalars().all())
        if r.task_name == "sync.printify_refresh"
    ]
    assert [r.payload for r in rows] == [{"product_id": str(product.id)}]

    applied, note = await webhooks_service.ingest(db, "printify", body, actor="test")
    assert (applied, note) == (False, "duplicate acknowledged")
    rows = [
        r
        for r in ((await db.execute(select(TaskOutbox))).scalars().all())
        if r.task_name == "sync.printify_refresh"
    ]
    assert len(rows) == 1


async def test_deleting_a_draft_queues_its_image_objects(db, monkeypatch, raw):
    bucket = FakeBucket().install(monkeypatch)
    _mirror(monkeypatch)
    product, _ = await printify_sync.import_printify_product(
        db, _small(raw), None, mirror_images=True
    )
    image = product.images[0]
    image.renditions = [{"width": 320, "height": 200, "url": f"{CDN}/renditions/draft/320.webp"}]
    image.rendition_status = "ready"
    mirror_key = image.url.removeprefix(f"{CDN}/")
    bucket.put(mirror_key, b"mirror")
    bucket.put("renditions/draft/320.webp", b"rendition")
    await db.flush()

    await catalog_service.delete_draft(db, product.id)

    queued = await _cleanup_outbox(db)
    keys = {key for row in queued for key in row.payload["keys"]}
    assert {mirror_key, "renditions/draft/320.webp"} <= keys
    assert all(key.startswith(("printify/", "renditions/")) for key in keys)
    assert set(bucket.objects) == {mirror_key, "renditions/draft/320.webp"}  # outbox, not inline


def test_image_cleanup_is_registered_in_both_modes():
    from workers import runner
    from workers.tasks import relay
    from workers.tasks.sync import run_image_cleanup

    assert image_service.CLEANUP_TASK in runner._LOCAL
    assert image_service.CLEANUP_TASK in relay._TASKS
    signature(run_image_cleanup).bind(
        None, image_id="row-id", keys=["renditions/x/320.webp"], attempt=0
    )


async def test_a_mockup_id_longer_than_64_characters_is_stored_whole(db, raw):
    # Printify's id embeds the camera label, so it can be long; a 64-character column made
    # the import fail on Postgres (SQLite ignores varchar length, hence the type check below).
    payload = _small(raw)
    long_id = f"{raw['id']}_1234567_7654321_person-2-front-closeup-with-a-very-long-camera-label"
    assert len(long_id) > 64
    payload["images"][0]["mockup_id"] = long_id

    product, _ = await printify_sync.import_printify_product(db, payload, None)
    await db.flush()

    assert long_id in {i.provider_mockup_id for i in product.images}


def test_provider_mockup_id_has_no_length_cap():
    from sqlalchemy import Text

    from domains.catalog.models import ProductImage

    assert isinstance(ProductImage.__table__.c.provider_mockup_id.type, Text)
