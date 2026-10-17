"""Catalog data access. ORM models in, ORM models out — no Pydantic here.

Reads pre-load relationships (no N+1); writes flush, never commit —
the service owns transaction boundaries, `get_db` commits.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from domains.catalog.artwork_models import ArtworkAsset
from domains.catalog.models import (
    Collection,
    CollectionMember,
    CurrencyRate,
    CurrencyRateChange,
    Product,
    ProductStatus,
    Variant,
    VariantPriceChange,
)
from shared.fx import FxRate

_DETAIL = (
    selectinload(Product.variants),
    selectinload(Product.images),
    selectinload(Product.artwork_revisions),
)


async def get_product(
    db: AsyncSession, product_id: UUID, *, for_update: bool = False
) -> Product | None:
    """`for_update` takes a row lock for check-then-write flows (status
    transitions, metafield merges, sync). populate_existing re-reads the row
    after the lock is granted, so a writer that committed while we waited is
    never overwritten with stale in-memory state."""
    stmt = select(Product).options(*_DETAIL).where(Product.id == product_id)
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_product_by_slug(db: AsyncSession, slug: str) -> Product | None:
    result = await db.execute(select(Product).options(*_DETAIL).where(Product.slug == slug))
    return result.scalar_one_or_none()


def _has_artwork():
    return exists().where(ArtworkAsset.owner_type == "product", ArtworkAsset.owner_id == Product.id)


async def list_products(
    db: AsyncSession,
    limit: int,
    offset: int,
    status: ProductStatus | None = None,
    has_artwork: bool | None = None,
) -> tuple[list[Product], int]:
    """`status` filters items AND the total, so a public caller can neither see
    nor count products that are not live. `has_artwork` keeps products with (True)
    or without (False) any print file; it filters the total the same way."""
    query = select(Product).options(*_DETAIL)
    count = select(func.count()).select_from(Product)
    if status is not None:
        query = query.where(Product.status == status)
        count = count.where(Product.status == status)
    if has_artwork is not None:
        flag = _has_artwork() if has_artwork else ~_has_artwork()
        query = query.where(flag)
        count = count.where(flag)
    items = (
        await db.execute(
            query.order_by(Product.created_at.desc(), Product.id.desc()).limit(limit).offset(offset)
        )
    ).scalars()
    total = await db.scalar(count)
    return list(items), total or 0


async def iter_products(
    db: AsyncSession, batch: int = 200, *, detail: bool = True
) -> AsyncIterator[list[Product]]:
    """Every product, one page at a time, oldest first. Ascending order is
    stable under concurrent inserts (new rows land after the last page), so a
    full scan never skips or repeats a product. `detail=False` skips the
    variants/images loads for callers that only read scalar columns."""
    offset = 0
    while True:
        query = select(Product)
        if detail:
            query = query.options(*_DETAIL)
        page = list(
            (
                await db.execute(
                    query.order_by(Product.created_at, Product.id).limit(batch).offset(offset)
                )
            ).scalars()
        )
        if not page:
            return
        yield page
        if len(page) < batch:
            return
        offset += batch


async def get_products_by_ids(db: AsyncSession, ids: list[UUID]) -> list[Product]:
    """These products with their detail loaded, in the order of `ids` (unknown ids drop out)."""
    if not ids:
        return []
    rows = await db.execute(select(Product).options(*_DETAIL).where(Product.id.in_(ids)))
    by_id = {product.id: product for product in rows.scalars()}
    return [by_id[i] for i in ids if i in by_id]


async def catalog_version(db: AsyncSession) -> tuple:
    """A cheap fingerprint of everything a smart collection's rules read: how many products
    and variants exist and when either last changed. Two aggregates, no row data."""
    products = (await db.execute(select(func.count(), func.max(Product.updated_at)))).one()
    variants = (await db.execute(select(func.count(), func.max(Variant.updated_at)))).one()
    return (*products, *variants)


async def get_variant(db: AsyncSession, variant_id: UUID) -> Variant | None:
    result = await db.execute(select(Variant).where(Variant.id == variant_id))
    return result.scalar_one_or_none()


async def slug_exists(db: AsyncSession, slug: str) -> bool:
    return (
        await db.execute(select(Product.id).where(Product.slug == slug).limit(1))
    ).scalar_one_or_none() is not None


async def skus_exist(db: AsyncSession, skus: list[str]) -> set[str]:
    if not skus:
        return set()
    rows = await db.execute(select(Variant.sku).where(Variant.sku.in_(skus)))
    return set(rows.scalars())


async def save(db: AsyncSession, *instances: object) -> None:
    db.add_all(instances)
    await db.flush()
    # Flush expires server-computed columns (server_default/onupdate). Reload
    # them now, in async context, so callers never touch expired state during
    # response serialization (MissingGreenlet). Relationships are the
    # service's job — see service.create's explicit refresh.
    for instance in instances:
        await db.refresh(instance)


async def delete(db: AsyncSession, instance: object) -> None:
    await db.delete(instance)
    await db.flush()


async def list_collections(
    db: AsyncSession, limit: int, offset: int
) -> tuple[list[Collection], int]:
    result = await db.execute(
        select(Collection)
        .order_by(Collection.created_at.desc(), Collection.id.desc())
        .limit(limit)
        .offset(offset)
    )
    total = await db.scalar(select(func.count()).select_from(Collection))
    return list(result.scalars()), total or 0


async def get_variants_with_status(
    db: AsyncSession, variant_ids: list[UUID]
) -> dict[UUID, tuple[Variant, ProductStatus]]:
    """Bulk variant load for checkout, with each parent product's status."""
    if not variant_ids:
        return {}
    rows = (
        await db.execute(
            select(Variant, Product.status)
            .join(Product, Product.id == Variant.product_id)
            .where(Variant.id.in_(variant_ids))
        )
    ).all()
    return {variant.id: (variant, status) for variant, status in rows}


async def get_collection(db: AsyncSession, collection_id: UUID) -> Collection | None:
    result = await db.execute(
        select(Collection)
        .options(selectinload(Collection.members))
        .where(Collection.id == collection_id)
    )
    return result.scalar_one_or_none()


async def get_member(
    db: AsyncSession, collection_id: UUID, product_id: UUID
) -> CollectionMember | None:
    result = await db.execute(
        select(CollectionMember).where(
            CollectionMember.collection_id == collection_id,
            CollectionMember.product_id == product_id,
        )
    )
    return result.scalar_one_or_none()


async def collection_slug_exists(db: AsyncSession, slug: str) -> bool:
    return (
        await db.execute(select(Collection.id).where(Collection.slug == slug).limit(1))
    ).scalar_one_or_none() is not None


async def list_price_changes(
    db: AsyncSession, variant_id: UUID, limit: int, offset: int
) -> tuple[list[VariantPriceChange], int]:
    where = VariantPriceChange.variant_id == variant_id
    rows = (
        await db.execute(
            select(VariantPriceChange)
            .where(where)
            .order_by(VariantPriceChange.created_at.desc(), VariantPriceChange.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars()
    total = await db.scalar(select(func.count()).select_from(VariantPriceChange).where(where))
    return list(rows), total or 0


async def get_collection_by_slug(db: AsyncSession, slug: str) -> Collection | None:
    result = await db.execute(select(Collection).where(Collection.slug == slug))
    return result.scalar_one_or_none()


async def list_collection_members(
    db: AsyncSession, collection_id: UUID, limit: int, offset: int, status: ProductStatus | None
) -> tuple[list[Product], int]:
    """A manual collection's products in member order. `status` filters items and
    the total together, so the public cannot count what it cannot see."""
    base = (
        select(Product)
        .join(CollectionMember, CollectionMember.product_id == Product.id)
        .where(CollectionMember.collection_id == collection_id)
    )
    count = (
        select(func.count())
        .select_from(Product)
        .join(CollectionMember, CollectionMember.product_id == Product.id)
        .where(CollectionMember.collection_id == collection_id)
    )
    if status is not None:
        base = base.where(Product.status == status)
        count = count.where(Product.status == status)
    rows = (
        await db.execute(
            base.options(*_DETAIL)
            .order_by(CollectionMember.position, Product.created_at.desc(), Product.id)
            .limit(limit)
            .offset(offset)
        )
    ).scalars()
    total = await db.scalar(count)
    return list(rows), total or 0


async def delete_member(db: AsyncSession, collection_id: UUID, product_id: UUID) -> bool:
    member = await get_member(db, collection_id, product_id)
    if member is None:
        return False
    await db.delete(member)
    await db.flush()
    return True


def _fx(row: CurrencyRate) -> FxRate:
    return FxRate(
        currency=row.currency,
        per_usd=Decimal(str(row.per_usd)),
        round_step_minor=row.round_step_minor,
        set_at=row.updated_at,
    )


async def get_rate(db: AsyncSession, currency: str) -> FxRate | None:
    row = (
        await db.execute(select(CurrencyRate).where(CurrencyRate.currency == currency))
    ).scalar_one_or_none()
    return _fx(row) if row else None


async def list_rates(db: AsyncSession) -> dict[str, FxRate]:
    rows = (await db.execute(select(CurrencyRate).order_by(CurrencyRate.currency))).scalars()
    return {row.currency: _fx(row) for row in rows}


async def upsert_rate(
    db: AsyncSession,
    currency: str,
    per_usd: Decimal,
    round_step_minor: int,
    actor: str,
    reason: str,
) -> FxRate:
    """Write the rate and its trail row together (same flush)."""
    row = (
        await db.execute(select(CurrencyRate).where(CurrencyRate.currency == currency))
    ).scalar_one_or_none()
    db.add(
        CurrencyRateChange(
            currency=currency,
            old_per_usd=Decimal(str(row.per_usd)) if row else None,
            new_per_usd=per_usd,
            old_step=row.round_step_minor if row else None,
            new_step=round_step_minor,
            actor=actor,
            reason=reason,
            # Python clock, not now(): edits in one transaction must still order.
            created_at=datetime.now(UTC),
        )
    )
    if row is None:
        row = CurrencyRate(
            currency=currency, per_usd=per_usd, round_step_minor=round_step_minor, updated_by=actor
        )
        db.add(row)
    else:
        row.per_usd = per_usd
        row.round_step_minor = round_step_minor
        row.updated_by = actor
        row.updated_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(row)
    return _fx(row)


async def recent_rate_changes(db: AsyncSession, limit: int = 20) -> list[CurrencyRateChange]:
    rows = await db.execute(
        select(CurrencyRateChange).order_by(CurrencyRateChange.created_at.desc()).limit(limit)
    )
    return list(rows.scalars())
