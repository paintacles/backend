"""Resized product images: the Pillow builder, the sweep that makes and stores them, and what the
product API returns."""

import base64
import hashlib
import json
import uuid
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select

from core.config import ConfigError, image_rendition_widths
from domains.catalog import image_service, printify_sync
from domains.catalog.models import ProductImage
from domains.ops.models import OutboxStatus, TaskOutbox
from shared import images
from shared.storage import r2

W = (320, 640, 1024, 1600)
CAP = 60_000_000
P = "/api/v1/catalog"
HOST = "img.example.com"
RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)


def _encode(image: Image.Image, fmt: str, **kw) -> bytes:
    buffer = BytesIO()
    image.save(buffer, fmt, **kw)
    return buffer.getvalue()


def _jpeg(width: int, height: int, **kw) -> bytes:
    return _encode(Image.new("RGB", (width, height), (200, 30, 60)), "JPEG", **kw)


def _decode(data: bytes) -> Image.Image:
    image = Image.open(BytesIO(data))
    image.load()
    return image


# -- the builder -----------------------------------------------------------------------------


def test_a_large_image_gets_every_width_in_proportion():
    (w, h), built = images.build_renditions(_jpeg(3000, 2000), W, CAP)
    assert (w, h) == (3000, 2000)
    assert [r.width for r in built] == [320, 640, 1024, 1600]
    assert [r.height for r in built] == [213, 427, 683, 1067]
    for r in built:
        assert _decode(r.data).format == "WEBP" and _decode(r.data).size == (r.width, r.height)


def test_nothing_is_ever_enlarged():
    _, mid = images.build_renditions(_jpeg(500, 400), W, CAP)
    assert [r.width for r in mid] == [320, 500]  # smaller widths, plus the original size
    _, tiny = images.build_renditions(_jpeg(100, 80), W, CAP)
    assert [(r.width, r.height) for r in tiny] == [(100, 80)]
    _, exact = images.build_renditions(_jpeg(1024, 512), W, CAP)
    assert [r.width for r in exact] == [320, 640, 1024]


def test_orientation_is_applied_and_metadata_is_dropped():
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise to display
    exif[0x010F] = "SecretCamera"
    photo = Image.new("RGB", (800, 400), (10, 120, 200))
    data = _encode(photo, "JPEG", exif=exif)
    (w, h), built = images.build_renditions(data, W, CAP)
    assert (w, h) == (400, 800)  # a portrait once turned
    out = _decode(built[-1].data)
    assert out.size == (400, 800) and not out.getexif() and b"SecretCamera" not in built[-1].data


def test_transparency_is_kept_and_other_colour_modes_are_normalised():
    rgba = Image.new("RGBA", (400, 400), (255, 0, 0, 0))
    _, built = images.build_renditions(_encode(rgba, "PNG"), W, CAP)
    assert _decode(built[-1].data).mode == "RGBA"
    palette = Image.new("P", (400, 400))
    _, built = images.build_renditions(_encode(palette, "PNG", transparency=0), W, CAP)
    assert _decode(built[-1].data).mode == "RGBA"
    cmyk = Image.new("CMYK", (400, 400), (0, 0, 0, 0))
    _, built = images.build_renditions(_encode(cmyk, "JPEG"), W, CAP)
    assert _decode(built[-1].data).mode == "RGB"
    gray = Image.new("L", (400, 400), 128)
    _, built = images.build_renditions(_encode(gray, "PNG"), W, CAP)
    assert _decode(built[-1].data).mode == "RGB"


def test_bad_inputs_are_rejected_before_they_are_decoded():
    for payload, code in (
        (b"<html>not an image</html>", "unsupported_type"),
        (b"%PDF-1.4 hello", "unsupported_type"),
        (b"", "unsupported_type"),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, "unreadable"),  # a PNG header with nothing in it
    ):
        with pytest.raises(images.ImageRejected) as caught:
            images.build_renditions(payload, W, CAP)
        assert caught.value.code == code
    big = _encode(Image.new("RGB", (4000, 4000)), "PNG")  # 16 megapixels
    with pytest.raises(images.ImageRejected) as caught:
        images.build_renditions(big, W, 1_000_000)
    assert caught.value.code == "too_many_pixels"
    broken = _jpeg(600, 600)[:200] + b"\x00" * 300
    with pytest.raises(images.ImageRejected):
        images.build_renditions(broken, W, CAP)


def test_width_setting_is_validated(monkeypatch):
    assert image_rendition_widths() == W
    monkeypatch.setenv("IMAGE_RENDITION_WIDTHS", "400, 100,800")
    assert image_rendition_widths() == (100, 400, 800)
    for bad in ("abc", "10,500", "100,9000", ",".join(str(100 + i) for i in range(9))):
        monkeypatch.setenv("IMAGE_RENDITION_WIDTHS", bad)
        with pytest.raises(ConfigError):
            image_rendition_widths()


# -- the sweep -------------------------------------------------------------------------------


async def _product_with_image(client, admin_headers, url: str) -> tuple[str, dict]:
    key = uuid.uuid4().hex[:8]
    made = await client.post(
        f"{P}/products",
        json={
            "slug": f"p-{key}",
            "title": "P",
            "variants": [{"sku": f"S-{key}", "title": "M", "price_minor": 100, "position": 0}],
        },
        headers=admin_headers,
    )
    pid = made.json()["id"]
    added = await client.post(
        f"{P}/products/{pid}/images", json={"url": url, "alt": "front"}, headers=admin_headers
    )
    assert added.status_code == 201, added.text[:300]
    return pid, added.json()


async def _pending_tasks(db) -> list[TaskOutbox]:
    rows = await db.execute(
        select(TaskOutbox).where(
            TaskOutbox.task_name == "catalog.image_renditions",
            TaskOutbox.status == OutboxStatus.PENDING,
        )
    )
    return list(rows.scalars())


async def test_a_new_image_is_resized_stored_and_served(client, db, admin_headers, source, stored):
    original = _jpeg(2400, 1600)
    url = source.put("front.jpg", original)
    pid, created = await _product_with_image(client, admin_headers, url)
    assert created["renditions"] == [] and created["width"] is None  # not yet: use `url`
    assert created["thumbhash"] is None
    assert len(await _pending_tasks(db)) == 1  # a worker run was queued

    report = await image_service.process_pending(db)
    assert report == {"processed": 1, "ready": 1, "rejected": 0, "retry": 0}
    digest = hashlib.sha256(original).hexdigest()[:32]
    assert sorted(stored) == [f"renditions/{digest}/{w}.webp" for w in (1024, 1600, 320, 640)]
    assert all(
        v[1] == "image/webp" and v[2] == image_service.CACHE_FOREVER for v in stored.values()
    )

    got = await client.get(f"{P}/products/{pid}", headers=admin_headers)
    image = got.json()["images"][0]
    assert image["url"] == url and image["width"] == 2400 and image["height"] == 1600
    assert [r["width"] for r in image["renditions"]] == [320, 640, 1024, 1600]
    assert image["renditions"][0] == {
        "width": 320,
        "height": 213,
        "url": f"https://cdn.example.com/renditions/{digest}/320.webp",
    }
    assert (
        isinstance(image["thumbhash"], str) and 8 < len(base64.b64decode(image["thumbhash"])) < 40
    )
    assert (await image_service.process_pending(db))["processed"] == 0  # nothing left to do


async def test_kicking_twice_queues_one_run(client, db, admin_headers, source, stored):
    await _product_with_image(client, admin_headers, source.put("a.jpg", _jpeg(800, 600)))
    await _product_with_image(client, admin_headers, source.put("b.jpg", _jpeg(800, 600)))
    assert len(await _pending_tasks(db)) == 1


async def test_a_source_that_can_never_work_fails_once_and_is_not_retried(db, source, stored):
    pid = await _bare_product(db)
    cases = {
        "html": source.put("page.jpg", b"<html>nope</html>"),
        "gone": source.put("gone.jpg", b"", status=404),
        "redirect": source.put("hop.jpg", b"", status=302, location="https://169.254.169.254/"),
        "elsewhere": "https://evil.example.org/a.jpg",
        "plain": f"http://{HOST}/a.jpg",
    }
    rows = {name: await _bare_image(db, pid, url) for name, url in cases.items()}
    await image_service.process_pending(db)
    errors = {n: (r.rendition_status, r.rendition_error) for n, r in rows.items()}
    assert errors == {
        "html": ("failed", "unsupported_type"),
        "gone": ("failed", "source_unavailable"),
        "redirect": ("failed", "source_unavailable"),
        "elsewhere": ("failed", "host_not_allowed"),
        "plain": ("failed", "host_not_allowed"),
    }
    before = source.hits
    assert (await image_service.process_pending(db))["processed"] == 0
    assert source.hits == before and not stored  # never fetched again, nothing stored


async def test_oversized_sources_are_refused(db, source, stored, monkeypatch):
    monkeypatch.setenv("IMAGE_MAX_SOURCE_BYTES", str(1024 * 1024))
    pid = await _bare_product(db)
    declared = await _bare_image(
        db, pid, source.put("big.jpg", b"x" * 10, **{"content-length": str(5_000_000)})
    )
    streamed = await _bare_image(
        db, pid, source.put("stream.jpg", b"\xff\xd8\xff" + b"0" * 2_000_000)
    )
    await image_service.process_pending(db)
    assert declared.rendition_error == "too_large" and streamed.rendition_error == "too_large"


async def test_temporary_trouble_is_retried_then_given_up_on(db, source, stored):
    pid = await _bare_product(db)
    row = await _bare_image(db, pid, source.put("flaky.jpg", b"", status=503))
    for attempt in range(1, image_service.MAX_ATTEMPTS + 1):
        await image_service.process_pending(db)
        assert row.rendition_status == "failed" and row.rendition_attempts == attempt
        assert row.rendition_error == "temporary_error"
    assert (await image_service.process_pending(db))["processed"] == 0  # attempts used up

    other = await _bare_image(db, pid, source.put("later.jpg", b"", status=503))
    await image_service.process_pending(db)
    source.put("later.jpg", _jpeg(900, 600))  # the source recovers
    await image_service.process_pending(db)
    assert other.rendition_status == "ready" and other.rendition_attempts == 2


async def test_storage_trouble_is_retried(db, source, monkeypatch):
    from shared.storage.errors import StorageUnavailableError

    async def broken(*a, **k):
        raise StorageUnavailableError()

    monkeypatch.setattr(r2, "aput_bytes", broken)
    pid = await _bare_product(db)
    row = await _bare_image(db, pid, source.put("ok.jpg", _jpeg(700, 500)))
    await image_service.process_pending(db)
    assert row.rendition_status == "failed" and row.rendition_error == "temporary_error"
    assert row.rendition_attempts < image_service.MAX_ATTEMPTS and row.renditions == []


async def test_a_failing_preview_never_fails_a_good_image(db, source, stored, monkeypatch):
    def broken(data):
        raise RuntimeError("boom")

    monkeypatch.setattr(images, "placeholder_hash", broken)
    pid = await _bare_product(db)
    row = await _bare_image(db, pid, source.put("ok.jpg", _jpeg(900, 600)))
    await image_service.process_pending(db)
    assert row.rendition_status == "ready" and row.rendition_error is None
    assert len(row.renditions) == 3 and row.thumbhash is None


async def test_the_preview_comes_from_the_smallest_rendition(db, source, stored, monkeypatch):
    seen = []
    real = images.placeholder_hash

    def spy(data):
        seen.append(_decode(data).width)
        return real(data)

    monkeypatch.setattr(images, "placeholder_hash", spy)
    pid = await _bare_product(db)
    await _bare_image(db, pid, source.put("w.jpg", _jpeg(2400, 1600)))
    await image_service.process_pending(db)
    assert seen == [320]


async def test_an_image_that_was_ready_before_previews_existed_is_filled_in(db, source, stored):
    pid = await _bare_product(db)
    row = await _bare_image(db, pid, source.put("old.jpg", _jpeg(900, 600)))
    await image_service.process_pending(db)
    before = list(row.renditions)
    row.thumbhash, row.rendition_status, row.rendition_attempts = (
        None,
        "pending",
        0,
    )  # the migration
    await image_service.process_pending(db)
    assert row.rendition_status == "ready" and row.thumbhash
    assert row.renditions == before  # same content-addressed copies


async def test_a_backlog_is_worked_off_in_batches_that_chain(db, source, stored):
    pid = await _bare_product(db)
    for n in range(7):
        await _bare_image(db, pid, source.put(f"{n}.jpg", _jpeg(500 + n, 400)))
    first = await image_service.process_pending(db)
    assert first["processed"] == image_service.BATCH == 5
    assert len(await _pending_tasks(db)) == 1  # another run is queued for the rest
    second = await image_service.process_pending(db)
    assert second["processed"] == 2 and second["ready"] == 2


async def test_rebuild_route_resets_a_products_images(client, db, admin_headers, source, stored):
    pid, created = await _product_with_image(
        client, admin_headers, source.put("r.jpg", _jpeg(900, 600))
    )
    await image_service.process_pending(db)
    r = await client.post(f"{P}/products/{pid}/images/renditions", headers=admin_headers)
    assert r.status_code == 202 and r.json() == {"queued": 1}
    row = await db.get(ProductImage, uuid.UUID(created["id"]))
    await db.refresh(row)
    assert row.rendition_status == "pending" and row.rendition_attempts == 0
    assert (
        await client.post(f"{P}/products/{uuid.uuid4()}/images/renditions", headers=admin_headers)
    ).status_code == 404
    assert (await client.post(f"{P}/products/{pid}/images/renditions")).status_code == 401


async def test_importing_a_printify_product_queues_the_resize(db):
    raw = json.loads(RAW.read_text())
    await printify_sync.import_printify_product(db, raw, None)
    assert len(await _pending_tasks(db)) == 1
    pending = (
        (await db.execute(select(ProductImage).where(ProductImage.rendition_status == "pending")))
        .scalars()
        .all()
    )
    assert len(pending) == len(raw["images"])


async def test_the_storefront_view_carries_renditions_too(db):
    from domains.catalog import repository

    pid = await _bare_product(db)
    row = await _bare_image(db, pid, f"https://{HOST}/s.jpg")
    row.width_px, row.height_px, row.rendition_status = 1200, 800, "ready"
    row.renditions = [{"width": 320, "height": 213, "url": "https://cdn.example.com/x/320.webp"}]
    await db.flush()
    product = await repository.get_product(db, pid)
    shown = printify_sync.present_public(product, None, "USD")["images"][0]
    assert shown["width"] == 1200 and shown["renditions"][0]["width"] == 320
    assert shown["url"] == "https://cdn.example.com/x/320.webp"
    assert shown["thumbhash"] is None
    row.thumbhash = "abc="
    await db.flush()
    shown = printify_sync.present_public(await repository.get_product(db, pid), None, "USD")
    assert shown["images"][0]["thumbhash"] == "abc="


def test_primary_image_url_prefers_largest_rendition_over_fallback():
    renditions = [
        {"width": 320, "height": 200, "url": "https://cdn.example.com/320.webp"},
        {"width": 1200, "height": 800, "url": "https://cdn.example.com/1200.webp"},
        {"width": 640, "height": 400, "url": "https://cdn.example.com/640.webp"},
    ]
    fallback = "https://images-api.printify.com/mockup/fallback.jpg"
    assert (
        image_service.primary_image_url(renditions, fallback) == "https://cdn.example.com/1200.webp"
    )
    assert image_service.primary_image_url([], fallback) == fallback
    assert image_service.primary_image_url(None, fallback) == fallback
    assert image_service.primary_image_url(None, None) is None


def test_primary_and_thumbnail_image_url_guard_against_non_numeric_or_non_positive_widths():
    malformed = [
        {"width": "not-a-number", "url": "https://cdn.example.com/bad.webp"},
        {"width": 0, "url": "https://cdn.example.com/zero.webp"},
        {"width": -100, "url": "https://cdn.example.com/neg.webp"},
        {"width": 600, "url": "https://cdn.example.com/valid-600.webp"},
    ]
    fallback = "https://cdn.example.com/fallback.jpg"
    assert (
        image_service.primary_image_url(malformed, fallback)
        == "https://cdn.example.com/valid-600.webp"
    )
    assert (
        image_service.thumbnail_url(malformed, fallback) == "https://cdn.example.com/valid-600.webp"
    )


# -- helpers that bypass the API -------------------------------------------------------------


async def _bare_product(db) -> uuid.UUID:
    from domains.catalog.models import Product, ProductStatus

    product = Product(slug=f"bare-{uuid.uuid4().hex[:8]}", title="Bare", status=ProductStatus.DRAFT)
    db.add(product)
    await db.flush()
    return product.id


async def _bare_image(db, product_id, url: str) -> ProductImage:
    row = ProductImage(product_id=product_id, url=url, alt="x", position=0)
    db.add(row)
    await db.flush()
    return row
