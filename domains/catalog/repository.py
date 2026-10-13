"""Catalog data access. ORM models in, ORM models out — no Pydantic here.

Reads pre-load relationships (no N+1); writes flush, never commit —
the service owns transaction boundaries, `get_db` commits.
"""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from domains.catalog.models import (
    Collection,
    CollectionMember,
    Product,
    ProductStatus,
    Variant,
)

_DETAIL = (selectinload(Product.variants), selectinload(Product.images))


async def get_product(db: AsyncSession, product_id: UUID) -> Product | None:
    result = await db.execute(select(Product).options(*_DETAIL).where(Product.id == product_id))
    return result.scalar_one_or_none()


async def get_product_by_slug(db: AsyncSession, slug: str) -> Product | None:
    result = await db.execute(select(Product).options(*_DETAIL).where(Product.slug == slug))
    return result.scalar_one_or_none()


async def list_products(db: AsyncSession, limit: int, offset: int) -> tuple[list[Product], int]:
    items = (
        await db.execute(
            select(Product)
            .options(*_DETAIL)
            .order_by(Product.created_at.desc(), Product.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars()
    total = await db.scalar(select(func.count()).select_from(Product))
    return list(items), total or 0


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
