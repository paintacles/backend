"""Artwork logic: validated upload, per-owner content-addressed revisions, order freeze.

Uploads validate before touching the network (fail fast, no orphaned
objects). The stored object is content-addressed and shared; every owner has
its own revision rows, so one owner's upload can never be mistaken for
another's. Freeze runs inside checkout: each order line snapshots the latest
variant artwork, so later re-uploads can never rewrite a sold print.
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
from domains.catalog.artwork_models import (
    ArtworkAsset,
    GrantStatus,
    OrderArtwork,
    OrderPrintFile,
    UploadGrant,
)
from domains.catalog.artwork_schemas import PLACEMENT_PATTERN
from domains.catalog.errors import (
    GrantExpiredError,
    GrantNotFoundError,
    GrantRejectedError,
    ProductNotFoundError,
    UploadMissingError,
    VariantNotFoundError,
)
from shared.storage import imageinfo, r2

log = logging.getLogger("paintacles.artwork")

# Print files are fetched by the provider some time after we hand them over.
FROZEN_URL_TTL_SECONDS = 24 * 3600


class ArtworkError(Exception):
    pass


async def latest_for_owner(
    db: AsyncSession, owner_type: str, owner_id: UUID, placement: str | None = None
) -> ArtworkAsset | None:
    query = select(ArtworkAsset).where(
        ArtworkAsset.owner_type == owner_type, ArtworkAsset.owner_id == owner_id
    )
    if placement is not None:
        query = query.where(ArtworkAsset.placement == placement)
    result = await db.execute(
        query.order_by(ArtworkAsset.created_at.desc(), ArtworkAsset.id.desc()).limit(1)
    )
    return result.scalar_one_or_none()


async def _register_revision(
    db: AsyncSession,
    owner_type: str,
    owner_id: UUID,
    *,
    key: str,
    digest: str,
    size: int,
    content_type: str,
    dims: tuple[int, int] | None,
    placement: str | None = None,
    source: str = "admin",
    meta: dict | None = None,
) -> tuple[ArtworkAsset, bool]:
    """Record `key` as the owner's newest artwork revision. Returns (asset, created).
    `placement` scopes "newest" to one print position (product artwork).

    If the owner's current artwork already has these exact bytes nothing is
    written (idempotent); otherwise a new revision row is appended, which makes
    it the current artwork, including when the bytes match an OLDER revision.
    """
    latest = await latest_for_owner(db, owner_type, owner_id, placement)
    if latest is not None and latest.sha256 == digest:
        return latest, False
    asset = ArtworkAsset(
        placement=placement,
        source=source,
        meta=dict(meta or {}),
        owner_type=owner_type,
        owner_id=owner_id,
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


async def _require_owner(db: AsyncSession, owner_type: str, owner_id: UUID) -> None:
    # owner_id is polymorphic (no FK), so existence is enforced here.
    if owner_type == "variant" and await catalog_repo.get_variant(db, owner_id) is None:
        raise VariantNotFoundError(owner_id)
    if owner_type == "product" and await catalog_repo.get_product(db, owner_id) is None:
        raise ProductNotFoundError(owner_id)


async def upload_asset(
    db: AsyncSession,
    owner_type: str,
    owner_id: UUID,
    data: bytes,
    content_type: str,
    *,
    placement: str | None = None,
    source: str = "admin",
    meta: dict | None = None,
    check_owner: bool = True,
) -> ArtworkAsset:
    """`check_owner=False` is for callers that already hold the owner row (the sync)."""
    extension = r2.validate_upload(data, content_type)
    if check_owner:
        await _require_owner(db, owner_type, owner_id)  # before any bytes reach storage
    digest = hashlib.sha256(data).hexdigest()
    latest = await latest_for_owner(db, owner_type, owner_id, placement)
    if latest is not None and latest.sha256 == digest:
        return latest  # the owner's current artwork is these exact bytes: idempotent
    # Raster files must be big enough to print (and readable at all) before a byte
    # is stored; PDFs have no pixel size and skip the check.
    dims = imageinfo.inspect(imageinfo.memory_reader(data), len(data), content_type)
    key = r2.storage_key_for_digest(digest, extension)
    # Same bytes under the same key overwrite themselves, so re-putting is safe
    # and keeps a revert (older bytes becoming current again) trivially correct.
    await r2.aput_bytes(key, data, content_type)
    asset, _ = await _register_revision(
        db,
        owner_type,
        owner_id,
        key=key,
        digest=digest,
        size=len(data),
        content_type=content_type,
        dims=dims,
        placement=placement,
        source=source,
        meta=meta,
    )
    return asset


# --- product artwork: one current file per print position ----------------------------------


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
                ArtworkAsset.owner_type == "product", ArtworkAsset.owner_id == product_id
            )
        )
    ).scalars()
    return current_by_placement(list(rows))


async def upload_product_artwork(
    db: AsyncSession, product_id: UUID, placement: str, data: bytes, content_type: str
) -> ArtworkAsset:
    """Admin upload: becomes the current file for `placement` and, being newer, wins
    over anything the provider sync fetched."""
    return await upload_asset(
        db, "product", product_id, data, content_type, placement=placement, source="admin"
    )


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
    db: AsyncSession,
    owner_id: UUID,
    content_type: str,
    actor: str,
    *,
    owner_type: str = "variant",
    placement: str | None = None,
) -> tuple[UploadGrant, str]:
    """Issue a signed upload for a variant's artwork, or (owner_type "product") for one print
    position of a product. Returns (grant, upload_url)."""
    if content_type not in r2.ALLOWED_CONTENT_TYPES:
        raise r2.StorageError(f"content type not allowed: {content_type}")
    if owner_type not in ("variant", "product"):
        raise ValueError(f"no uploads for {owner_type}")
    if owner_type == "product" and not (placement and re.fullmatch(PLACEMENT_PATTERN, placement)):
        raise r2.StorageError("a product upload needs a print position (placement)")
    if owner_type == "variant":
        placement = None  # variants have no print positions
    await _require_owner(db, owner_type, owner_id)
    await _expire_stale_grants(db)
    key = f"uploads/{secrets.token_hex(16)}"
    url = r2.presigned_upload_url(key, content_type, expires_in=GRANT_UPLOAD_TTL_SECONDS)
    grant = UploadGrant(
        storage_key=key,
        owner_type=owner_type,
        owner_id=owner_id,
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
    """Turn an uploaded object into an artwork revision. Returns (asset, created).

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
        grant.owner_type,
        grant.owner_id,
        key=key,
        digest=digest,
        size=size,
        content_type=grant.content_type,
        dims=dims,
        placement=grant.placement,
    )
    grant.status = GrantStatus.FINALIZED
    grant.asset_id = asset.id
    await db.flush()
    await _delete_quietly(grant.storage_key)  # the validated copy is the only one that matters
    return asset, created


async def list_order_artwork(db: AsyncSession, customer_id: UUID, order_id: UUID):
    from sqlalchemy import select

    from domains.catalog.artwork_models import OrderArtwork
    from domains.orders.errors import OrderNotFoundError
    from domains.orders.models import Order

    order = (await db.execute(select(Order).where(Order.id == order_id))).scalar_one_or_none()
    if order is None or order.customer_id != customer_id:
        raise OrderNotFoundError(order_id)  # cross-owner: 404, no oracle
    rows = (
        await db.execute(select(OrderArtwork).where(OrderArtwork.order_id == order_id))
    ).scalars()
    return list(rows)


async def latest_for_variant(db: AsyncSession, variant_id: UUID) -> ArtworkAsset | None:
    return await latest_for_owner(db, "variant", variant_id)


async def frozen_urls_for_item(db: AsyncSession, order_item_id: UUID) -> list[str]:
    """Fresh download URLs for the artwork frozen onto an order line.

    Fulfillment reads this instead of the mutable variant mapping. URLs are
    signed at call time from the immutable storage key: the 7-day URL stored at
    checkout may already have expired by the time a retry routes the order.
    """
    keys = (
        await db.execute(
            select(ArtworkAsset.storage_key)
            .join(OrderArtwork, OrderArtwork.asset_id == ArtworkAsset.id)
            .where(OrderArtwork.order_item_id == order_item_id)
            .order_by(OrderArtwork.created_at, OrderArtwork.id)
        )
    ).scalars()
    return [r2.presigned_download_url(key, expires_in=FROZEN_URL_TTL_SECONDS) for key in list(keys)]


async def frozen_print_file(db: AsyncSession, order_item_id: UUID) -> OrderPrintFile | None:
    """The mapping data frozen onto an order line, or None for an order created
    before snapshots existed (those route from the live mapping)."""
    result = await db.execute(
        select(OrderPrintFile).where(OrderPrintFile.order_item_id == order_item_id)
    )
    return result.scalar_one_or_none()


async def freeze_for_order(
    db: AsyncSession, order_id: UUID, lines: list[tuple[UUID, UUID]], provider: str
) -> int:
    """Freeze everything fulfillment will print for an order, per (order_item_id,
    variant_id): the latest variant artwork (best effort: lines without artwork get
    none) and a copy of the provider mapping for `provider`, the provider variant
    id, print-file URLs and provider refs, so editing the mapping later cannot change a sold
    order. Every line gets a mapping snapshot, even when the mapping is missing
    (empty), so a missing or empty mapping at purchase stays missing and routing
    refuses it instead of quietly using whatever was added afterwards."""
    from domains.fulfillment import repository as fulfillment_repo

    maps = {
        m.variant_id: m
        for m in await fulfillment_repo.list_maps(db, [variant_id for _, variant_id in lines])
        if m.provider == provider
    }
    frozen = 0
    for order_item_id, variant_id in lines:
        mapping = maps.get(variant_id)
        db.add(
            OrderPrintFile(
                order_item_id=order_item_id,
                provider=provider,
                provider_variant_id=mapping.provider_variant_id if mapping else None,
                urls=[str(u) for u in (mapping.print_files or {}).get("urls", [])]
                if mapping
                else [],
                provider_refs=dict(mapping.provider_refs or {}) if mapping else {},
            )
        )
        asset = await latest_for_variant(db, variant_id)
        if asset is None:
            continue
        # Storage errors propagate: selling an order whose print file cannot
        # be produced is worse than a loud checkout failure.
        print_url = r2.presigned_download_url(asset.storage_key, expires_in=7 * 24 * 3600)
        db.add(
            OrderArtwork(
                order_id=order_id,
                order_item_id=order_item_id,
                asset_id=asset.id,
                print_url=print_url,
            )
        )
        frozen += 1
    await db.flush()
    return frozen
