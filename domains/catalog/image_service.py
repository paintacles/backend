"""Resized product images.

Every product image row starts `pending`. A sweep (kicked right after images are created, and
on a schedule as the backstop) fetches each source over https from an allowed host, builds
WebP renditions with Pillow in a thread, stores them in R2 under a content-addressed key
(immutable, so cacheable forever) and records them on the row. A source that can never work
(wrong type, too big, host not allowed) is marked failed for good; a network or storage hiccup
is retried by later sweeps, up to MAX_ATTEMPTS. Clients always have `url` (the original) to fall
back on until `renditions` is filled.
"""

import asyncio
import hashlib
import logging
from urllib.parse import urlsplit

import httpx2
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import image_max_pixels, image_max_source_bytes, image_rendition_widths
from domains.catalog.models import ProductImage
from domains.catalog.schemas import _allowed_image_hosts
from domains.ops import service as ops_service
from shared import images
from shared.storage import r2
from shared.storage.errors import StorageError

log = logging.getLogger("paintacles.images")

TASK = "catalog.image_renditions"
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


async def fetch_source(url: str) -> bytes:
    """Download an allowed https image, never following redirects and never reading more than
    the size ceiling."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if (
        parts.scheme != "https"
        or parts.username
        or parts.password
        or host not in _allowed_image_hosts()
    ):
        raise images.ImageRejected("host_not_allowed", "the image host is not allowed")
    ceiling = image_max_source_bytes()
    try:
        async with (
            httpx2.AsyncClient(follow_redirects=False, timeout=_TIMEOUT) as client,
            client.stream("GET", url) as response,
        ):
            if response.status_code >= 500 or response.status_code == 429:
                raise TransientImageError(f"source answered {response.status_code}")
            if response.status_code != 200:
                raise images.ImageRejected(
                    "source_unavailable", f"source answered {response.status_code}"
                )
            declared = int(response.headers.get("content-length") or 0)
            if declared > ceiling:
                raise images.ImageRejected("too_large", "the image file is too large")
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > ceiling:
                    raise images.ImageRejected("too_large", "the image file is too large")
                chunks.append(chunk)
    except httpx2.HTTPError as exc:
        raise TransientImageError(f"{type(exc).__name__}") from exc
    return b"".join(chunks)


async def _build(image: ProductImage) -> None:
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
    image.width_px, image.height_px = original
    image.renditions = stored
    image.rendition_status = "ready"
    image.rendition_error = None


async def _process(image: ProductImage) -> str:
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


async def process_pending(db: AsyncSession) -> dict:
    """One run of the sweep. Chains another run while work is left. Flushes only."""
    rows = (
        (
            await db.execute(
                select(ProductImage)
                .where(
                    ProductImage.rendition_status.in_(("pending", "failed")),
                    ProductImage.rendition_attempts < MAX_ATTEMPTS,
                )
                .order_by(ProductImage.rendition_attempts, ProductImage.created_at)
                .limit(BATCH)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    outcomes = {"ready": 0, "rejected": 0, "retry": 0}
    for row in rows:
        outcomes[await _process(row)] += 1
    await db.flush()
    if len(rows) == BATCH and outcomes["ready"] + outcomes["rejected"]:
        await kick(db)  # more may be waiting
    return {"processed": len(rows), **outcomes}
