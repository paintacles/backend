"""Product search: one entry point for the route, plus the as-you-type suggestions and the
admin view of what shoppers look for.

The route owns HTTP and visibility (who may see which statuses); this owns the rules:
how a query is cleaned, when a search is counted, and what "did you mean" says.
"""

import difflib
import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import fx_max_age_hours
from domains.catalog import search_query, search_repository, search_synonyms
from domains.catalog.models import Product
from domains.catalog.schemas import INT4_MAX
from domains.catalog.search_repository import SearchFilters
from shared.fx import FxRate, convert_usd_minor
from shared.handles import make_handle

log = logging.getLogger("paintacles.search")

SUGGEST_LIMIT = 8
POPULAR_WINDOW_DAYS = 30


@dataclass
class SearchResult:
    query: str
    products: list[Product]
    total: int
    fuzzy: bool
    suggestion: str | None
    facets: dict | None


def _did_you_mean(query: str, products: list[Product]) -> str | None:
    """Fix the words no product contains using the words the best matches do contain."""
    known: set[str] = set()
    for product in products[:5]:
        tags = (product.metafields or {}).get("tags", [])
        tags = tags if isinstance(tags, list) else []
        known.update(search_synonyms.fold(f"{product.title} {' '.join(map(str, tags))}").split())
    fixed, changed = [], False
    for word in search_query.positive_text(query).split():
        if word in known or len(word) < 3:
            fixed.append(word)
            continue
        close = difflib.get_close_matches(word, known, n=1, cutoff=0.7)
        fixed.append(close[0] if close else word)
        changed = changed or bool(close)
    return " ".join(fixed) if changed else None


async def _outcome(
    db: AsyncSession,
    query: str,
    filters: SearchFilters,
    hits: search_repository.Hits | None,
) -> str:
    """How the words themselves went: `none` (nothing matched, not even close), `near` (only
    close matches), `unavailable` (products match but none can be bought now) or `found`.

    The shopper's own refinements (a price range, a category, a collection) are left out: they
    can empty a search whose words the catalog serves well, which is no unmet demand. The page
    already found is reused when nothing narrowed it."""
    words = filters.words_only()
    if hits is None or filters != words:
        hits = await search_repository.search(db, query, words, "relevance", 1, 0)
    if hits.total == 0:
        return "none"
    if hits.fuzzy:
        return "near"
    if not await search_repository.any_buyable(db, query, words):
        return "unavailable"
    return "found"


async def _count(
    db: AsyncSession,
    query: str,
    filters: SearchFilters,
    hits: search_repository.Hits | None,
) -> None:
    """Remember the term and how it went (not who searched) without ever failing the search
    itself, the extra lookups included."""
    term = search_query.loggable_term(query)
    if term is None:
        return
    try:
        async with db.begin_nested():
            outcome = await _outcome(db, query, filters, hits)
            await search_repository.record_term(
                db,
                term,
                found_nothing=outcome == "none",
                near_miss=outcome == "near",
                unavailable=outcome == "unavailable",
            )
    except Exception:
        log.warning("search term count failed", exc_info=True)


class CurrencyUnavailableError(ValueError):
    """Prices were asked for in a currency that has no fresh rate."""


def _first_usd(at_least: int, rate: FxRate) -> int | None:
    """The smallest USD minor price whose converted price is `at_least`, None if none is."""
    if convert_usd_minor(INT4_MAX, rate) < at_least:
        return None
    low, high = 0, INT4_MAX
    while low < high:
        mid = (low + high) // 2
        if convert_usd_minor(mid, rate) >= at_least:
            high = mid
        else:
            low = mid + 1
    return low


def _last_usd(at_most: int, rate: FxRate) -> int:
    """The largest USD minor price whose converted price is `at_most` (0 always qualifies)."""
    low, high = 0, INT4_MAX
    while low < high:
        mid = (low + high + 1) // 2
        if convert_usd_minor(mid, rate) <= at_most:
            low = mid
        else:
            high = mid - 1
    return low


def _in_usd(filters: SearchFilters, currency: str, rate: FxRate | None) -> SearchFilters | None:
    """Price bounds arrive in the display currency; stored prices are USD. Convert each bound
    with the same function every price on every surface goes through, so a product is inside
    the bounds exactly when the price shown for it is. None: no product can be inside."""
    if rate is None or (filters.min_price is None and filters.max_price is None):
        return filters
    low, high = filters.min_price, filters.max_price
    if low is not None:
        low = _first_usd(low, rate)
        if low is None:
            return None
    if high is not None:
        high = _last_usd(high, rate)
    return replace(filters, min_price=low, max_price=high)


def _rate_usable(currency: str, rate: FxRate | None) -> bool:
    return currency == "USD" or (
        rate is not None
        and rate.currency == currency
        and rate.is_fresh(datetime.now(UTC), fx_max_age_hours())
    )


async def search(
    db: AsyncSession,
    raw_query: str | None,
    filters: SearchFilters,
    sort: str,
    page: int,
    page_size: int,
    *,
    count_it: bool,
    with_facets: bool,
    currency: str = "USD",
    rate: FxRate | None = None,
) -> SearchResult:
    """`currency`/`rate` are the display currency. Like the storefront, a currency without a
    fresh rate prices nothing and sells nothing: price filters are refused, `available=true`
    finds nothing."""
    query = search_query.normalize(raw_query)
    usable = _rate_usable(currency, rate)
    priced = filters.min_price is not None or filters.max_price is not None
    if priced and not usable:
        raise CurrencyUnavailableError(f"no current {currency} rate: prices cannot be filtered")
    filters_usd = _in_usd(filters, currency, rate) if usable else filters
    if filters_usd is None or (filters.available is True and not usable):
        if count_it and query and page == 1:
            await _count(db, query, filters, None)
        empty = None
        if with_facets:
            empty = {
                "total": 0,
                "tags": [],
                "options": {},
                "price_minor": {"min": None, "max": None},
                "on_sale": 0,
                "available": 0,
            }
        return SearchResult(query, [], 0, False, None, empty)
    filters = filters_usd
    hits = await search_repository.search(
        db, query, filters, sort, page_size, (page - 1) * page_size
    )
    if count_it and query and page == 1:
        await _count(db, query, filters, hits)
    facets = None
    if with_facets:
        facets = await search_repository.facets(db, query, filters, fuzzy=hits.fuzzy)
        price = facets["price_minor"]
        shown = rate if usable else None
        facets["price_minor"] = {
            edge: None
            if price[edge] is None or not usable
            else convert_usd_minor(price[edge], shown)
            for edge in ("min", "max")
        }
        if not usable:
            facets["available"] = 0
    suggestion = _did_you_mean(query, hits.products) if hits.fuzzy else None
    return SearchResult(query, hits.products, hits.total, hits.fuzzy, suggestion, facets)


async def suggest(
    db: AsyncSession, raw_query: str | None, currency: str = "USD", rate: FxRate | None = None
) -> dict:
    """Products and popular searches for the text typed so far. Each product carries its first
    picture and its "from" price in `currency`, built by the same storefront view every product
    read uses, so the price in a suggestion is the price on the product page."""
    from domains.catalog.printify_sync import present_public

    query = search_query.normalize(raw_query)
    products = await search_repository.suggest_products(db, query, SUGGEST_LIMIT)
    since = search_repository.today() - timedelta(days=POPULAR_WINDOW_DAYS - 1)
    queries = await search_repository.popular_terms(db, query, since, 5)
    shown = rate if _rate_usable(currency, rate) else None
    rows = []
    for product in products:
        view = present_public(product, shown, currency)
        rows.append(
            {
                "title": product.title,
                "slug": product.slug,
                "handle": make_handle(product.slug, product.uid),
                "category": view["category"],
                "image": view["images"][0] if view["images"] else None,
                "price_from_minor": view["price_from_minor"],
            }
        )
    return {"query": query, "currency": currency, "queries": queries, "products": rows}


async def insights(db: AsyncSession, days: int, limit: int, min_count: int) -> dict:
    return await search_repository.insights(db, days, limit, min_count)
