"""Artwork logic: validated upload, per-owner content-addressed revisions, order freeze.

Uploads validate before touching the network (fail fast, no orphaned
objects). The stored object is content-addressed and shared; every owner has
its own revision rows, so one owner's upload can never be mistaken for
another's. Freeze runs inside checkout: each order line snapshots the latest
variant artwork, so later re-uploads can never rewrite a sold print.
"""

import hashlib
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import repository as catalog_repo
from domains.catalog.artwork_models import ArtworkAsset, OrderArtwork
from domains.catalog.errors import VariantNotFoundError
from shared.storage import r2

# Print files are fetched by the provider some time after we hand them over.
FROZEN_URL_TTL_SECONDS = 24 * 3600


class ArtworkError(Exception):
    pass


async def latest_for_owner(
    db: AsyncSession, owner_type: str, owner_id: UUID
) -> ArtworkAsset | None:
    result = await db.execute(
        select(ArtworkAsset)
        .where(ArtworkAsset.owner_type == owner_type, ArtworkAsset.owner_id == owner_id)
        .order_by(ArtworkAsset.created_at.desc(), ArtworkAsset.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def upload_asset(
    db: AsyncSession,
    owner_type: str,
    owner_id: UUID,
    data: bytes,
    content_type: str,
) -> ArtworkAsset:
    extension = r2.validate_upload(data, content_type)
    # owner_id is polymorphic (no FK), so existence is enforced here, before any
    # bytes reach storage.
    if owner_type == "variant" and await catalog_repo.get_variant(db, owner_id) is None:
        raise VariantNotFoundError(owner_id)
    digest = hashlib.sha256(data).hexdigest()
    latest = await latest_for_owner(db, owner_type, owner_id)
    if latest is not None and latest.sha256 == digest:
        return latest  # the owner's current artwork is these exact bytes: idempotent
    key = r2.storage_key(data, extension)
    # Same bytes under the same key overwrite themselves, so re-putting is safe
    # and keeps a revert (older bytes becoming current again) trivially correct.
    await r2.aput_bytes(key, data, content_type)
    asset = ArtworkAsset(
        owner_type=owner_type,
        owner_id=owner_id,
        storage_key=key,
        sha256=digest,
        byte_size=len(data),
        content_type=content_type,
        # Set in Python, not by the column default: now() is the TRANSACTION start
        # in Postgres, so two revisions in one transaction would tie and "latest"
        # would fall to a random UUID.
        created_at=datetime.now(UTC),
    )
    db.add(asset)
    await db.flush()
    await db.refresh(asset)
    return asset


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


async def freeze_for_order(db: AsyncSession, order_id: UUID, lines: list[tuple[UUID, UUID]]) -> int:
    """Snapshot latest variant artwork per (order_item_id, variant_id). Best
    effort per line: lines without artwork simply get no snapshot (provider
    print files from the variant map still apply)."""
    frozen = 0
    for order_item_id, variant_id in lines:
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
