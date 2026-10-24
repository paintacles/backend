"""Product search persistence: ranked pages, facets, suggestions, and the anonymous term counts.

Every function reads (or, for the term counts, upserts) and flushes; the service owns the
transaction. Queries are built in search_query; filters reuse the smart-collection rule
compiler, so "tag = summer" means the same thing in a search filter and in a collection.
"""

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import review_filter_min_count
from domains.catalog import collection_rules, search_query, search_synonyms
from domains.catalog.models import (
    Category,
    CollectionMember,
    Product,
    ProductStatus,
    SearchTerm,
    Variant,
)
from domains.catalog.repository import _DETAIL
from domains.catalog.schemas import CollectionRule
from shared.handles import make_handle

SORTS = ("relevance", "newest", "price_asc", "price_desc", "rating")
_TAG_STRIP = " \t\r\n"
FACET_TAGS = 20
FACET_OPTION_VALUES = 12
SUGGEST_MIN_SEARCHES = 5


class InvalidFilterError(ValueError):
    """The filters do not form a valid rule (e.g. a blank tag, too many conditions)."""


@dataclass(frozen=True)
class SearchFilters:
    tags: tuple[str, ...] = ()
    options: tuple[tuple[str, str], ...] = ()
    min_price: int | None = None  # USD minor units, the lowest buyable variant's price
    max_price: int | None = None
    on_sale: bool | None = None
    available: bool | None = None
    status: ProductStatus | None = None
    # At least this average, counting only products with enough approved reviews for the average
    # to mean something (REVIEW_FILTER_MIN_COUNT): a lone five-star review does not qualify.
    min_rating: float | None = None
    category_id: uuid.UUID | None = None  # one category (resolved from a `type` handle)
    # Any of these families (OR among them): "red or navy", which option filters (AND) cannot say.
    colour_families: tuple[str, ...] = ()
    # Limit to one collection: its id (for the collection's own order) and the clause that says
    # who is in it (`catalog.service.membership_clause`, the definition a collection read uses).
    collection_id: uuid.UUID | None = None
    collection_clause: sa.ColumnElement[bool] | None = field(default=None, compare=False)

    def words_only(self) -> SearchFilters:
        """The same visibility (`status`) with every refinement removed: what the words alone
        find. A refinement that empties a search says nothing about whether the words are wanted."""
        return SearchFilters(status=self.status)

    def rule(self) -> CollectionRule | None:
        conditions = [{"field": "tag", "op": "equals", "value": t} for t in self.tags]
        conditions += [
            {"field": "option", "op": "equals", "name": n, "value": v} for n, v in self.options
        ]
        if self.min_price is not None:
            conditions.append({"field": "price_minor", "op": "gte", "value": self.min_price})
        if self.max_price is not None:
            conditions.append({"field": "price_minor", "op": "lte", "value": self.max_price})
        if self.on_sale is not None:
            conditions.append({"field": "on_sale", "op": "is", "value": self.on_sale})
        if self.available is not None:
            conditions.append({"field": "available", "op": "is", "value": self.available})
        if not conditions:
            return None
        try:
            return CollectionRule.model_validate({"match": "all", "conditions": conditions})
        except ValidationError as exc:
            raise InvalidFilterError(exc.errors()[0]["msg"]) from exc


@dataclass
class Hits:
    products: list[Product]
    total: int
    fuzzy: bool


def _dialect(db: AsyncSession) -> str:
    return db.get_bind().dialect.name


def _where(
    dialect: str, query: str, filters: SearchFilters, *, fuzzy: bool
) -> list[sa.ColumnElement[bool]]:
    clauses: list[sa.ColumnElement[bool]] = []
    if filters.status is not None:
        clauses.append(Product.status == filters.status)
    if filters.category_id is not None:
        clauses.append(Product.category_id == filters.category_id)
    if filters.colour_families:
        clauses.append(_has_colour_family(filters.colour_families))
    if filters.collection_clause is not None:
        clauses.append(filters.collection_clause)
    rule = filters.rule()
    if rule is not None:
        clauses.append(collection_rules.sql_clause(rule, dialect))
    if filters.min_rating is not None:
        clauses.append(
            sa.and_(
                Product.rating_count >= review_filter_min_count(),
                Product.rating_avg >= filters.min_rating,
            )
        )
    if query:
        if dialect == "postgresql":
            clauses.append(
                search_query.fuzzy_clause(query) if fuzzy else search_query.strict_clause(query)
            )
        else:
            clauses.append(search_query.like_clause(query))
    return clauses


def _colour_family() -> sa.ColumnElement[str]:
    return Variant.attributes["colour_family"].as_string()


def _has_colour_family(families: tuple[str, ...]) -> sa.ColumnElement[bool]:
    """Some variant that can be bought now comes in one of these families; a sold-out colour
    does not count, the same rule the option filters follow."""
    return sa.exists().where(
        Variant.product_id == Product.id,
        collection_rules.sellable_flags(),
        _colour_family().in_(families),
    )


def _order(
    dialect: str, query: str, sort: str, *, fuzzy: bool, collection_id: uuid.UUID | None = None
) -> list[sa.ColumnElement]:
    newest = [Product.created_at.desc(), Product.id.desc()]
    if collection_id is not None and sort == "relevance" and not query:
        # A collection browsed without words keeps the owner's order: pinned members by
        # position, then what its rule adds, newest first (what the collection read shows).
        pinned_at = (
            select(CollectionMember.position)
            .where(
                CollectionMember.collection_id == collection_id,
                CollectionMember.product_id == Product.id,
            )
            .scalar_subquery()
        )
        return [pinned_at.asc().nulls_last(), *newest]
    if sort == "price_asc":
        return [collection_rules.lowest_sellable_price().asc().nulls_last(), *newest]
    if sort == "price_desc":
        return [collection_rules.lowest_sellable_price().desc().nulls_last(), *newest]
    if sort == "rating":
        # Best rated first, but only products with enough reviews rank by their average; the
        # rest follow, newest first, so a new product is not buried below a lone five-star one.
        ranked = sa.case(
            (Product.rating_count >= review_filter_min_count(), Product.rating_avg), else_=None
        )
        return [ranked.desc().nulls_last(), Product.rating_count.desc(), *newest]
    if sort == "relevance" and query:
        score = (
            search_query.relevance(query, fuzzy=fuzzy)
            if dialect == "postgresql"
            else search_query.like_relevance(query)
        )
        return [score.desc(), *newest]
    return newest


async def _page(
    db: AsyncSession,
    where: list[sa.ColumnElement[bool]],
    order: list[sa.ColumnElement],
    limit: int,
    offset: int,
) -> tuple[list[Product], int]:
    rows = (
        await db.execute(
            select(Product, func.count().over().label("total"))
            .options(*_DETAIL)
            .where(*where)
            .order_by(*order)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    if rows:
        return [row[0] for row in rows], rows[0].total
    if offset == 0:
        return [], 0
    return [], await db.scalar(select(func.count()).select_from(Product).where(*where)) or 0


async def search(
    db: AsyncSession,
    query: str,
    filters: SearchFilters,
    sort: str,
    limit: int,
    offset: int,
) -> Hits:
    """One ranked page. If the strict match finds nothing, retry forgiving typos."""
    dialect = _dialect(db)
    where = _where(dialect, query, filters, fuzzy=False)
    products, total = await _page(
        db,
        where,
        _order(dialect, query, sort, fuzzy=False, collection_id=filters.collection_id),
        limit,
        offset,
    )
    if total or not query or dialect != "postgresql":
        return Hits(products, total, False)
    await db.execute(search_query.set_fuzzy_threshold())
    where = _where(dialect, query, filters, fuzzy=True)
    products, total = await _page(
        db,
        where,
        _order(dialect, query, sort, fuzzy=True, collection_id=filters.collection_id),
        limit,
        offset,
    )
    return Hits(products, total, total > 0)


async def any_buyable(db: AsyncSession, query: str, filters: SearchFilters) -> bool:
    """Does some product the words match (exactly) have a variant that can be bought now?"""
    dialect = _dialect(db)
    where = _where(dialect, query, replace(filters, available=True), fuzzy=False)
    return (await db.scalar(select(Product.id).where(*where).limit(1))) is not None


# --- facets -----------------------------------------------------------------------------


async def facets(db: AsyncSession, query: str, filters: SearchFilters, *, fuzzy: bool) -> dict:
    """Counts over everything the search matches (not just the page): tags, option values,
    the price span of the cheapest buyable variants, and how many are on sale or buyable."""
    dialect = _dialect(db)
    matched = select(Product.id).where(*_where(dialect, query, filters, fuzzy=fuzzy))

    # One pass over the matched products' variants, folded to one row per product, instead of
    # three correlated lookups per product.
    buyable = collection_rules.sellable_flags()
    per_product = (
        select(
            func.min(Variant.price_minor).filter(buyable).label("lowest"),
            func.max(
                sa.case(
                    (sa.and_(buyable, Variant.compare_at_minor > Variant.price_minor), 1), else_=0
                )
            ).label("on_sale"),
            func.max(sa.case((buyable, 1), else_=0)).label("available"),
        )
        .where(Variant.product_id.in_(matched))
        .group_by(Variant.product_id)
        .subquery()
    )
    low, high, on_sale, available = (
        await db.execute(
            select(
                func.min(per_product.c.lowest),
                func.max(per_product.c.lowest),
                func.coalesce(func.sum(per_product.c.on_sale), 0),
                func.coalesce(func.sum(per_product.c.available), 0),
            )
        )
    ).one()
    total = await db.scalar(select(func.count()).select_from(matched.subquery())) or 0

    # Each of these is counted without its own filter, so the shopper sees what choosing another
    # type or adding a colour would give, not only the one already picked.
    any_type = select(Product.id).where(
        *_where(dialect, query, replace(filters, category_id=None), fuzzy=fuzzy)
    )
    any_colour = select(Product.id).where(
        *_where(dialect, query, replace(filters, colour_families=()), fuzzy=fuzzy)
    )
    return {
        "total": total,
        "tags": await _tag_counts(db, dialect, matched),
        "options": await _option_counts(db, dialect, matched),
        "categories": await _category_counts(db, any_type),
        "colour_families": await _colour_family_counts(db, any_colour),
        "price_minor": {"min": low, "max": high},
        "on_sale": int(on_sale),
        "available": int(available),
    }


async def _category_counts(db: AsyncSession, matched) -> list[dict]:
    """How many matches each category holds. Only the categories customers may browse: a hidden
    one, and the fallback, are not offered as a filter."""
    products = func.count(Product.id)
    rows = await db.execute(
        select(
            Category.slug,
            Category.uid,
            Category.name,
            Category.position,
            Category.size_label,
            products,
        )
        .join(Category, Category.id == Product.category_id)
        .where(
            Product.id.in_(matched),
            Category.visible.is_(True),
            Category.is_fallback.is_(False),
        )
        .group_by(
            Category.id,
            Category.slug,
            Category.uid,
            Category.name,
            Category.position,
            Category.size_label,
        )
        .order_by(products.desc(), Category.position)
    )
    return [
        {"handle": make_handle(slug, uid), "name": name, "count": count, "size_label": size_label}
        for slug, uid, name, _position, size_label, count in rows
    ]


async def _colour_family_counts(db: AsyncSession, matched) -> list[dict]:
    family = _colour_family()
    products = func.count(sa.distinct(Variant.product_id))
    rows = await db.execute(
        select(family, products)
        .where(
            Variant.product_id.in_(matched),
            collection_rules.sellable_flags(),
            family.is_not(None),
        )
        .group_by(family)
        .order_by(products.desc(), family)
    )
    return [{"value": value, "count": count} for value, count in rows]


async def _tag_counts(db: AsyncSession, dialect: str, matched) -> list[dict]:
    if dialect == "postgresql":
        tags = Product.metafields["tags"]
        source = sa.case(
            (func.jsonb_typeof(tags) == "array", tags),
            else_=sa.cast(sa.literal("[]"), JSONB),
        )
        items = func.jsonb_array_elements_text(source).table_valued(
            "value", name="tag_item", joins_implicitly=True
        )
        tag = func.lower(func.btrim(items.c.value, _TAG_STRIP))
        stmt = select(tag, func.count(sa.distinct(Product.id))).select_from(Product, items)
    else:
        items = func.json_each(Product.metafields, "$.tags").table_valued(
            "value", name="tag_item", joins_implicitly=True
        )
        tag = func.lower(func.trim(sa.cast(items.c.value, sa.String), _TAG_STRIP))
        stmt = (
            select(tag, func.count(sa.distinct(Product.id)))
            .select_from(Product, items)
            .where(func.json_type(Product.metafields, "$.tags") == "array")
        )
    rows = await db.execute(
        stmt.where(Product.id.in_(matched), tag != "")
        .group_by(tag)
        .order_by(func.count(sa.distinct(Product.id)).desc(), tag)
        .limit(FACET_TAGS)
    )
    return [{"value": value, "count": count} for value, count in rows]


async def _option_counts(db: AsyncSession, dialect: str, matched) -> dict[str, list[dict]]:
    options = Variant.attributes["options"]
    if dialect == "postgresql":
        obj = sa.case(
            (func.jsonb_typeof(options) == "object", options),
            else_=sa.cast(sa.literal("{}"), JSONB),
        )
        each = func.jsonb_each_text(obj).table_valued("key", "value", joins_implicitly=True)
        shape = sa.true()
    else:
        each = func.json_each(Variant.attributes, "$.options").table_valued(
            "key", "value", joins_implicitly=True
        )
        shape = func.json_type(Variant.attributes, "$.options") == "object"
    products = func.count(sa.distinct(Variant.product_id))
    rows = await db.execute(
        select(each.c.key, func.min(each.c.value), products)
        .select_from(Variant, each)
        .where(
            Variant.product_id.in_(matched),
            collection_rules.sellable_flags(),
            shape,
            sa.cast(each.c.value, sa.String) != "",
        )
        .group_by(each.c.key, func.lower(sa.cast(each.c.value, sa.String)))
        .order_by(products.desc(), each.c.key)
        .limit(200)
    )
    grouped: dict[str, list[dict]] = {}
    for name, label, count in rows:
        bucket = grouped.setdefault(name, [])
        if len(bucket) < FACET_OPTION_VALUES:
            bucket.append({"value": label, "count": count})
    return grouped


# --- suggestions ------------------------------------------------------------------------


async def suggest_products(db: AsyncSession, query: str, limit: int) -> list[Product]:
    """Live products whose title or tags contain the text, best first: title starts with it,
    then a word starts with it, then anywhere; shorter titles lead within each. Loaded with
    variants and images, so a suggestion can show its picture and price."""
    needle = search_synonyms.fold(query)
    if len(needle) < 2:
        return []
    escaped = search_query._like_escape(needle)
    if _dialect(db) == "postgresql":
        text = search_query._text()
        clause = search_query.substring_clause(needle)
        tier = sa.case(
            (text.like(f"{escaped}%", escape="\\"), 0),
            (text.like(f"% {escaped}%", escape="\\"), 1),
            else_=2,
        )
    else:
        text = func.lower(Product.title)
        clause = text.like(f"%{escaped}%", escape="\\")
        tier = sa.case((text.like(f"{escaped}%", escape="\\"), 0), else_=2)
    rows = await db.execute(
        select(Product)
        .options(*_DETAIL)
        .where(Product.status == ProductStatus.ACTIVE, clause)
        .order_by(tier, func.length(Product.title), Product.title)
        .limit(limit)
    )
    return list(rows.scalars().unique())


async def popular_terms(db: AsyncSession, prefix: str, since: date, limit: int) -> list[str]:
    """Terms people search for that start with `prefix`, that mostly find something, and that
    enough searches back (so a rare, possibly personal, query is never offered to others).

    An empty prefix gives the most searched terms overall (what a search box shows before the
    shopper types); a single character gives nothing, since almost every term would match."""
    needle = search_synonyms.fold(prefix)
    if len(needle) == 1:
        return []
    searches = func.sum(SearchTerm.searches)
    starts = (
        SearchTerm.term.like(f"{search_query._like_escape(needle)}%", escape="\\")
        if needle
        else sa.true()
    )
    rows = await db.execute(
        select(SearchTerm.term)
        .where(SearchTerm.day >= since, starts)
        .group_by(SearchTerm.term)
        .having(searches >= SUGGEST_MIN_SEARCHES, func.sum(SearchTerm.zero_results) * 2 <= searches)
        .order_by(searches.desc(), SearchTerm.term)
        .limit(limit)
    )
    return list(rows.scalars())


# --- the anonymous term counts ----------------------------------------------------------


def today() -> date:
    return datetime.now(UTC).date()


async def record_term(
    db: AsyncSession,
    term: str,
    *,
    found_nothing: bool,
    near_miss: bool = False,
    unavailable: bool = False,
) -> None:
    """Count one search of `term` today, in the one bucket that says how it went (or none, when
    it found what was asked for). Only the term and the day are stored."""
    if _dialect(db) == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    zero, near, out = int(found_nothing), int(near_miss), int(unavailable)
    statement = insert(SearchTerm).values(
        id=uuid.uuid4(),
        day=today(),
        term=term,
        searches=1,
        zero_results=zero,
        near_misses=near,
        unavailable=out,
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[SearchTerm.day, SearchTerm.term],
            set_={
                "searches": SearchTerm.searches + 1,
                "zero_results": SearchTerm.zero_results + zero,
                "near_misses": SearchTerm.near_misses + near,
                "unavailable": SearchTerm.unavailable + out,
            },
        )
    )


async def insights(db: AsyncSession, days: int, limit: int, min_count: int) -> dict:
    """What shoppers searched for over the last `days`, and what did not give them what they
    asked for. Terms searched fewer than `min_count` times are left out, so one-off (possibly
    personal) queries are never shown to an admin."""
    since = today() - timedelta(days=days - 1)
    searches = func.sum(SearchTerm.searches)
    zero = func.sum(SearchTerm.zero_results)
    near = func.sum(SearchTerm.near_misses)
    out = func.sum(SearchTerm.unavailable)

    async def ranked(measure, floor: int) -> list[dict]:
        rows = await db.execute(
            select(SearchTerm.term, searches, zero, near, out)
            .where(SearchTerm.day >= since)
            .group_by(SearchTerm.term)
            .having(measure >= floor)
            .order_by(measure.desc(), SearchTerm.term)
            .limit(limit)
        )
        return [
            {
                "term": term,
                "searches": int(s),
                "zero_results": int(z),
                "near_misses": int(n),
                "unavailable": int(u),
            }
            for term, s, z, n, u in rows
        ]

    totals = (
        await db.execute(
            select(
                func.coalesce(searches, 0),
                func.coalesce(zero, 0),
                func.coalesce(near, 0),
                func.coalesce(out, 0),
                func.count(sa.distinct(SearchTerm.term)),
            ).where(SearchTerm.day >= since)
        )
    ).one()

    # Whole-day totals over every term (one-offs included, as in the totals above): no term is
    # named, so nothing hidden by `min_count` can be read from them.
    by_day = {
        row[0]: row[1:]
        for row in (
            await db.execute(
                select(SearchTerm.day, searches, zero, near, out)
                .where(SearchTerm.day >= since)
                .group_by(SearchTerm.day)
            )
        ).all()
    }
    daily = []
    for offset in range(days):
        day = since + timedelta(days=offset)
        s, z, n, u = (int(v) for v in by_day.get(day, (0, 0, 0, 0)))
        daily.append(
            {"day": day, "searches": s, "zero_results": z, "near_misses": n, "unavailable": u}
        )

    floor = max(min_count, 1)
    return {
        "days": days,
        "min_count": min_count,
        "searches": int(totals[0]),
        "zero_result_searches": int(totals[1]),
        "near_miss_searches": int(totals[2]),
        "unavailable_searches": int(totals[3]),
        "distinct_terms": int(totals[4]),
        "top": await ranked(searches, min_count),
        "zero_results": await ranked(zero, floor),
        "near_misses": await ranked(near, floor),
        "unavailable": await ranked(out, floor),
        "daily": daily,
    }


async def purge_terms(db: AsyncSession, retention_days: int) -> int:
    cutoff = today() - timedelta(days=retention_days)
    result = await db.execute(sa.delete(SearchTerm).where(SearchTerm.day < cutoff))
    return result.rowcount or 0
