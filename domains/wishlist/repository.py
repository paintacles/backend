"""Wishlist SQL. Every customer-facing read is scoped to the owner; the sweep helpers at the
bottom are the only functions that look across customers."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog.models import Product, ProductImage, Variant
from domains.customers.models import Customer
from domains.wishlist.models import WishlistItem


async def lock_owner(db: AsyncSession, customer_id: UUID) -> None:
    """Serialise one customer's adds. Counting rows and then inserting is not atomic, so two
    devices adding at the cap could both pass the count; holding the customer's row until commit
    makes the second wait and count again."""
    await db.execute(select(Customer.id).where(Customer.id == customer_id).with_for_update())


async def count(db: AsyncSession, customer_id: UUID) -> int:
    return (
        await db.execute(
            select(func.count())
            .select_from(WishlistItem)
            .where(WishlistItem.customer_id == customer_id)
        )
    ).scalar_one()


async def get(
    db: AsyncSession, customer_id: UUID, variant_id: UUID, *, for_update: bool = False
) -> WishlistItem | None:
    query = select(WishlistItem).where(
        WishlistItem.customer_id == customer_id, WishlistItem.variant_id == variant_id
    )
    if for_update:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()


async def add(db: AsyncSession, customer_id: UUID, variant_id: UUID) -> WishlistItem:
    item = WishlistItem(customer_id=customer_id, variant_id=variant_id)
    db.add(item)
    await db.flush()
    return item


async def delete(db: AsyncSession, item: WishlistItem) -> None:
    await db.delete(item)
    await db.flush()


async def list_page(
    db: AsyncSession, customer_id: UUID, limit: int, offset: int
) -> list[tuple[WishlistItem, Variant, Product]]:
    """One page of saved variants, newest first, with their variant and product in one query
    (the page is rendered without a lazy load)."""
    rows = await db.execute(
        select(WishlistItem, Variant, Product)
        .join(Variant, Variant.id == WishlistItem.variant_id)
        .join(Product, Product.id == Variant.product_id)
        .where(WishlistItem.customer_id == customer_id)
        .order_by(WishlistItem.created_at.desc(), WishlistItem.id)
        .limit(limit)
        .offset(offset)
    )
    return [(i, v, p) for i, v, p in rows.all()]


async def images_for(
    db: AsyncSession, product_ids: Sequence[UUID]
) -> dict[UUID, list[ProductImage]]:
    """Images of the given products, in display order."""
    if not product_ids:
        return {}
    rows = (
        (
            await db.execute(
                select(ProductImage)
                .where(ProductImage.product_id.in_(list(product_ids)))
                .order_by(ProductImage.position, ProductImage.id)
            )
        )
        .scalars()
        .all()
    )
    out: dict[UUID, list[ProductImage]] = {}
    for image in rows:
        out.setdefault(image.product_id, []).append(image)
    return out


async def variant_with_product(
    db: AsyncSession, variant_id: UUID
) -> tuple[Variant, Product] | None:
    row = (
        await db.execute(
            select(Variant, Product)
            .join(Product, Product.id == Variant.product_id)
            .where(Variant.id == variant_id)
        )
    ).first()
    return None if row is None else (row[0], row[1])


# -- sweep helpers --------------------------------------------------------------------------------


async def mark_restocked(db: AsyncSession, variant_ids: Sequence[UUID], now: datetime) -> int:
    """Stamp every saved copy of these variants as back in stock. One statement, however many
    customers saved them."""
    if not variant_ids:
        return 0
    result = await db.execute(
        update(WishlistItem)
        .where(WishlistItem.variant_id.in_(list(variant_ids)))
        .values(restocked_at=now)
    )
    return result.rowcount or 0


def _waiting():
    return WishlistItem.restocked_at.is_not(None) & or_(
        WishlistItem.notified_at.is_(None), WishlistItem.notified_at < WishlistItem.restocked_at
    )


async def customers_waiting(db: AsyncSession, limit: int) -> list[Customer]:
    """Customers with at least one back-in-stock item they have not been told about: a live,
    verified account, oldest waiting first. The rows are locked and locked ones skipped, so two
    runs in flight at once (a slow scheduler tick and a mirror call) take different customers
    instead of both emailing the same one."""
    since = func.min(WishlistItem.restocked_at)
    ids = (
        select(WishlistItem.customer_id)
        .where(_waiting())
        .group_by(WishlistItem.customer_id)
        .order_by(since, WishlistItem.customer_id)
        .limit(limit)
    )
    rows = await db.execute(
        select(Customer)
        .where(
            Customer.id.in_(ids),
            Customer.deleted_at.is_(None),
            Customer.email_verified_at.is_not(None),
        )
        .order_by(Customer.id)
        .with_for_update(skip_locked=True, of=Customer)
    )
    return list(rows.scalars().all())


async def waiting_items(
    db: AsyncSession, customer_id: UUID
) -> list[tuple[WishlistItem, Variant, Product]]:
    """The customer's back-in-stock items, most recently restocked first."""
    rows = await db.execute(
        select(WishlistItem, Variant, Product)
        .join(Variant, Variant.id == WishlistItem.variant_id)
        .join(Product, Product.id == Variant.product_id)
        .where(WishlistItem.customer_id == customer_id, _waiting())
        .order_by(WishlistItem.restocked_at.desc(), WishlistItem.id)
    )
    return [(i, v, p) for i, v, p in rows.all()]


async def mark_notified(db: AsyncSession, item_ids: Sequence[UUID], now: datetime) -> None:
    if item_ids:
        await db.execute(
            update(WishlistItem).where(WishlistItem.id.in_(list(item_ids))).values(notified_at=now)
        )


async def delete_for_customer(db: AsyncSession, customer_id: UUID) -> None:
    from sqlalchemy import delete as sa_delete

    await db.execute(sa_delete(WishlistItem).where(WishlistItem.customer_id == customer_id))
