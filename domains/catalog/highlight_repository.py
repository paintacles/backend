"""Store highlight persistence. Flushes only: the caller owns the transaction."""

from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog.models import Product, StoreHighlight


async def lock_list(db: AsyncSession) -> None:
    """Serialize whole-list replacements (Postgres; one process at a time elsewhere)."""
    if db.get_bind().dialect.name == "postgresql":
        await db.execute(sa.text(f"SELECT pg_advisory_xact_lock({LOCK_KEY})"))


LOCK_KEY = 727002


async def list_all(db: AsyncSession) -> list[StoreHighlight]:
    rows = await db.execute(select(StoreHighlight).order_by(StoreHighlight.position))
    return list(rows.scalars())


async def products_for_share(db: AsyncSession, ids: list[UUID]) -> dict[UUID, Product]:
    """The named products, each row-locked FOR SHARE in id order. A concurrent archive holds
    the product row FOR UPDATE, so one of the two waits for the other and then sees its result:
    an archived product can never be added behind an archive's back."""
    if not ids:
        return {}
    rows = await db.execute(
        select(Product)
        .where(Product.id.in_(ids))
        .order_by(Product.id)
        .with_for_update(read=True, of=Product)
        .execution_options(populate_existing=True)
    )
    return {p.id: p for p in rows.scalars()}


async def replace_all(db: AsyncSession, product_ids: list[UUID]) -> None:
    await db.execute(sa.delete(StoreHighlight))
    db.add_all(
        StoreHighlight(position=position, product_id=product_id)
        for position, product_id in enumerate(product_ids)
    )
    await db.flush()


async def position_of(db: AsyncSession, product_id: UUID) -> int | None:
    return await db.scalar(
        select(StoreHighlight.position).where(StoreHighlight.product_id == product_id)
    )


async def remove(db: AsyncSession, product_id: UUID) -> int | None:
    """Take one product off the list, leaving the others where they are; the former position,
    or None when it was not on it. Gaps are fine: only the order matters."""
    position = await position_of(db, product_id)
    if position is None:
        return None
    await db.execute(sa.delete(StoreHighlight).where(StoreHighlight.product_id == product_id))
    await db.flush()
    return position
