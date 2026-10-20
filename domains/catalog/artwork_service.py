"""Artwork: the print files of a PRODUCT, one current file per print position.

Artwork belongs to a product and fills a print position (front, back, neck_label, ...). It is
shown in product info; it is not read at checkout and fulfillment never sends it to a provider
(what gets printed is the variant's provider mapping, frozen per order line by
fulfillment.repository.freeze_print_files).

Uploads validate before touching the network (fail fast, no orphaned objects). The stored
object is content-addressed and shared; every (product, position) keeps its own revision rows,
so one position's upload can never be mistaken for another's. The newest row per position is
current. Files come from an admin (a direct upload, or an upload grant for big ones) or from the
Printify sync; a sync never replaces a newer admin upload.
"""

import hashlib
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import repository as catalog_repo
from domains.catalog.artwork_models import ArtworkAsset, GrantStatus, UploadGrant
from domains.catalog.artwork_schemas import PLACEMENT_PATTERN
from domains.catalog.errors import (
    GrantExpiredError,
    GrantNotFoundError,
    GrantRejectedError,
    ProductNotFoundError,
    UploadMissingError,
)
from shared.storage import imageinfo, r2

log = logging.getLogger("paintacles.artwork")

OWNER = "product"  # artwork_assets.owner_type: the only owner there is


class ArtworkError(Exception):
    pass


async def latest_for_placement(
    db: AsyncSession, product_id: UUID, placement: str
) -> ArtworkAsset | None:
    """The current file at one print position of a product."""
    result = await db.execute(
        select(ArtworkAsset)
        .where(
            ArtworkAsset.owner_type == OWNER,
            ArtworkAsset.owner_id == product_id,
            ArtworkAsset.placement == placement,
        )
        .order_by(ArtworkAsset.created_at.desc(), ArtworkAsset.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _register_revision(
    db: AsyncSession,
    product_id: UUID,
    placement: str,
    *,
    key: str,
    digest: str,
    size: int,
    content_type: str,
    dims: tuple[int, int] | None,
    source: str = "admin",
    meta: dict | None = None,
) -> tuple[ArtworkAsset, bool]:
    """Record `key` as the product's newest file at `placement`. Returns (asset, created).

    If the position's current file already has these exact bytes nothing is written
    (idempotent); otherwise a new revision row is appended, which makes it the current file,
    including when the bytes match an OLDER revision.
    """
    latest = await latest_for_placement(db, product_id, placement)
    if latest is not None and latest.sha256 == digest:
        return latest, False
    asset = ArtworkAsset(
        placement=placement,
        source=source,
        meta=dict(meta or {}),
        owner_type=OWNER,
        owner_id=product_id,
        storage_key=key,
        sha256=digest,
        byte_size=size,
        content_type=content_type,
        width_px=dims[0] if dims else None,
        height_px=dims[1] if dims else None,
        # Set in Python, not by the column default: now() is the TRANSACTION start
        # in Postgres, so two revisions in one transaction would tie and "latest"
        # would fall to a random UUID.
        created_at=datetime.now(UTC),
    )
    db.add(asset)
    await db.flush()
    await db.refresh(asset)
    return asset, True


async def _require_product(db: AsyncSession, product_id: UUID) -> None:
    # owner_id is polymorphic (no FK), so existence is enforced here.
    if await catalog_repo.get_product(db, product_id) is None:
        raise ProductNotFoundError(product_id)


async def upload_asset(
    db: AsyncSession,
    product_id: UUID,
    placement: str,
    data: bytes,
    content_type: str,
    *,
    source: str = "admin",
    meta: dict | None = None,
    check_owner: bool = True,
) -> ArtworkAsset:
    """`check_owner=False` is for callers that already hold the product row (the sync)."""
    extension = r2.validate_upload(data, content_type)
    if check_owner:
        await _require_product(db, product_id)  # before any bytes reach storage
    digest = hashlib.sha256(data).hexdigest()
    latest = await latest_for_placement(db, product_id, placement)
    if latest is not None and latest.sha256 == digest:
        return latest  # the position's current file is these exact bytes: idempotent
    # Raster files must be big enough to print (and readable at all) before a byte
    # is stored; PDFs have no pixel size and skip the check.
    dims = imageinfo.inspect(imageinfo.memory_reader(data), len(data), content_type)
    key = r2.storage_key_for_digest(digest, extension)
    # Same bytes under the same key overwrite themselves, so re-putting is safe
    # and keeps a revert (older bytes becoming current again) trivially correct.
    await r2.aput_bytes(key, data, content_type)
    asset, _ = await _register_revision(
        db,
        product_id,
        placement,
        key=key,
        digest=digest,
        size=len(data),
        content_type=content_type,
        dims=dims,
        source=source,
        meta=meta,
    )
    return asset


def current_by_placement(revisions: list[ArtworkAsset]) -> list[ArtworkAsset]:
    """The newest revision per placement, in placement order. `revisions` is any
    mix of a product's artwork rows."""
    newest: dict[str, ArtworkAsset] = {}
    for row in sorted(revisions, key=lambda r: (r.created_at, str(r.id)), reverse=True):
        if row.placement is not None:
            newest.setdefault(row.placement, row)
    return [newest[p] for p in sorted(newest)]


async def current_for_product(db: AsyncSession, product_id: UUID) -> list[ArtworkAsset]:
    rows = (
        await db.execute(
            select(ArtworkAsset).where(
                ArtworkAsset.owner_type == OWNER, ArtworkAsset.owner_id == product_id
            )
        )
    ).scalars()
    return current_by_placement(list(rows))


async def upload_product_artwork(
    db: AsyncSession, product_id: UUID, placement: str, data: bytes, content_type: str
) -> ArtworkAsset:
    """Admin upload: becomes the current file for `placement` and, being newer, wins
    over anything the provider sync fetched."""
    return await upload_asset(db, product_id, placement, data, content_type, source="admin")


# --- direct-to-storage uploads: grant, then finalize ------------------------------------

GRANT_UPLOAD_TTL_SECONDS = 15 * 60  # how long the signed PUT URL works
GRANT_FINALIZE_WINDOW = timedelta(hours=1)  # how long after issue finalize is accepted
STALE_SWEEP_LIMIT = 10  # grants expired per new grant: bounded, amortized housekeeping


def _aware(moment: datetime) -> datetime:
    """Timestamps read back from SQLite are naive (UTC); Postgres returns aware ones."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def _delete_quietly(key: str) -> None:
    try:
        await r2.adelete_object(key)
    except r2.StorageError:
        # Cleanup only: the bucket lifecycle rule on uploads/ is the backstop.
        log.warning("could not delete %s; leaving it to the lifecycle rule", key)


async def _expire_stale_grants(db: AsyncSession) -> int:
    """Expire pending grants past their window and delete their objects.

    Runs as part of issuing a new grant (a few at a time), so abandoned uploads are
    cleaned up without a dedicated job.
    """
    stale = (
        await db.execute(
            select(UploadGrant)
            .where(
                UploadGrant.status == GrantStatus.PENDING,
                UploadGrant.expires_at < datetime.now(UTC),
            )
            .order_by(UploadGrant.expires_at)
            .limit(STALE_SWEEP_LIMIT)
        )
    ).scalars()
    expired = 0
    for grant in list(stale):
        grant.status = GrantStatus.EXPIRED
        grant.reason = "not finalized in time"
        await _delete_quietly(grant.storage_key)
        expired += 1
    if expired:
        await db.flush()
    return expired


async def create_grant(
    db: AsyncSession, product_id: UUID, placement: str, content_type: str, actor: str
) -> tuple[UploadGrant, str]:
    """Issue a signed upload for one print position of a product. Returns (grant, upload_url)."""
    if content_type not in r2.ALLOWED_CONTENT_TYPES:
        raise r2.StorageError(f"content type not allowed: {content_type}")
    if not re.fullmatch(PLACEMENT_PATTERN, placement or ""):
        raise r2.StorageError("a print position (placement) is required")
    await _require_product(db, product_id)
    await _expire_stale_grants(db)
    key = f"uploads/{secrets.token_hex(16)}"
    url = r2.presigned_upload_url(key, content_type, expires_in=GRANT_UPLOAD_TTL_SECONDS)
    grant = UploadGrant(
        storage_key=key,
        owner_type=OWNER,
        owner_id=product_id,
        placement=placement,
        content_type=content_type,
        created_by=actor,
        expires_at=datetime.now(UTC) + GRANT_FINALIZE_WINDOW,
    )
    db.add(grant)
    await db.flush()
    await db.refresh(grant)
    return grant, url


async def finalize_grant(db: AsyncSession, grant_id: UUID) -> tuple[ArtworkAsset, bool]:
    """Turn an uploaded object into the product's newest file at the grant's position.
    Returns (asset, created).

    Nothing about the object is trusted until here: its size, declared type
    (against the file's real signature), pixel dimensions and hash are all read from
    storage, pinned to the object's ETag, and the object is then copied to its
    immutable content-addressed key under that same ETag. A file swapped in
    between checking and copying fails the copy instead of slipping through.
    Idempotent: finalizing a finalized grant returns its asset.
    """
    grant = (
        await db.execute(select(UploadGrant).where(UploadGrant.id == grant_id).with_for_update())
    ).scalar_one_or_none()
    if grant is None:
        raise GrantNotFoundError(grant_id)
    if grant.status == GrantStatus.FINALIZED:
        asset = await db.get(ArtworkAsset, grant.asset_id) if grant.asset_id else None
        if asset is None:
            raise GrantRejectedError(grant_id, "its artwork no longer exists")
        return asset, False
    if grant.status in (GrantStatus.REJECTED, GrantStatus.EXPIRED):
        raise GrantRejectedError(grant_id, grant.reason or grant.status.value)
    if grant.owner_type != OWNER or not grant.placement:
        # A grant issued when artwork could belong to a variant: that no longer exists.
        reason = "artwork belongs to products now; ask for a new grant with product_id"
        grant.status = GrantStatus.REJECTED
        grant.reason = reason
        await db.commit()
        await _delete_quietly(grant.storage_key)
        raise GrantRejectedError(grant_id, reason)
    if datetime.now(UTC) > _aware(grant.expires_at):
        grant.status = GrantStatus.EXPIRED
        grant.reason = "not finalized in time"
        await db.commit()  # persist the decision; the route is about to raise
        await _delete_quietly(grant.storage_key)
        raise GrantExpiredError(grant_id)

    stat = await r2.ahead_object(grant.storage_key)
    if stat is None:
        raise UploadMissingError(grant_id)  # grant stays pending: upload, then retry
    size, etag = stat
    try:
        if size == 0:
            raise r2.StorageError("empty file")
        if size > r2.MAX_BYTES:
            raise r2.StorageError(f"file too large: {size} > {r2.MAX_BYTES}")
        digest, dims = await r2.ainspect_object(grant.storage_key, etag, size, grant.content_type)
        key = r2.storage_key_for_digest(digest, r2.ALLOWED_CONTENT_TYPES[grant.content_type])
        await r2.acopy_object(grant.storage_key, key, grant.content_type, etag)
    except r2.StorageUnavailableError:
        raise  # transient: the grant stays pending and can be retried
    except r2.StorageError as exc:
        # The bytes are unacceptable, which is final. Persist that (the route is
        # about to raise, which rolls the session back) and remove the object.
        grant.status = GrantStatus.REJECTED
        grant.reason = str(exc)[:500]
        await db.commit()
        await _delete_quietly(grant.storage_key)
        raise

    asset, created = await _register_revision(
        db,
        grant.owner_id,
        grant.placement,
        key=key,
        digest=digest,
        size=size,
        content_type=grant.content_type,
        dims=dims,
    )
    grant.status = GrantStatus.FINALIZED
    grant.asset_id = asset.id
    await db.flush()
    await _delete_quietly(grant.storage_key)  # the validated copy is the only one that matters
    return asset, created
