"""Artwork logic: validated upload, content-addressed revisions, order freeze.

Uploads validate before touching the network (fail fast, no orphaned
objects). Freeze runs inside checkout: each order line snapshots the latest
variant artwork, so later re-uploads can never rewrite a sold print.
"""

import hashlib
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog.artwork_models import ArtworkAsset, OrderArtwork
from shared.storage import r2


class ArtworkError(Exception):
    pass


async def upload_asset(
    db: AsyncSession,
    owner_type: str,
    owner_id: UUID,
    data: bytes,
    content_type: str,
) -> ArtworkAsset:
    extension = r2.validate_upload(data, content_type)
    key = r2.storage_key(data, extension)
    existing = (
        await db.execute(select(ArtworkAsset).where(ArtworkAsset.storage_key == key))
    ).scalar_one_or_none()
    if existing is not None:
        return existing  # identical bytes: deduplicate, don't re-store
    await r2.aput_bytes(key, data, content_type)
    asset = ArtworkAsset(
        owner_type=owner_type,
        owner_id=owner_id,
        storage_key=key,
        sha256=hashlib.sha256(data).hexdigest(),
        byte_size=len(data),
        content_type=content_type,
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
    result = await db.execute(
        select(ArtworkAsset)
        .where(ArtworkAsset.owner_type == "variant", ArtworkAsset.owner_id == variant_id)
        .order_by(ArtworkAsset.created_at.desc(), ArtworkAsset.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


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
