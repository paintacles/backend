"""Catalog data access. ORM models in, ORM models out — no Pydantic here.

Reads pre-load relationships (no N+1); writes flush, never commit —
the service owns transaction boundaries, `get_db` commits.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, exists, func, or_, select
from sqlalchemy import delete as sql_delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from domains.catalog.artwork_models import ArtworkAsset
from domains.catalog.models import (
    Category,
    Collection,
    CollectionExclusion,
    CollectionImage,
    CollectionMember,
    CurrencyRate,
    CurrencyRateChange,
    Product,
    ProductImage,
    ProductStatus,
    Variant,
    VariantPriceChange,
)
from shared.fx import FxRate
from shared.handles import new_uid

_DETAIL = (
    selectinload(Product.variants),
    selectinload(Product.images),
    selectinload(Product.artwork_revisions),
)

_FEED_DETAIL = (
    selectinload(Product.variants),
    selectinload(Product.images),
    selectinload(Product.category),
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


async def get_product_by_uid(db: AsyncSession, uid: str) -> Product | None:
    result = await db.execute(select(Product).options(*_DETAIL).where(Product.uid == uid))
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


async def list_feed_products(db: AsyncSession, channel: str = "pinterest") -> list[Product]:
    """Active products eligible for external channel feeds (channel flag not false)."""
    query = (
        select(Product)
        .options(*_FEED_DETAIL)
        .where(Product.status == ProductStatus.ACTIVE)
        .order_by(Product.created_at.desc(), Product.id.desc())
    )
    rows = (await db.execute(query)).scalars().all()
    result = []
    for p in rows:
        meta = p.metafields or {}
        channels = meta.get("channels")
        if isinstance(channels, dict) and channels.get(channel) is False:
            continue
        result.append(p)
    return result


async def get_variant(db: AsyncSession, variant_id: UUID) -> Variant | None:
    result = await db.execute(select(Variant).where(Variant.id == variant_id))
    return result.scalar_one_or_none()


async def free_uid(db: AsyncSession, model: type[Product | Collection | Category]) -> str:
    """A uid no row of `model` has. The unique index still decides a race, which at 8.5e11
    ids is a one-in-a-million event that surfaces as a retryable error."""
    while True:
        uid = new_uid()
        taken = await db.scalar(select(model.id).where(model.uid == uid).limit(1))
        if taken is None:
            return uid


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


async def all_collections(db: AsyncSession) -> list[Collection]:
    """Every collection in the listing order. There are few; the public list needs all of them
    to know which are empty before it pages."""
    result = await db.execute(
        select(Collection).order_by(Collection.created_at.desc(), Collection.id.desc())
    )
    return list(result.scalars())


async def product_counts(
    db: AsyncSession, memberships: dict[UUID, ColumnElement[bool]], status: ProductStatus | None
) -> dict[UUID, int]:
    """How many products each collection shows, in one query: a single pass over the products
    with one conditional sum per collection (`memberships` maps a collection to its "this
    product is shown" clause), so the cost is one query however many collections ask."""
    if not memberships:
        return {}
    ids = list(memberships)
    columns = [
        func.coalesce(func.sum(case((memberships[cid], 1), else_=0)), 0).label(f"c{i}")
        for i, cid in enumerate(ids)
    ]
    query = select(*columns).select_from(Product)
    if status is not None:
        query = query.where(Product.status == status)
    row = (await db.execute(query)).one()
    return {cid: int(row[i]) for i, cid in enumerate(ids)}


async def nonempty_collections(
    db: AsyncSession, memberships: dict[UUID, ColumnElement[bool]], status: ProductStatus
) -> set[UUID]:
    """Which collections show at least one product in `status`, in one query: one EXISTS per
    collection, each stopping at its first match, so the cost does not grow with every
    product the way a full count does."""
    if not memberships:
        return set()
    ids = list(memberships)
    columns = [
        select(Product.id).where(Product.status == status, memberships[cid]).exists().label(f"c{i}")
        for i, cid in enumerate(ids)
    ]
    row = (await db.execute(select(*columns))).one()
    return {cid for i, cid in enumerate(ids) if row[i]}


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


async def get_collection(
    db: AsyncSession, collection_id: UUID, *, for_update: bool = False
) -> Collection | None:
    """`for_update` takes the row lock that serializes changes to one collection's
    rule, slug and member order. Members are not loaded; ask for them when needed."""
    query = select(Collection).where(Collection.id == collection_id)
    if for_update:
        query = query.with_for_update(of=Collection)
    return (await db.execute(query)).scalar_one_or_none()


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


async def get_collection_by_uid(db: AsyncSession, uid: str) -> Collection | None:
    result = await db.execute(select(Collection).where(Collection.uid == uid))
    return result.scalar_one_or_none()


def _pinned(collection_id: UUID) -> ColumnElement[bool]:
    """The product is a pinned member of this collection."""
    return exists().where(
        CollectionMember.collection_id == collection_id, CollectionMember.product_id == Product.id
    )


def not_excluded(collection_id: UUID) -> ColumnElement[bool]:
    """The product is not on this collection's exclusion list."""
    return ~exists().where(
        CollectionExclusion.collection_id == collection_id,
        CollectionExclusion.product_id == Product.id,
    )


async def get_exclusion(
    db: AsyncSession, collection_id: UUID, product_id: UUID
) -> CollectionExclusion | None:
    return (
        await db.execute(
            select(CollectionExclusion).where(
                CollectionExclusion.collection_id == collection_id,
                CollectionExclusion.product_id == product_id,
            )
        )
    ).scalar_one_or_none()


async def delete_exclusion(db: AsyncSession, collection_id: UUID, product_id: UUID) -> bool:
    exclusion = await get_exclusion(db, collection_id, product_id)
    if exclusion is None:
        return False
    await db.delete(exclusion)
    await db.flush()
    return True


async def list_exclusions(
    db: AsyncSession, collection_id: UUID, limit: int, offset: int
) -> tuple[list[tuple[CollectionExclusion, Product]], int]:
    where = CollectionExclusion.collection_id == collection_id
    rows = (
        await db.execute(
            select(CollectionExclusion, Product)
            .join(Product, Product.id == CollectionExclusion.product_id)
            .where(where)
            .order_by(Product.title, Product.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    total = await db.scalar(select(func.count()).select_from(CollectionExclusion).where(where))
    return [(e, p) for e, p in rows], total or 0


async def exclusion_counts(db: AsyncSession, collection_ids: list[UUID]) -> dict[UUID, int]:
    if not collection_ids:
        return {}
    rows = await db.execute(
        select(CollectionExclusion.collection_id, func.count())
        .where(CollectionExclusion.collection_id.in_(collection_ids))
        .group_by(CollectionExclusion.collection_id)
    )
    return {collection_id: n for collection_id, n in rows.all()}


async def collection_images(
    db: AsyncSession, collection_ids: list[UUID]
) -> dict[tuple[UUID, str], CollectionImage]:
    """Own pictures of these collections, by (collection, slot): one query."""
    if not collection_ids:
        return {}
    rows = (
        await db.execute(
            select(CollectionImage).where(CollectionImage.collection_id.in_(collection_ids))
        )
    ).scalars()
    return {(row.collection_id, row.slot): row for row in rows}


async def get_collection_image(
    db: AsyncSession, collection_id: UUID, slot: str
) -> CollectionImage | None:
    return (
        await db.execute(
            select(CollectionImage).where(
                CollectionImage.collection_id == collection_id, CollectionImage.slot == slot
            )
        )
    ).scalar_one_or_none()


async def first_member_image(
    db: AsyncSession, collection_id: UUID, rule: ColumnElement[bool] | None
) -> ProductImage | None:
    """The first picture of the collection's first live product that has one, in the order
    shoppers see the collection (pinned members first, then rule matches newest first). One
    query; callers ask only for collections that have no picture of their own."""
    pin = and_(
        CollectionMember.collection_id == collection_id, CollectionMember.product_id == Product.id
    )
    query = select(ProductImage).join(Product, Product.id == ProductImage.product_id)
    if rule is None:
        query = query.join(CollectionMember, pin)
    else:
        query = query.outerjoin(CollectionMember, pin).where(
            or_(CollectionMember.id.is_not(None), rule)
        )
    return (
        await db.execute(
            query.where(Product.status == ProductStatus.ACTIVE)
            .order_by(
                case((CollectionMember.id.is_(None), 1), else_=0),
                CollectionMember.position,
                Product.created_at.desc(),
                Product.id.desc(),
                ProductImage.position,
                ProductImage.id,
            )
            .limit(1)
        )
    ).scalar_one_or_none()


async def delete_collection(db: AsyncSession, collection: Collection) -> None:
    """Remove the collection with its pins and exclusions (explicitly, so it does not depend
    on the database enforcing the foreign keys' cascade)."""
    await db.execute(
        sql_delete(CollectionExclusion).where(CollectionExclusion.collection_id == collection.id)
    )
    await db.execute(
        sql_delete(CollectionImage).where(CollectionImage.collection_id == collection.id)
    )
    await db.delete(collection)
    await db.flush()


async def list_collection_products(
    db: AsyncSession,
    collection_id: UUID,
    rule: ColumnElement[bool] | None,
    limit: int,
    offset: int,
    status: ProductStatus | None,
) -> tuple[list[Product], int]:
    """A collection's products: pinned members first (member order), then, for a rule-driven
    collection, the products the rule matches, newest first. One query decides both, so the
    page and the total always agree. `status` filters items and the total together, so the
    public cannot count what it cannot see."""
    pin = and_(
        CollectionMember.collection_id == collection_id, CollectionMember.product_id == Product.id
    )
    if rule is None:
        base = select(Product).join(CollectionMember, pin)
        count = select(func.count()).select_from(Product).join(CollectionMember, pin)
    else:
        base = (
            select(Product)
            .outerjoin(CollectionMember, pin)
            .where(or_(CollectionMember.id.is_not(None), rule))
        )
        count = (
            select(func.count())
            .select_from(Product)
            .outerjoin(CollectionMember, pin)
            .where(or_(CollectionMember.id.is_not(None), rule))
        )
    if status is not None:
        base = base.where(Product.status == status)
        count = count.where(Product.status == status)
    rows = (
        await db.execute(
            base.options(*_DETAIL)
            .order_by(
                case((CollectionMember.id.is_(None), 1), else_=0),
                CollectionMember.position,
                Product.created_at.desc(),
                Product.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    ).scalars()
    total = await db.scalar(count)
    return list(rows), total or 0


async def count_unpinned_matches(
    db: AsyncSession,
    collection_id: UUID,
    gained: ColumnElement[bool],
    status: ProductStatus | None = None,
) -> int:
    """Products satisfying `gained` that are not pinned (a pinned product shows either way)."""
    query = select(func.count()).select_from(Product).where(gained, ~_pinned(collection_id))
    if status is not None:
        query = query.where(Product.status == status)
    return await db.scalar(query) or 0


async def unpinned_match_ids(
    db: AsyncSession, collection_id: UUID, rule: ColumnElement[bool]
) -> list[UUID]:
    """Every product the rule matches that is not yet pinned, in the order the collection
    would show them (newest first). Ids only: the catalog is never loaded."""
    rows = await db.execute(
        select(Product.id)
        .where(rule, ~_pinned(collection_id))
        .order_by(Product.created_at.desc(), Product.id.desc())
    )
    return list(rows.scalars())


async def member_counts(db: AsyncSession, collection_ids: list[UUID]) -> dict[UUID, int]:
    if not collection_ids:
        return {}
    rows = await db.execute(
        select(CollectionMember.collection_id, func.count())
        .where(CollectionMember.collection_id.in_(collection_ids))
        .group_by(CollectionMember.collection_id)
    )
    return {collection_id: n for collection_id, n in rows.all()}


async def next_member_position(db: AsyncSession, collection_id: UUID) -> int:
    top = await db.scalar(
        select(func.max(CollectionMember.position)).where(
            CollectionMember.collection_id == collection_id
        )
    )
    return 0 if top is None else top + 1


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
