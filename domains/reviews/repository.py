"""Review SQL. Customer-facing reads are scoped to the owner; the public read can only ever return
approved rows; every counter change goes through `bump_rating`."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import and_, case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog.models import Product, ProductImage, Variant
from domains.orders.models import Order, OrderItem, OrderStatus
from domains.reviews.models import (
    Review,
    ReviewEvent,
    ReviewRequest,
    ReviewSource,
    ReviewStatus,
)

NOT_REVIEWABLE = (OrderStatus.CANCELLED, OrderStatus.REFUNDED)


# -- counters ---------------------------------------------------------------------------------


def _star_column(star: int):
    if not isinstance(star, int) or not 1 <= star <= 5:
        raise ValueError(f"not a star rating: {star!r}")
    return getattr(Product, f"rating_{star}_count")


async def bump_rating(db: AsyncSession, product_id: UUID, star: int, delta: int) -> None:
    """Add `delta` to one star's counter in a single statement, so concurrent moderators cannot
    lose each other's change. The only writer of these columns besides the reconcile sweep."""
    column = _star_column(star)
    await db.execute(
        update(Product).where(Product.id == product_id).values({column: column + delta})
    )


async def approved_tally(db: AsyncSession) -> dict[UUID, dict[int, int]]:
    """Approved reviews per product per star, straight from the reviews: the truth the counters
    are checked against."""
    rows = await db.execute(
        select(Review.product_id, Review.rating, func.count())
        .where(Review.status == ReviewStatus.APPROVED)
        .group_by(Review.product_id, Review.rating)
    )
    out: dict[UUID, dict[int, int]] = {}
    for product_id, rating, count in rows.all():
        out.setdefault(product_id, {})[int(rating)] = int(count)
    return out


async def product_counters(db: AsyncSession) -> dict[UUID, dict[int, int]]:
    rows = await db.execute(
        select(
            Product.id,
            Product.rating_1_count,
            Product.rating_2_count,
            Product.rating_3_count,
            Product.rating_4_count,
            Product.rating_5_count,
        )
    )
    return {row[0]: {star: row[star] for star in range(1, 6)} for row in rows.all()}


async def set_counters(db: AsyncSession, product_id: UUID, counts: dict[int, int]) -> None:
    await db.execute(
        update(Product)
        .where(Product.id == product_id)
        .values(**{f"rating_{star}_count": counts.get(star, 0) for star in range(1, 6)})
    )


async def breakdown(db: AsyncSession, product_id: UUID) -> tuple[float | None, int, dict[str, int]]:
    """(average, count, per-star counts) read fresh from the product row."""
    row = (
        await db.execute(
            select(
                Product.rating_avg,
                Product.rating_count,
                Product.rating_1_count,
                Product.rating_2_count,
                Product.rating_3_count,
                Product.rating_4_count,
                Product.rating_5_count,
            ).where(Product.id == product_id)
        )
    ).one()
    return (
        None if row[0] is None else float(row[0]),
        int(row[1]),
        {str(star): int(row[1 + star]) for star in range(1, 6)},
    )


# -- requests ---------------------------------------------------------------------------------


async def requests_for_order(db: AsyncSession, order_id: UUID) -> list[ReviewRequest]:
    return list(
        (await db.execute(select(ReviewRequest).where(ReviewRequest.order_id == order_id)))
        .scalars()
        .all()
    )


async def request_item_ids(db: AsyncSession, order_id: UUID) -> set[UUID]:
    return set(
        (
            await db.execute(
                select(ReviewRequest.order_item_id).where(ReviewRequest.order_id == order_id)
            )
        ).scalars()
    )


async def order_products(db: AsyncSession, order_id: UUID) -> list[tuple[OrderItem, UUID]]:
    """(order item, product) for every line that still points at a variant."""
    rows = await db.execute(
        select(OrderItem, Variant.product_id)
        .join(Variant, Variant.id == OrderItem.variant_id)
        .where(OrderItem.order_id == order_id)
        .order_by(OrderItem.created_at, OrderItem.id)
    )
    return [(item, product_id) for item, product_id in rows.all()]


async def requests_for_customer_product(
    db: AsyncSession, customer_id: UUID, product_id: UUID
) -> list[tuple[ReviewRequest, Order]]:
    rows = await db.execute(
        select(ReviewRequest, Order)
        .join(Order, Order.id == ReviewRequest.order_id)
        .where(ReviewRequest.customer_id == customer_id, ReviewRequest.product_id == product_id)
    )
    return [(r, o) for r, o in rows.all()]


async def open_requests_page(
    db: AsyncSession, customer_id: UUID, now: datetime, limit: int, offset: int
) -> tuple[list[tuple[ReviewRequest, Order, Product]], int]:
    """Requests whose window is open, on orders that stand, for products not yet reviewed. One per
    product in each order, and the total counts the same."""
    reviewed = (
        select(Review.id)
        .where(Review.customer_id == customer_id, Review.product_id == ReviewRequest.product_id)
        .exists()
    )
    where = and_(
        ReviewRequest.customer_id == customer_id,
        ReviewRequest.expires_at > now,
        Order.status.not_in(NOT_REVIEWABLE),
        ~reviewed,
    )
    # A request belongs to an order item, so two sizes of one product are two requests. The contract
    # lists products, and a review covers the product, so keep one per product in each order: the
    # one that closes last, as `eligibility` also prefers.
    ranked = (
        select(
            ReviewRequest.id.label("id"),
            func.row_number()
            .over(
                partition_by=(ReviewRequest.order_id, ReviewRequest.product_id),
                order_by=(ReviewRequest.expires_at.desc(), ReviewRequest.id.desc()),
            )
            .label("n"),
        )
        .join(Order, Order.id == ReviewRequest.order_id)
        .where(where)
        .subquery()
    )
    kept = select(ranked.c.id).where(ranked.c.n == 1)
    base = (
        select(ReviewRequest, Order, Product)
        .join(Order, Order.id == ReviewRequest.order_id)
        .join(Product, Product.id == ReviewRequest.product_id)
        .where(ReviewRequest.id.in_(kept))
    )
    total = (await db.execute(select(func.count()).select_from(kept.subquery()))).scalar_one()
    rows = await db.execute(
        base.order_by(ReviewRequest.expires_at, ReviewRequest.id).limit(limit).offset(offset)
    )
    return [(r, o, p) for r, o, p in rows.all()], total


async def first_images(db: AsyncSession, product_ids: Sequence[UUID]) -> dict[UUID, ProductImage]:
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
    out: dict[UUID, ProductImage] = {}
    for image in rows:
        out.setdefault(image.product_id, image)
    return out


# -- reviews ----------------------------------------------------------------------------------


async def get_by_customer_product(
    db: AsyncSession, customer_id: UUID, product_id: UUID
) -> Review | None:
    return (
        await db.execute(
            select(Review).where(Review.customer_id == customer_id, Review.product_id == product_id)
        )
    ).scalar_one_or_none()


async def get_for_customer(
    db: AsyncSession, customer_id: UUID, review_id: UUID, *, for_update: bool = False
) -> Review | None:
    query = select(Review).where(Review.id == review_id, Review.customer_id == customer_id)
    if for_update:
        query = query.with_for_update()
    return (await db.execute(query)).scalar_one_or_none()


async def get(db: AsyncSession, review_id: UUID, *, for_update: bool = False) -> Review | None:
    query = select(Review).where(Review.id == review_id)
    if for_update:
        # populate_existing: the row may already be in the session from an earlier read; the lock
        # is only worth anything if what we then decide on is what is in the database now.
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(query)).scalar_one_or_none()


async def add_event(
    db: AsyncSession,
    review_id: UUID,
    kind: str,
    actor: str,
    *,
    from_status: str | None = None,
    to_status: str | None = None,
    note: str | None = None,
) -> None:
    db.add(
        ReviewEvent(
            review_id=review_id,
            kind=kind,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            note=note,
        )
    )
    await db.flush()


async def events_for(db: AsyncSession, review_id: UUID) -> list[ReviewEvent]:
    return list(
        (
            await db.execute(
                select(ReviewEvent)
                .where(ReviewEvent.review_id == review_id)
                .order_by(ReviewEvent.created_at, ReviewEvent.id)
            )
        )
        .scalars()
        .all()
    )


async def list_mine(
    db: AsyncSession, customer_id: UUID, limit: int, offset: int
) -> tuple[list[tuple[Review, Product]], int]:
    total = (
        await db.execute(
            select(func.count()).select_from(Review).where(Review.customer_id == customer_id)
        )
    ).scalar_one()
    rows = await db.execute(
        select(Review, Product)
        .join(Product, Product.id == Review.product_id)
        .where(Review.customer_id == customer_id)
        .order_by(Review.submitted_at.desc(), Review.id)
        .limit(limit)
        .offset(offset)
    )
    return [(r, p) for r, p in rows.all()], total


_PUBLIC_ORDER = {
    "newest": lambda: [Review.submitted_at.desc(), Review.id],
    "highest": lambda: [Review.rating.desc(), Review.submitted_at.desc(), Review.id],
    "lowest": lambda: [Review.rating.asc(), Review.submitted_at.desc(), Review.id],
}


async def list_public(
    db: AsyncSession, product_id: UUID, sort: str, limit: int, offset: int
) -> tuple[list[Review], int]:
    """Approved reviews of one product. The status filter lives here, not in the callers, so no
    route can forget it."""
    where = and_(Review.product_id == product_id, Review.status == ReviewStatus.APPROVED)
    total = (await db.execute(select(func.count()).select_from(Review).where(where))).scalar_one()
    rows = await db.execute(
        select(Review).where(where).order_by(*_PUBLIC_ORDER[sort]()).limit(limit).offset(offset)
    )
    return list(rows.scalars().all()), total


async def admin_page(
    db: AsyncSession,
    *,
    status: ReviewStatus | None,
    flagged: bool | None,
    product_id: UUID | None,
    source: ReviewSource | None,
    bulk_checkout: bool | None,
    since: datetime | None,
    until: datetime | None,
    limit: int,
    offset: int,
) -> tuple[list[tuple[Review, Product, str]], int]:
    where = []
    if status is not None:
        where.append(Review.status == status)
    if flagged is not None:
        length = (
            func.jsonb_array_length(Review.flag_reasons)
            if db.get_bind().dialect.name == "postgresql"
            else func.json_array_length(Review.flag_reasons)
        )
        where.append(length > 0 if flagged else length == 0)
    if product_id is not None:
        where.append(Review.product_id == product_id)
    if source is not None:
        where.append(Review.source == source)
    if bulk_checkout is not None:
        where.append(Review.bulk_checkout.is_(bulk_checkout))
    if since is not None:
        where.append(Review.submitted_at >= since)
    if until is not None:
        where.append(Review.submitted_at < until)
    total = (await db.execute(select(func.count()).select_from(Review).where(*where))).scalar_one()
    rows = await db.execute(
        select(Review, Product, Order.order_number)
        .join(Product, Product.id == Review.product_id)
        .join(Order, Order.id == Review.order_id)
        .where(*where)
        # What needs a person first: pending reviews, oldest waiting at the top.
        .order_by(
            case((Review.status == ReviewStatus.PENDING, 0), else_=1),
            Review.submitted_at,
            Review.id,
        )
        .limit(limit)
        .offset(offset)
    )
    return [(r, p, n) for r, p, n in rows.all()], total


async def admin_row(db: AsyncSession, review_id: UUID) -> tuple[Review, Product, str] | None:
    row = (
        await db.execute(
            select(Review, Product, Order.order_number)
            .join(Product, Product.id == Review.product_id)
            .join(Order, Order.id == Review.order_id)
            .where(Review.id == review_id)
        )
    ).first()
    return None if row is None else (row[0], row[1], row[2])


async def anonymise_for_customer(
    db: AsyncSession, customer_id: UUID, name: str, now: datetime
) -> None:
    """Account deletion: the words stay, the author does not. Status and counters are untouched."""
    await db.execute(
        update(Review)
        .where(Review.customer_id == customer_id)
        .values(author_name=name, anonymized_at=now)
    )


async def delete_requests_for_customer(db: AsyncSession, customer_id: UUID) -> None:
    await db.execute(sa.delete(ReviewRequest).where(ReviewRequest.customer_id == customer_id))


async def for_customer_export(db: AsyncSession, customer_id: UUID) -> list[tuple[Review, Product]]:
    rows = await db.execute(
        select(Review, Product)
        .join(Product, Product.id == Review.product_id)
        .where(Review.customer_id == customer_id)
        .order_by(Review.submitted_at, Review.id)
    )
    return [(r, p) for r, p in rows.all()]
