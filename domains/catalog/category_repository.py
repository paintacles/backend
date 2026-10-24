"""Category data access. ORM models in, ORM models out. Writes flush, never commit: the
service owns the transaction."""

from uuid import UUID

from sqlalchemy import delete as sql_delete
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog.models import (
    Category,
    CategoryImage,
    CategoryPageImage,
    Product,
    ProductImage,
    ProductStatus,
)


async def list_categories(db: AsyncSession) -> list[Category]:
    """Every category in the owner's order (the fallback sorts last by its position)."""
    result = await db.execute(select(Category).order_by(Category.position, Category.id))
    return list(result.scalars())


async def get(db: AsyncSession, category_id: UUID, *, for_update: bool = False) -> Category | None:
    stmt = select(Category).where(Category.id == category_id)
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(stmt)).scalar_one_or_none()


async def get_by_uid(db: AsyncSession, uid: str) -> Category | None:
    return (await db.execute(select(Category).where(Category.uid == uid))).scalar_one_or_none()


async def get_by_slug(db: AsyncSession, slug: str) -> Category | None:
    """The first category with this slug in the owner's order (slugs are not unique)."""
    return (
        await db.execute(
            select(Category).where(Category.slug == slug).order_by(Category.position).limit(1)
        )
    ).scalar_one_or_none()


async def get_fallback(db: AsyncSession) -> Category | None:
    return (
        await db.execute(select(Category).where(Category.is_fallback.is_(True)))
    ).scalar_one_or_none()


async def next_position(db: AsyncSession) -> int:
    """After the last ordinary category (the fallback keeps its place at the end)."""
    top = await db.scalar(
        select(func.max(Category.position)).where(Category.is_fallback.is_(False))
    )
    return 0 if top is None else top + 1


async def product_counts(db: AsyncSession, status: ProductStatus | None = None) -> dict[UUID, int]:
    """How many products each category holds, in one query (`status` None: every status)."""
    query = (
        select(Product.category_id, func.count(Product.id))
        .where(Product.category_id.is_not(None))
        .group_by(Product.category_id)
    )
    if status is not None:
        query = query.where(Product.status == status)
    return {category_id: n for category_id, n in (await db.execute(query)).all()}


async def count_products(db: AsyncSession, category_id: UUID) -> int:
    return (
        await db.scalar(select(func.count(Product.id)).where(Product.category_id == category_id))
        or 0
    )


async def images(
    db: AsyncSession, category_ids: list[UUID]
) -> dict[tuple[UUID, str], CategoryImage]:
    """Own pictures of these categories, by (category, slot): one query."""
    if not category_ids:
        return {}
    rows = (
        await db.execute(select(CategoryImage).where(CategoryImage.category_id.in_(category_ids)))
    ).scalars()
    return {(row.category_id, row.slot): row for row in rows}


async def get_image(db: AsyncSession, category_id: UUID, slot: str) -> CategoryImage | None:
    return (
        await db.execute(
            select(CategoryImage).where(
                CategoryImage.category_id == category_id, CategoryImage.slot == slot
            )
        )
    ).scalar_one_or_none()


async def page_images(db: AsyncSession) -> dict[str, CategoryPageImage]:
    rows = (await db.execute(select(CategoryPageImage))).scalars()
    return {row.slot: row for row in rows}


async def get_page_image(db: AsyncSession, slot: str) -> CategoryPageImage | None:
    return (
        await db.execute(select(CategoryPageImage).where(CategoryPageImage.slot == slot))
    ).scalar_one_or_none()


async def first_product_images(
    db: AsyncSession, category_ids: list[UUID]
) -> dict[UUID, ProductImage]:
    """For each category, the first picture of its newest live product that has one: the card
    picture a category falls back to. One query for all of them (a window ranks each
    category's pictures)."""
    if not category_ids:
        return {}
    ranked = (
        select(
            ProductImage.id.label("image_id"),
            Product.category_id.label("category_id"),
            func.row_number()
            .over(
                partition_by=Product.category_id,
                order_by=(
                    Product.created_at.desc(),
                    Product.id.desc(),
                    ProductImage.position,
                    ProductImage.id,
                ),
            )
            .label("rank"),
        )
        .join(Product, Product.id == ProductImage.product_id)
        .where(Product.status == ProductStatus.ACTIVE, Product.category_id.in_(category_ids))
        .subquery()
    )
    rows = (
        await db.execute(
            select(ranked.c.category_id, ProductImage)
            .join(ProductImage, ProductImage.id == ranked.c.image_id)
            .where(ranked.c.rank == 1)
        )
    ).all()
    return {category_id: image for category_id, image in rows}


async def auto_products(db: AsyncSession) -> list[tuple[UUID, dict, UUID | None]]:
    """(id, metafields, current category) of every product the word lists decide for. Only the
    columns matching needs, so a reclassify does not load variants or images."""
    rows = await db.execute(
        select(Product.id, Product.metafields, Product.category_id).where(
            Product.category_source != "manual"
        )
    )
    return [(pid, meta, cid) for pid, meta, cid in rows]


async def assign_products(db: AsyncSession, product_ids: list[UUID], category_id: UUID) -> None:
    """Point these products at a category (the source is left as it is)."""
    if product_ids:
        await db.execute(
            update(Product).where(Product.id.in_(product_ids)).values(category_id=category_id)
        )


async def products_in(
    db: AsyncSession, category_id: UUID, status: ProductStatus | None = None
) -> list[Product]:
    query = select(Product).where(Product.category_id == category_id).order_by(Product.created_at)
    if status is not None:
        query = query.where(Product.status == status)
    return list((await db.execute(query)).scalars().unique())


async def clear_manual_in(db: AsyncSession, category_id: UUID) -> None:
    """Hand the category's manually placed products back to the word lists (their category is
    about to disappear, so a manual choice of it can no longer hold)."""
    await db.execute(
        update(Product)
        .where(Product.category_id == category_id, Product.category_source == "manual")
        .values(category_source="auto")
    )


async def delete_category(db: AsyncSession, category: Category) -> None:
    """Remove the category with its pictures (explicitly, so it does not depend on the
    database enforcing the foreign keys' cascade). Its products must already be moved."""
    await db.execute(sql_delete(CategoryImage).where(CategoryImage.category_id == category.id))
    await db.delete(category)
    await db.flush()


async def all_products(db: AsyncSession) -> list[tuple[UUID, dict, UUID | None]]:
    """(id, metafields, category) of every product, whoever placed it: the clues the word picker
    counts."""
    rows = await db.execute(select(Product.id, Product.metafields, Product.category_id))
    return [(pid, meta, cid) for pid, meta, cid in rows]
