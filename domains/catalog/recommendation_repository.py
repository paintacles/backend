"""Recommendation persistence. Reads are small keyed lookups; the writes belong to the refresh
job and the view beacon. Flushes only: the caller owns the transaction."""

from datetime import UTC, date, datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import collection_rules
from domains.catalog.models import Product, ProductStatus, Variant
from domains.catalog.recommendation_models import (
    OverrideAction,
    ProductPair,
    ProductSimilar,
    ProductStats,
    ProductView,
    RecommendationOverride,
    RecommendationState,
)
from domains.catalog.repository import _DETAIL
from domains.orders.models import (
    ORDER_KIND_BULK,
    Cart,
    CartItem,
    Order,
    OrderEvent,
    OrderEventKind,
    OrderItem,
    OrderStatus,
)
from domains.payments.models import Payment, RefundRequest, RefundRequestStatus

# A paid order counts while it is still a sale: not cancelled, not refunded.
COUNTED = (OrderStatus.PAID, OrderStatus.ROUTED, OrderStatus.FULFILLED)
CHUNK = 400


def _dialect(db: AsyncSession) -> str:
    return db.get_bind().dialect.name


def _insert(db: AsyncSession):
    if _dialect(db) == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    return insert


def utc_day(moment: datetime) -> date:
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(UTC).date()


# --- the job's bookmark -----------------------------------------------------------------


async def lock_state(db: AsyncSession) -> RecommendationState | None:
    """The bookmark row, locked, or None when another refresh holds it (that run is doing the
    work; this one should not wait for it or repeat it).

    The row is only inserted when it does not exist yet: an INSERT ... ON CONFLICT would wait
    for a run in progress to commit, which is the waiting this exists to avoid."""

    def locked():
        return (
            select(RecommendationState)
            .where(RecommendationState.id == 1)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )

    row = (await db.execute(locked())).scalar_one_or_none()
    if row is not None:
        return row
    if await db.scalar(select(RecommendationState.id).where(RecommendationState.id == 1)):
        return None  # it exists, so someone else has it locked
    await db.execute(
        _insert(db)(RecommendationState)
        .values(id=1, trending=[], trending_dirty=False)
        .on_conflict_do_nothing()
    )
    return (await db.execute(locked())).scalar_one_or_none()


async def get_state(db: AsyncSession) -> RecommendationState | None:
    return (
        await db.execute(select(RecommendationState).where(RecommendationState.id == 1))
    ).scalar_one_or_none()


# --- counting settled orders ------------------------------------------------------------


async def settled_events(
    db: AsyncSession,
    after: tuple[datetime, UUID] | None,
    before: datetime,
    limit: int,
) -> list[tuple[UUID, datetime, UUID]]:
    """(order_id, paid_at, event_id) of paid orders older than `before` that are still sales,
    oldest first, strictly after the bookmark."""
    query = (
        select(OrderEvent.order_id, OrderEvent.created_at, OrderEvent.id)
        .join(Order, Order.id == OrderEvent.order_id)
        .where(
            OrderEvent.kind == OrderEventKind.PAID,
            OrderEvent.created_at <= before,
            Order.status.in_(COUNTED),
            # A one-off event purchase (an organizer's 100 shirts) says nothing about what
            # shoppers buy together, and its product is deleted after the event.
            Order.kind != ORDER_KIND_BULK,
        )
        .order_by(OrderEvent.created_at, OrderEvent.id)
        .limit(limit)
    )
    if after is not None:
        query = query.where(
            sa.tuple_(OrderEvent.created_at, OrderEvent.id) > sa.tuple_(after[0], after[1])
        )
    return [(o, at, e) for o, at, e in await db.execute(query)]


async def order_products(db: AsyncSession, order_ids: list[UUID]) -> dict[UUID, list[UUID]]:
    """The distinct products in each order, in the order they were added. Lines whose variant
    has since been deleted have no product and are skipped."""
    found: dict[UUID, list[UUID]] = {}
    for start in range(0, len(order_ids), CHUNK):
        rows = await db.execute(
            select(OrderItem.order_id, Variant.product_id)
            .join(Variant, Variant.id == OrderItem.variant_id)
            .where(OrderItem.order_id.in_(order_ids[start : start + CHUNK]))
            .order_by(OrderItem.order_id, OrderItem.created_at, OrderItem.id)
        )
        for order_id, product_id in rows:
            seen = found.setdefault(order_id, [])
            if product_id not in seen:
                seen.append(product_id)
    return found


async def order_units(db: AsyncSession, order_ids: list[UUID]) -> dict[UUID, dict[UUID, int]]:
    """Units of each product in each order. Lines whose variant has been deleted have no
    product and are skipped."""
    found: dict[UUID, dict[UUID, int]] = {}
    for start in range(0, len(order_ids), CHUNK):
        rows = await db.execute(
            select(OrderItem.order_id, Variant.product_id, func.sum(OrderItem.quantity))
            .join(Variant, Variant.id == OrderItem.variant_id)
            .where(OrderItem.order_id.in_(order_ids[start : start + CHUNK]))
            .group_by(OrderItem.order_id, Variant.product_id)
        )
        for order_id, product_id, quantity in rows:
            found.setdefault(order_id, {})[product_id] = int(quantity or 0)
    return found


# --- refunds ------------------------------------------------------------------------------


async def approved_refunds(
    db: AsyncSession, after: tuple[datetime, UUID] | None, limit: int
) -> list[tuple[UUID, datetime, int, str, UUID, int]]:
    """(request_id, decided_at, amount, reason, order_id, order_total) of approved refunds
    strictly after the bookmark, oldest decision first."""
    query = (
        select(
            RefundRequest.id,
            RefundRequest.decided_at,
            RefundRequest.amount_minor,
            RefundRequest.reason,
            Payment.order_id,
            Order.total_minor,
        )
        .join(Payment, Payment.id == RefundRequest.payment_id)
        .join(Order, Order.id == Payment.order_id)
        .where(
            RefundRequest.status == RefundRequestStatus.APPROVED,
            RefundRequest.decided_at.is_not(None),
        )
        .order_by(RefundRequest.decided_at, RefundRequest.id)
        .limit(limit)
    )
    if after is not None:
        query = query.where(
            sa.tuple_(RefundRequest.decided_at, RefundRequest.id) > sa.tuple_(after[0], after[1])
        )
    return [tuple(row) for row in await db.execute(query)]


async def first_paid(db: AsyncSession, order_ids: list[UUID]) -> dict[UUID, tuple[datetime, UUID]]:
    """When each order was first paid, with the event id (the order the count step walks in)."""
    found: dict[UUID, tuple[datetime, UUID]] = {}
    for start in range(0, len(order_ids), CHUNK):
        rows = await db.execute(
            select(OrderEvent.order_id, OrderEvent.created_at, OrderEvent.id).where(
                OrderEvent.kind == OrderEventKind.PAID,
                OrderEvent.order_id.in_(order_ids[start : start + CHUNK]),
            )
        )
        for order_id, at, event_id in rows:
            key = (at, event_id)
            if order_id not in found or key < found[order_id]:
                found[order_id] = key
    return found


async def held_back_ids(db: AsyncSession, ids: list[UUID]) -> set[UUID]:
    """Of these products, the ones whose refund rate keeps them out of recommendations."""
    if not ids:
        return set()
    rows = await db.execute(
        select(ProductStats.product_id).where(
            ProductStats.product_id.in_(ids), ProductStats.held_back.is_(True)
        )
    )
    return set(rows.scalars())


async def refund_rows(db: AsyncSession) -> list[ProductStats]:
    """Every stats row that has sales or refunds or is held back: what the daily sweep
    re-judges. Rows with none of those cannot matter."""
    rows = await db.execute(
        select(ProductStats).where(
            sa.or_(ProductStats.units_w > 0, ProductStats.refund_w > 0, ProductStats.held_back)
        )
    )
    return list(rows.scalars())


async def load_stats(db: AsyncSession, product_ids: set[UUID]) -> dict[UUID, ProductStats]:
    found: dict[UUID, ProductStats] = {}
    ids = list(product_ids)
    for start in range(0, len(ids), CHUNK):
        rows = await db.execute(
            select(ProductStats).where(ProductStats.product_id.in_(ids[start : start + CHUNK]))
        )
        found.update({row.product_id: row for row in rows.scalars()})
    return found


async def load_pairs(
    db: AsyncSession, keys: set[tuple[UUID, UUID]]
) -> dict[tuple[UUID, UUID], ProductPair]:
    found: dict[tuple[UUID, UUID], ProductPair] = {}
    wanted = list(keys)
    for start in range(0, len(wanted), CHUNK):
        rows = await db.execute(
            select(ProductPair).where(
                sa.tuple_(ProductPair.product_a, ProductPair.product_b).in_(
                    wanted[start : start + CHUNK]
                )
            )
        )
        found.update({(row.product_a, row.product_b): row for row in rows.scalars()})
    return found


async def take_views(db: AsyncSession) -> list[tuple[date, UUID, int]]:
    """Remove and return every pending view count in one statement, so a view recorded while
    this runs is either in the result or left for the next run, never lost."""
    rows = await db.execute(
        sa.delete(ProductView).returning(ProductView.day, ProductView.product_id, ProductView.views)
    )
    return [(day, product_id, views) for day, product_id, views in rows]


async def record_view(db: AsyncSession, product_id: UUID, amount: int) -> None:
    """Add to today's count for a live product; nothing for any other product."""
    today = datetime.now(UTC).date()
    statement = (
        _insert(db)(ProductView)
        .from_select(
            ["day", "product_id", "views"],
            select(sa.literal(today), Product.id, sa.literal(amount)).where(
                Product.id == product_id, Product.status == ProductStatus.ACTIVE
            ),
        )
        .on_conflict_do_update(
            index_elements=[ProductView.day, ProductView.product_id],
            set_={"views": ProductView.views + amount},
        )
    )
    await db.execute(statement)


async def trending_candidates(db: AsyncSession, since: date) -> list[ProductStats]:
    """Stats of live products touched recently enough to still count."""
    rows = await db.execute(
        select(ProductStats)
        .join(Product, Product.id == ProductStats.product_id)
        .where(ProductStats.as_of >= since, Product.status == ProductStatus.ACTIVE)
    )
    return list(rows.scalars())


async def prune(db: AsyncSession, before: date) -> dict[str, int]:
    pairs = await db.execute(sa.delete(ProductPair).where(ProductPair.as_of < before))
    stats = await db.execute(sa.delete(ProductStats).where(ProductStats.as_of < before))
    return {"pairs": pairs.rowcount or 0, "stats": stats.rowcount or 0}


# --- similar products (PostgreSQL: it reads the search index) ---------------------------


async def stale_similar(db: AsyncSession, refresh_before: datetime, limit: int) -> list[UUID]:
    """Live products with no list yet, then those whose title or tags changed since theirs was
    made, then the longest unrefreshed (so every list is rechecked about weekly, spread out)."""
    rows = await db.execute(
        sa.text(
            """
            SELECT p.id FROM products p
            LEFT JOIN product_similar s ON s.product_id = p.id
            WHERE p.status = 'ACTIVE' AND (
                s.product_id IS NULL
                OR s.content_hash <> md5(p.search_text)
                OR s.computed_at < :refresh_before
            )
            ORDER BY (s.product_id IS NULL) DESC,
                     (s.content_hash IS DISTINCT FROM md5(p.search_text)) DESC,
                     s.computed_at NULLS FIRST, p.id
            LIMIT :limit
            """
        ),
        {"refresh_before": refresh_before, "limit": limit},
    )
    return [row[0] for row in rows]


async def document_frequencies(db: AsyncSession) -> tuple[dict[str, int], int]:
    """How many live products contain each word of the search index, and how many there are."""
    rows = await db.execute(
        sa.text(
            "SELECT word, ndoc FROM ts_stat("
            "'SELECT search_vector FROM products WHERE status = ''ACTIVE''')"
        )
    )
    total = await db.scalar(
        select(func.count()).select_from(Product).where(Product.status == ProductStatus.ACTIVE)
    )
    return {word: ndoc for word, ndoc in rows}, total or 0


async def product_terms(
    db: AsyncSession, product_id: UUID
) -> tuple[str | None, list[tuple[str, list]]]:
    """(content hash, [(word, weights)]) for a product's title and tag words."""
    digest = await db.scalar(
        sa.text("SELECT md5(search_text) FROM products WHERE id = :id"), {"id": product_id}
    )
    rows = await db.execute(
        sa.text(
            "SELECT u.lexeme, u.weights FROM products p, unnest(p.search_vector) AS u "
            "WHERE p.id = :id"
        ),
        {"id": product_id},
    )
    return digest, [(lexeme, weights) for lexeme, weights in rows]


async def most_like(
    db: AsyncSession, product_id: UUID, tsquery: str, limit: int
) -> list[tuple[UUID, float]]:
    rows = await db.execute(
        sa.text(
            """
            SELECT p.id, ts_rank_cd('{0.1,0.2,0.5,1.0}'::float4[], p.search_vector, q.query, 32)
            FROM products p, (SELECT to_tsquery('simple', :tsquery) AS query) q
            WHERE p.status = 'ACTIVE' AND p.id <> :id AND p.search_vector @@ q.query
            ORDER BY 2 DESC, p.id
            LIMIT :limit
            """
        ),
        {"id": product_id, "tsquery": tsquery, "limit": limit},
    )
    return [(row[0], float(row[1])) for row in rows]


async def save_similar(
    db: AsyncSession,
    product_id: UUID,
    content_hash: str,
    computed_at: datetime,
    related: list[list],
) -> None:
    statement = _insert(db)(ProductSimilar).values(
        product_id=product_id,
        content_hash=content_hash,
        computed_at=computed_at,
        related=related,
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[ProductSimilar.product_id],
            set_={
                "content_hash": content_hash,
                "computed_at": computed_at,
                "related": related,
            },
        )
    )


async def merge_into_similar(
    db: AsyncSession, neighbours: dict[UUID, float], product_id: UUID, size: int
) -> int:
    """Offer `product_id` to the lists of its neighbours, at the score it earned there.

    When a product is new or changed, the products most like it are exactly the ones whose
    lists should now include it, so it is pushed to them at once instead of waiting for each
    to be recomputed. Only the list changes: the neighbour's content hash and computed_at are
    left alone, so its own recheck schedule is untouched. Returns how many lists changed."""
    if not neighbours:
        return 0
    rows = await db.execute(
        select(ProductSimilar).where(ProductSimilar.product_id.in_(list(neighbours)))
    )
    changed = 0
    for row in rows.scalars():
        score = neighbours[row.product_id]
        kept = [e for e in (row.related or []) if e[0] != str(product_id)]
        merged = sorted([*kept, [str(product_id), round(score, 4)]], key=lambda e: (-e[1], e[0]))
        merged = merged[:size]
        if merged != (row.related or []):
            row.related = merged
            changed += 1
    await db.flush()
    return changed


# --- reads ------------------------------------------------------------------------------


async def product_status(db: AsyncSession, product_id: UUID) -> ProductStatus | None:
    """Just the status: a recommendation read does not need the whole product."""
    return await db.scalar(select(Product.status).where(Product.id == product_id))


async def pairs_for(db: AsyncSession, seeds: list[UUID], limit: int) -> list[ProductPair]:
    """The strongest pairs that involve any seed, by stored weight (an approximation of the
    faded ranking that is good enough to choose what to look at)."""
    rows = await db.execute(
        select(ProductPair)
        .where(sa.or_(ProductPair.product_a.in_(seeds), ProductPair.product_b.in_(seeds)))
        .order_by(ProductPair.weight.desc())
        .limit(limit)
    )
    return list(rows.scalars())


async def stats_for(db: AsyncSession, product_ids: set[UUID]) -> dict[UUID, ProductStats]:
    return await load_stats(db, product_ids)


async def similar_for(db: AsyncSession, seeds: list[UUID]) -> dict[UUID, list]:
    rows = await db.execute(select(ProductSimilar).where(ProductSimilar.product_id.in_(seeds)))
    return {row.product_id: row.related for row in rows.scalars()}


async def overrides_for(db: AsyncSession, product_id: UUID) -> list[RecommendationOverride]:
    rows = await db.execute(
        select(RecommendationOverride)
        .where(RecommendationOverride.product_id == product_id)
        .order_by(RecommendationOverride.position, RecommendationOverride.id)
    )
    return list(rows.scalars())


async def live_ids(db: AsyncSession, ids: list[UUID]) -> set[UUID]:
    """Of these products, the ones a shopper can buy right now. Asked at read time, so a
    product that sells out or is withdrawn disappears at once, however old the list is."""
    if not ids:
        return set()
    rows = await db.execute(
        select(Product.id).where(
            Product.id.in_(ids),
            Product.status == ProductStatus.ACTIVE,
            collection_rules.has_sellable_variant(),
        )
    )
    return set(rows.scalars())


async def newest_live(db: AsyncSession, exclude: set[UUID], limit: int) -> list[UUID]:
    """The newest buyable products, never one held back for its refund rate (a new product
    has no sales, so this only matters for an old one that was recently re-listed)."""
    query = (
        select(Product.id)
        .where(
            Product.status == ProductStatus.ACTIVE,
            collection_rules.has_sellable_variant(),
            ~sa.exists().where(
                ProductStats.product_id == Product.id, ProductStats.held_back.is_(True)
            ),
        )
        .order_by(Product.created_at.desc(), Product.id.desc())
        .limit(limit)
    )
    if exclude:
        query = query.where(Product.id.not_in(exclude))
    return list((await db.execute(query)).scalars())


async def load_products(db: AsyncSession, ids: list[UUID]) -> list[Product]:
    """The products with their variants and images, in the order given."""
    if not ids:
        return []
    rows = await db.execute(select(Product).options(*_DETAIL).where(Product.id.in_(ids)))
    by_id = {p.id: p for p in rows.scalars()}
    return [by_id[i] for i in ids if i in by_id]


async def customer_products(db: AsyncSession, customer_id: UUID, limit: int) -> list[UUID]:
    """Products the customer has bought, most recent first."""
    last = func.max(Order.created_at)
    rows = await db.execute(
        select(Variant.product_id)
        .join(OrderItem, OrderItem.variant_id == Variant.id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.customer_id == customer_id, Order.status.in_(COUNTED))
        .group_by(Variant.product_id)
        .order_by(last.desc(), Variant.product_id)
        .limit(limit)
    )
    return list(rows.scalars())


async def active_cart_products(db: AsyncSession, customer_id: UUID) -> list[UUID]:
    from domains.orders.models import CartStatus

    rows = await db.execute(
        select(Variant.product_id)
        .join(CartItem, CartItem.variant_id == Variant.id)
        .join(Cart, Cart.id == CartItem.cart_id)
        .where(Cart.customer_id == customer_id, Cart.status == CartStatus.ACTIVE)
        .order_by(CartItem.created_at, CartItem.id)
    )
    seen: list[UUID] = []
    for product_id in rows.scalars():
        if product_id not in seen:
            seen.append(product_id)
    return seen


# --- overrides (admin) ------------------------------------------------------------------


async def get_override(
    db: AsyncSession, product_id: UUID, related_id: UUID
) -> RecommendationOverride | None:
    return (
        await db.execute(
            select(RecommendationOverride).where(
                RecommendationOverride.product_id == product_id,
                RecommendationOverride.related_id == related_id,
            )
        )
    ).scalar_one_or_none()


async def next_pin_position(db: AsyncSession, product_id: UUID) -> int:
    last = await db.scalar(
        select(func.max(RecommendationOverride.position)).where(
            RecommendationOverride.product_id == product_id,
            RecommendationOverride.action == OverrideAction.PIN,
        )
    )
    return 0 if last is None else last + 1


async def lock_product(db: AsyncSession, product_id: UUID) -> bool:
    """Take the product's row lock, so pins added and reordered at the same moment are applied
    one after the other. False when there is no such product."""
    found = await db.scalar(select(Product.id).where(Product.id == product_id).with_for_update())
    return found is not None


async def pins(db: AsyncSession, product_id: UUID) -> list[RecommendationOverride]:
    rows = await db.execute(
        select(RecommendationOverride)
        .where(
            RecommendationOverride.product_id == product_id,
            RecommendationOverride.action == OverrideAction.PIN,
        )
        .order_by(RecommendationOverride.position, RecommendationOverride.id)
    )
    return list(rows.scalars())


async def list_overrides(
    db: AsyncSession, product_id: UUID, limit: int, offset: int
) -> tuple[list[tuple[RecommendationOverride, str, str]], int]:
    base = select(RecommendationOverride).where(RecommendationOverride.product_id == product_id)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = await db.execute(
        select(RecommendationOverride, Product.slug, Product.title)
        .join(Product, Product.id == RecommendationOverride.related_id)
        .where(RecommendationOverride.product_id == product_id)
        .order_by(RecommendationOverride.action, RecommendationOverride.position, Product.title)
        .limit(limit)
        .offset(offset)
    )
    return [(o, slug, title) for o, slug, title in rows], total


# --- refresh scopes (admin) -------------------------------------------------------------


def live_in(scope: ColumnElement[bool] | None):
    clause = [Product.status == ProductStatus.ACTIVE]
    if scope is not None:
        clause.append(scope)
    return clause


async def count_in_scope(db: AsyncSession, scope: ColumnElement[bool] | None) -> int:
    query = select(func.count()).select_from(Product).where(*live_in(scope))
    return await db.scalar(query) or 0


async def ids_in_scope(
    db: AsyncSession, scope: ColumnElement[bool] | None, limit: int
) -> list[UUID]:
    query = select(Product.id).where(*live_in(scope)).order_by(Product.id).limit(limit)
    return list((await db.execute(query)).scalars())


async def mark_similar_stale(
    db: AsyncSession, scope: ColumnElement[bool] | None, stale_at: datetime
) -> None:
    """Put the scope's lists at the front of the refresh queue. Products with no list yet are
    already first, so only existing lists need marking."""
    await db.execute(
        sa.update(ProductSimilar)
        .where(ProductSimilar.product_id.in_(select(Product.id).where(*live_in(scope))))
        .values(computed_at=stale_at)
    )


# --- status (admin) ---------------------------------------------------------------------


async def status_counts(db: AsyncSession) -> dict:
    live = select(func.count()).select_from(Product).where(Product.status == ProductStatus.ACTIVE)
    with_similar = (
        select(func.count())
        .select_from(ProductSimilar)
        .join(Product, Product.id == ProductSimilar.product_id)
        .where(Product.status == ProductStatus.ACTIVE)
    )
    return {
        "live_products": await db.scalar(live) or 0,
        "live_products_with_similar": await db.scalar(with_similar) or 0,
        "oldest_similar": await db.scalar(select(func.min(ProductSimilar.computed_at))),
        "products_with_sales_or_views": await db.scalar(
            select(func.count()).select_from(ProductStats)
        )
        or 0,
        "pairs": await db.scalar(select(func.count()).select_from(ProductPair)) or 0,
        "held_back_products": await db.scalar(
            select(func.count()).select_from(ProductStats).where(ProductStats.held_back.is_(True))
        )
        or 0,
    }


async def quality_rows(db: AsyncSession) -> list[tuple[ProductStats, str, str, str, str]]:
    """Every product with refunds (or held back) with what the admin list shows of it:
    (stats, title, slug, uid, status)."""
    rows = await db.execute(
        select(ProductStats, Product.title, Product.slug, Product.uid, Product.status)
        .join(Product, Product.id == ProductStats.product_id)
        .where(sa.or_(ProductStats.refund_w > 0, ProductStats.held_back.is_(True)))
    )
    return [(s, t, slug, uid, st.value) for s, t, slug, uid, st in rows]


async def product_refunds(
    db: AsyncSession, product_id: UUID, since: datetime, limit: int
) -> list[tuple[str, float, dict[UUID | None, tuple[str, int]]]]:
    """Approved refunds since `since` on orders that contain this product, newest first:
    (reason, share of the order refunded, {variant_id: (title, quantity)}) for its lines."""
    lines = (
        select(OrderItem.order_id)
        .join(Variant, Variant.id == OrderItem.variant_id)
        .where(Variant.product_id == product_id)
    )
    refunds = await db.execute(
        select(
            RefundRequest.reason,
            RefundRequest.amount_minor,
            Order.total_minor,
            Order.id,
        )
        .join(Payment, Payment.id == RefundRequest.payment_id)
        .join(Order, Order.id == Payment.order_id)
        .where(
            RefundRequest.status == RefundRequestStatus.APPROVED,
            RefundRequest.decided_at >= since,
            Order.id.in_(lines),
        )
        .order_by(RefundRequest.decided_at.desc(), RefundRequest.id)
        .limit(limit)
    )
    found = refunds.all()
    order_ids = list({row[3] for row in found})
    per_order: dict[UUID, dict[UUID | None, tuple[str, int]]] = {}
    for start in range(0, len(order_ids), CHUNK):
        rows = await db.execute(
            select(OrderItem.order_id, OrderItem.variant_id, OrderItem.title, OrderItem.quantity)
            .join(Variant, Variant.id == OrderItem.variant_id)
            .where(
                Variant.product_id == product_id,
                OrderItem.order_id.in_(order_ids[start : start + CHUNK]),
            )
        )
        for order_id, variant_id, title, quantity in rows:
            title_so_far, qty = per_order.setdefault(order_id, {}).get(variant_id, (title, 0))
            per_order[order_id][variant_id] = (title_so_far, qty + quantity)
    return [
        (reason, min(1.0, amount / total) if total > 0 else 0.0, per_order.get(order_id, {}))
        for reason, amount, total, order_id in found
    ]


async def variant_sales(
    db: AsyncSession, product_id: UUID, since: datetime
) -> dict[UUID, tuple[str, int]]:
    """Units sold per variant of this product since `since`, on orders that were paid (and
    may have been refunded since): the denominator beside a variant's refunds."""
    paid = select(OrderEvent.order_id).where(
        OrderEvent.kind == OrderEventKind.PAID, OrderEvent.created_at >= since
    )
    rows = await db.execute(
        select(Variant.id, Variant.title, func.sum(OrderItem.quantity))
        .join(OrderItem, OrderItem.variant_id == Variant.id)
        .where(Variant.product_id == product_id, OrderItem.order_id.in_(paid))
        .group_by(Variant.id, Variant.title)
    )
    return {vid: (title, int(total or 0)) for vid, title, total in rows}


async def backlog(db: AsyncSession, state: RecommendationState | None, before: datetime) -> int:
    """Settled paid orders not yet counted (capped, it is a gauge)."""
    after = None
    if state is not None and state.cursor_at is not None and state.cursor_id is not None:
        after = (state.cursor_at, state.cursor_id)
    return len(await settled_events(db, after, before, 1000))
