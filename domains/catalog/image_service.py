"""Resized product images.

Every product image row (and every collection or category banner or card, and the
"all categories" page's) starts `pending`. A sweep (kicked right after images are created, and
on a schedule as the backstop) fetches each source over https from an allowed host, builds
WebP renditions with Pillow in a thread, stores them in R2 under a content-addressed key
(immutable, so cacheable forever) and records them on the row, with a ThumbHash preview made
from the smallest one. A source that can never work
(wrong type, too big, host not allowed) is marked failed for good; a network or storage hiccup
is retried by later sweeps, up to MAX_ATTEMPTS. Clients always have `url` (the original) to fall
back on until `renditions` is filled.
"""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime, timedelta

import httpx2
from sqlalchemy import String, cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import image_max_pixels, image_max_source_bytes, image_rendition_widths
from domains.catalog.models import (
    CategoryImage,
    CategoryPageImage,
    CollectionImage,
    ProductImage,
)
from domains.catalog.schemas import _allowed_image_hosts
from domains.ops import service as ops_service
from shared import images, safe_fetch
from shared.storage import imageinfo, r2
from shared.storage.errors import StorageError

log = logging.getLogger("paintacles.images")

TASK = "catalog.image_renditions"
CLEANUP_TASK = "catalog.image_cleanup"
CLEANUP_GRACE_SECONDS = 60  # let a build in flight record the keys it just wrote
BATCH = 5  # images per run: a run fetches and resizes inline in serverless mode
MAX_ATTEMPTS = 5
CACHE_FOREVER = "public, max-age=31536000, immutable"
_TIMEOUT = httpx2.Timeout(20.0, connect=5.0)


class TransientImageError(Exception):
    """Fetching or storing failed in a way a later attempt may fix."""


async def kick(db: AsyncSession) -> None:
    """Ask the worker to process pending images soon (one queued run at a time)."""
    await ops_service.enqueue_once(db, TASK, {}, dedupe_key="image-renditions")


async def requeue_product(db: AsyncSession, product_id: object) -> int:
    """Start over for a product's images (admin: after changing widths, or a failed batch)."""
    rows = (
        (await db.execute(select(ProductImage).where(ProductImage.product_id == product_id)))
        .scalars()
        .all()
    )
    for row in rows:
        row.rendition_status = "pending"
        row.rendition_attempts = 0
        row.rendition_error = None
    await db.flush()
    if rows:
        await kick(db)
    return len(rows)


async def requeue_collection(db: AsyncSession, collection_id: object) -> int:
    """Start over for a collection's banner and card."""
    rows = (
        (
            await db.execute(
                select(CollectionImage).where(CollectionImage.collection_id == collection_id)
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.rendition_status = "pending"
        row.rendition_attempts = 0
        row.rendition_error = None
    await db.flush()
    if rows:
        await kick(db)
    return len(rows)


def is_mirrored_url(url: str | None) -> bool:
    """Is this one of our content-addressed Printify mirror copies?"""
    key = r2.key_from_public_url(url or "")
    return bool(key and key.startswith("printify/"))


def asset_keys(
    row: ProductImage | CollectionImage | CategoryImage | CategoryPageImage,
) -> list[str]:
    """The R2 objects this row owns, if they are ours to delete.

    Only mirror copies (`printify/`), uploaded sources (`images/catalog/`, legacy
    `uploads/catalog/`) and resized copies (`renditions/`) count. External source URLs
    and owner uploads (`artworks/`) are never the image pipeline's to remove.
    """
    keys: list[str] = []
    key = r2.key_from_public_url(row.url or "")
    if key and key.startswith(("printify/", "images/catalog/", "uploads/catalog/")):
        keys.append(key)
    for rendition in row.renditions or []:
        if not isinstance(rendition, dict):
            continue
        key = r2.key_from_public_url(str(rendition.get("url") or ""))
        if key and key.startswith("renditions/"):
            keys.append(key)
    return list(dict.fromkeys(keys))


def reset_renditions(
    row: ProductImage | CollectionImage | CategoryImage | CategoryPageImage,
) -> None:
    """Forget the resized copies and preview of bytes the row no longer points at."""
    row.renditions = []
    row.thumbhash = None
    row.width_px = None
    row.height_px = None
    row.rendition_status = "pending"
    row.rendition_error = None
    row.rendition_attempts = 0


async def key_is_referenced(db: AsyncSession, key: str) -> bool:
    """Does any picture row still point at this object?

    Keys are content-addressed, so the same mirror or rendition can be shared by more
    than one row. A failure to prove otherwise keeps the object: deleting a used file is
    worse than leaving a dead one.
    """
    try:
        url = r2.public_url(key)
    except StorageError:
        return True
    models = (ProductImage, CollectionImage, CategoryImage, CategoryPageImage)
    for model in models:
        # Check both shapes: a rendition URL can be an owner-set `url`, and a mirror URL
        # could theoretically appear in a rendition list. Deleting a used file is worse
        # than a few extra small queries.
        if await db.scalar(select(model.id).where(model.url == url).limit(1)):
            return True
        if await db.scalar(
            select(model.id)
            .where(cast(model.renditions, String).contains(url, autoescape=True))
            .limit(1)
        ):
            return True
    return False


async def enqueue_cleanup(
    db: AsyncSession,
    image_id: object | None,
    keys: list[str],
    *,
    keep: set[str] | None = None,
) -> None:
    """Queue deletion of objects a changed or removed row no longer uses.

    The outbox runs after the transaction commits, so a rollback can never lose a file.
    The short grace period lets an in-flight rendition build record the keys it wrote
    before the task checks what is still referenced.
    """
    unique = sorted(set(keys) - (keep or set()))
    if not unique:
        return
    digest = hashlib.sha256("\n".join(unique).encode()).hexdigest()[:16]
    label = str(image_id) if image_id else "none"
    await ops_service.enqueue(
        db,
        CLEANUP_TASK,
        {"image_id": label, "keys": unique, "attempt": 0},
        dedupe_key=f"image-cleanup:{label}:{digest}",
        run_at=datetime.now(UTC) + timedelta(seconds=CLEANUP_GRACE_SECONDS),
    )


async def validate_and_store_source(data: bytes) -> tuple[str, str]:
    """Validate untrusted source image bytes and store them to R2 under an immutable key.

    Enforces magic bytes, file size, dimension headers and pixel bounds before storing.
    Returns (key, public_url).
    """
    if not data:
        raise images.ImageRejected("unsupported_type", "empty file")
    if len(data) > image_max_source_bytes():
        raise images.ImageRejected("too_large", f"file exceeds {image_max_source_bytes()} bytes")
    content_type = images.sniff(data)
    if content_type is None:
        raise images.ImageRejected("unsupported_type", "only PNG, JPEG and WebP images are allowed")
    header = imageinfo.dimensions(
        imageinfo.buffered(imageinfo.memory_reader(data), len(data)), len(data), content_type
    )
    if header is None or min(header) < 1:
        raise images.ImageRejected("unreadable", "could not read the image dimensions")
    if header[0] * header[1] > image_max_pixels():
        raise images.ImageRejected(
            "too_many_pixels", f"{header[0]}x{header[1]} pixels is over the limit"
        )
    ext_map = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
    ext = ext_map.get(content_type, "bin")
    digest = hashlib.sha256(data).hexdigest()
    key = f"images/catalog/{digest}.{ext}"
    await r2.aput_bytes(key, data, content_type, CACHE_FOREVER)
    return key, r2.public_url(key)


async def fetch_source(url: str) -> bytes:
    """Download an allowed https image: never following redirects and never reading more than
    the size ceiling (see shared.safe_fetch)."""
    try:
        data, _ = await safe_fetch.fetch(
            url,
            allowed_hosts=_allowed_image_hosts(),
            max_bytes=image_max_source_bytes(),
            timeout=_TIMEOUT,
        )
    except safe_fetch.FetchRejected as exc:
        raise images.ImageRejected(exc.code, exc.message) from exc
    except safe_fetch.FetchTransient as exc:
        raise TransientImageError(str(exc)) from exc
    return data


async def _build(image: ProductImage | CollectionImage | CategoryImage | CategoryPageImage) -> None:
    data = await fetch_source(image.url)
    digest = hashlib.sha256(data).hexdigest()[:32]
    original, built = await asyncio.to_thread(
        images.build_renditions, data, image_rendition_widths(), image_max_pixels()
    )
    stored = []
    try:
        for rendition in built:
            key = f"renditions/{digest}/{rendition.width}.webp"
            await r2.aput_bytes(key, rendition.data, "image/webp", CACHE_FOREVER)
            stored.append(
                {"width": rendition.width, "height": rendition.height, "url": r2.public_url(key)}
            )
    except StorageError as exc:
        raise TransientImageError("storage unavailable") from exc
    try:
        image.thumbhash = await asyncio.to_thread(images.placeholder_hash, built[0].data)
    except Exception:  # the preview is a nicety: never fail a good image over it
        log.warning("image %s placeholder failed", image.id, exc_info=True)
        image.thumbhash = None
    image.width_px, image.height_px = original
    image.renditions = stored
    image.rendition_status = "ready"
    image.rendition_error = None


async def _process(
    image: ProductImage | CollectionImage | CategoryImage | CategoryPageImage,
) -> str:
    image.rendition_attempts += 1
    try:
        await _build(image)
    except images.ImageRejected as exc:
        image.rendition_status = "failed"
        image.rendition_error = exc.code
        image.rendition_attempts = MAX_ATTEMPTS  # it will never work: stop trying
        log.warning("image %s cannot be resized: %s", image.id, exc.code)
        return "rejected"
    except TransientImageError as exc:
        image.rendition_status = "failed"
        image.rendition_error = "temporary_error"
        log.warning("image %s resize will be retried: %s", image.id, exc)
        return "retry"
    return "ready"


async def _due(db: AsyncSession, model: type, limit: int) -> list:
    return list(
        (
            await db.execute(
                select(model)
                .where(
                    model.rendition_status.in_(("pending", "failed")),
                    model.rendition_attempts < MAX_ATTEMPTS,
                )
                .order_by(model.rendition_attempts, model.created_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )


async def process_pending(db: AsyncSession) -> dict:
    """One run of the sweep over product images and collection, category and category-page
    pictures together, sharing one batch. Chains another run while work is left. Flushes only."""
    rows = await _due(db, ProductImage, BATCH)
    for model in (CollectionImage, CategoryImage, CategoryPageImage):
        if len(rows) < BATCH:
            rows += await _due(db, model, BATCH - len(rows))
    outcomes = {"ready": 0, "rejected": 0, "retry": 0}
    for row in rows:
        outcomes[await _process(row)] += 1
    await db.flush()
    if len(rows) == BATCH and outcomes["ready"] + outcomes["rejected"]:
        await kick(db)  # more may be waiting
    return {"processed": len(rows), **outcomes}


def thumbnail_url(renditions: list | None, original: str | None) -> str | None:
    """The smallest resized copy of an image, else the original, else None.

    For places where the picture is shown tiny (the weekly wishlist email): the smallest
    rendition is a few kilobytes, which keeps the message light enough for mail providers that
    penalise heavy or image-led mail. The original is only a fallback while renditions are
    still being built.
    """
    sized = [
        r
        for r in renditions or []
        if isinstance(r, dict)
        and r.get("url")
        and isinstance(r.get("width"), (int, float))
        and r["width"] > 0
    ]
    if sized:
        return min(sized, key=lambda r: r["width"])["url"]
    return original or None


def primary_image_url(renditions: list | None, original: str | None) -> str | None:
    """The largest resized copy of an image (e.g. from R2), else the original, else None.

    For customer-facing views (storefront, feeds, cards): the largest WebP rendition
    from our own storage/CDN is the primary image. The original (such as a supplier mockup)
    is only a fallback while renditions are still being built or if none exist.
    """
    sized = [
        r
        for r in renditions or []
        if isinstance(r, dict)
        and r.get("url")
        and isinstance(r.get("width"), (int, float))
        and r["width"] > 0
    ]
    if sized:
        return max(sized, key=lambda r: r["width"])["url"]
    return original or None
