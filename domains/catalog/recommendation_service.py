"""Recommendations as the storefront asks for them: a product page, a cart, a customer's
account, the home page. One assembly for all of them, so the same evidence gives the same
list on every surface.

Reads never wait on the refresh job and never go stale beyond it: the evidence is a few keyed
rows (pairs, similar lists, the trending list), and whether a product can be bought is asked
of the live catalog at the moment of the read.
"""

import logging
import random
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core import config
from domains.catalog import collection_rules
from domains.catalog import recommendation_jobs as jobs
from domains.catalog import recommendation_math as rmath
from domains.catalog import recommendation_repository as repo
from domains.catalog import repository as catalog_repository
from domains.catalog import service as catalog_service
from domains.catalog.errors import (
    CollectionNotFoundError,
    PinOrderMismatchError,
    ProductNotFoundError,
)
from domains.catalog.models import Product
from domains.catalog.recommendation_models import OverrideAction, RecommendationOverride
from domains.catalog.schemas import CollectionRule

log = logging.getLogger("paintacles.recommendations")

DEFAULT_LIMIT = 8
MAX_LIMIT = 24
PAIRS_PER_SEED = 100
TOGETHER_PER_SEED = 30
PERSONAL_SEEDS = 5
PERSONAL_OWNED = 200
VIEW_SAMPLE = 0.2  # one view in five is recorded, counted as five: unbiased, a fifth the writes
VIEW_AMOUNT = 5


@dataclass(frozen=True)
class Recommended:
    product: Product
    source: str  # pinned | bought_together | similar | trending | new
    times: int | None = None


def _today() -> date:
    return datetime.now(UTC).date()


def _sampled() -> bool:
    return random.random() < VIEW_SAMPLE


async def _together(
    db: AsyncSession, seeds: list[UUID], today: date
) -> dict[UUID, list[tuple[UUID, float, int]]]:
    """For each seed, the products bought with it often enough and recently enough, with how
    strongly (faded cosine) and how many times."""
    pairs = await repo.pairs_for(db, seeds, PAIRS_PER_SEED * len(seeds))
    if not pairs:
        return {}
    involved = {p.product_a for p in pairs} | {p.product_b for p in pairs}
    stats = await repo.stats_for(db, involved)

    def orders(product_id: UUID) -> float:
        row = stats.get(product_id)
        if row is None:
            return 0.0
        return rmath.decay(row.orders_w, row.as_of, today, rmath.HALF_LIFE_ORDERS_DAYS)

    found: dict[UUID, list[tuple[UUID, float, int]]] = {}
    seed_set = set(seeds)
    for pair in pairs:
        weight = rmath.decay(pair.weight, pair.as_of, today, rmath.HALF_LIFE_ORDERS_DAYS)
        if pair.together < rmath.MIN_TOGETHER or weight < rmath.MIN_TOGETHER_WEIGHT:
            continue
        score = rmath.together_score(weight, orders(pair.product_a), orders(pair.product_b))
        for seed, other in ((pair.product_a, pair.product_b), (pair.product_b, pair.product_a)):
            if seed in seed_set:
                found.setdefault(seed, []).append((other, score, pair.together))
    for entries in found.values():
        entries.sort(key=lambda e: (-e[1], str(e[0])))
        del entries[TOGETHER_PER_SEED:]
    return found


def _similar_lists(raw: dict[UUID, list]) -> dict[UUID, list[tuple[UUID, float]]]:
    parsed: dict[UUID, list[tuple[UUID, float]]] = {}
    for seed, related in raw.items():
        for entry in related or []:
            try:
                parsed.setdefault(seed, []).append((UUID(entry[0]), float(entry[1])))
            except ValueError, TypeError, IndexError:
                log.warning("skipping a malformed similar entry for %s", seed)
    return parsed


async def _trending_ids(db: AsyncSession) -> list[UUID]:
    state = await repo.get_state(db)
    ids: list[UUID] = []
    for entry in (state.trending if state else None) or []:
        try:
            ids.append(UUID(entry[0]))
        except ValueError, TypeError, IndexError:
            continue
    return ids


async def _assemble(
    db: AsyncSession,
    seeds: list[UUID],
    limit: int,
    *,
    exclude: set[UUID] | None = None,
    pins: list[UUID] | None = None,
    today: date | None = None,
) -> list[Recommended]:
    """pinned first, then the blended evidence, then what is trending, then what is new."""
    limit = max(1, min(limit, MAX_LIMIT))
    today = today or _today()
    skip = set(exclude or ()) | set(seeds)
    evidence: list[rmath.Candidate] = []
    if seeds:
        together = await _together(db, seeds, today)
        similar = _similar_lists(await repo.similar_for(db, seeds))
        evidence = rmath.blend(seeds, together, similar, skip)
    pinned = [p for p in (pins or []) if p not in skip]
    trending = [t for t in await _trending_ids(db) if t not in skip]

    wanted = list(dict.fromkeys([*pinned, *(c.product_id for c in evidence), *trending]))
    live = await repo.live_ids(db, wanted)
    # A product with an unusually high refund rate is not recommended (it stays on sale), but
    # an admin who pinned it has decided.
    held = await repo.held_back_ids(db, [i for i in wanted if i not in set(pinned)])

    chosen: list[tuple[UUID, str, int | None]] = []
    taken: set[UUID] = set()

    def take(product_id: UUID, source: str, times: int | None = None) -> None:
        if (
            len(chosen) < limit
            and product_id in live
            and product_id not in taken
            and product_id not in held
        ):
            taken.add(product_id)
            chosen.append((product_id, source, times))

    for product_id in pinned:
        take(product_id, "pinned")
    for candidate in evidence:
        take(candidate.product_id, candidate.source, candidate.times or None)
    for product_id in trending:
        take(product_id, "trending")
    if len(chosen) < limit:
        for product_id in await repo.newest_live(db, skip | taken, limit - len(chosen)):
            taken.add(product_id)
            chosen.append((product_id, "new", None))

    products = await repo.load_products(db, [c[0] for c in chosen])
    by_id = {p.id: p for p in products}
    return [Recommended(by_id[i], source, times) for i, source, times in chosen if i in by_id]


async def for_product(
    db: AsyncSession, product_id: UUID, limit: int = DEFAULT_LIMIT
) -> list[Recommended]:
    overrides = await repo.overrides_for(db, product_id)
    pins = [o.related_id for o in overrides if o.action == OverrideAction.PIN]
    excluded = {o.related_id for o in overrides if o.action == OverrideAction.EXCLUDE}
    return await _assemble(db, [product_id], limit, exclude=excluded, pins=pins)


async def for_cart(
    db: AsyncSession, customer_id: UUID, limit: int = DEFAULT_LIMIT
) -> list[Recommended]:
    seeds = await repo.active_cart_products(db, customer_id)
    return await _assemble(db, seeds, limit)


async def for_customer(
    db: AsyncSession, customer_id: UUID, limit: int = DEFAULT_LIMIT
) -> tuple[list[Recommended], bool]:
    """Picks from what the customer bought, never what they already own. Computed from their
    own orders at the moment of the request and not stored. Returns (items, personalized)."""
    owned = await repo.customer_products(db, customer_id, PERSONAL_OWNED)
    items = await _assemble(db, owned[:PERSONAL_SEEDS], limit, exclude=set(owned))
    return items, bool(owned)


async def trending(
    db: AsyncSession, limit: int = DEFAULT_LIMIT, *, exclude: set[UUID] | None = None
) -> list[Recommended]:
    return await _assemble(db, [], limit, exclude=exclude)


# --- the view beacon --------------------------------------------------------------------


async def record_view(db: AsyncSession, product_id: UUID) -> bool:
    """Count one viewing, anonymously and only sometimes (see VIEW_SAMPLE). Returns whether it
    was recorded. Nothing about the viewer is read, so there is nothing to store."""
    if not _sampled():
        return False
    await repo.record_view(db, product_id, VIEW_AMOUNT)
    return True


# --- admin overrides --------------------------------------------------------------------


async def set_override(
    db: AsyncSession, product_id: UUID, related_id: UUID, action: OverrideAction
) -> tuple[RecommendationOverride, str]:
    """Pin or exclude `related_id` on `product_id`'s page. A product is pinned or excluded,
    never both, so setting the other action replaces the first. Returns (row, outcome) with
    outcome "created", "changed" or "same" (a repeat that does nothing)."""
    if not await repo.lock_product(db, product_id):  # also orders concurrent pin changes
        raise ProductNotFoundError(product_id)
    if not await db.get(Product, related_id):
        raise ProductNotFoundError(related_id)
    row = await repo.get_override(db, product_id, related_id)
    position = await repo.next_pin_position(db, product_id) if action == OverrideAction.PIN else 0
    if row is None:
        row = RecommendationOverride(
            product_id=product_id, related_id=related_id, action=action, position=position
        )
        db.add(row)
        await db.flush()
        return row, "created"
    if row.action == action:
        return row, "same"
    row.action, row.position = action, position
    await db.flush()
    return row, "changed"


async def remove_override(db: AsyncSession, product_id: UUID, related_id: UUID) -> str | None:
    """Delete the override. Returns the action it had, or None if there was none."""
    row = await repo.get_override(db, product_id, related_id)
    if row is None:
        return None
    removed = row.action.value
    await db.delete(row)
    await db.flush()
    return removed


async def reorder_pins(
    db: AsyncSession, product_id: UUID, related_ids: list[UUID]
) -> tuple[list[RecommendationOverride], bool]:
    """Set the order the pinned products lead in. `related_ids` must be every pinned product
    exactly once. Returns (pins in the new order, whether the order changed)."""
    if not await repo.lock_product(db, product_id):
        raise ProductNotFoundError(product_id)
    current = await repo.pins(db, product_id)
    have = [p.related_id for p in current]
    repeated = len(related_ids) - len(set(related_ids))
    unexpected = len(set(related_ids) - set(have))
    missing = len(set(have) - set(related_ids))
    if repeated or unexpected or missing:
        raise PinOrderMismatchError(missing, unexpected, repeated)
    by_id = {p.related_id: p for p in current}
    for position, related_id in enumerate(related_ids):
        by_id[related_id].position = position
    await db.flush()
    return [by_id[r] for r in related_ids], related_ids != have


# --- forcing a refresh (admin) ----------------------------------------------------------

INLINE_LIMIT = 25  # at most this many lists are rebuilt during the request itself
STALE_AT = datetime(2000, 1, 1, tzinfo=UTC)  # older than any list: sorts to the queue's front


@dataclass
class RefreshOutcome:
    scope: str
    matched: int = 0
    mode: str = "none"
    recomputed: int = 0
    pushed: int = 0
    slow: int = 0
    queued: int = 0
    orders: dict | None = None
    trending: dict | None = None


async def _scope_clause(db: AsyncSession, request):
    """The SQL for "in this scope", or None for everything. Unknown targets are errors, not
    an empty scope that looks like success."""
    dialect = db.get_bind().dialect.name
    if request.scope == "product":
        if not await db.get(Product, request.product_id):
            raise ProductNotFoundError(request.product_id)
        return Product.id == request.product_id
    if request.scope == "products":
        wanted = set(request.product_ids)
        found = set((await db.execute(select(Product.id).where(Product.id.in_(wanted)))).scalars())
        if missing := wanted - found:
            raise ProductNotFoundError(min(missing, key=str))
        return Product.id.in_(wanted)
    if request.scope == "collection":
        collection = await catalog_repository.get_collection(db, request.collection_id)
        if collection is None:
            raise CollectionNotFoundError(request.collection_id)
        return catalog_service.membership_clause(collection, dialect)
    if request.scope == "tag":
        rule = CollectionRule.model_validate(
            {"match": "all", "conditions": [{"field": "tag", "op": "equals", "value": request.tag}]}
        )
        return collection_rules.sql_clause(rule, dialect)
    if request.scope == "rule":
        return collection_rules.sql_clause(request.rule, dialect)
    return None


async def refresh(db: AsyncSession, request, now: datetime | None = None) -> RefreshOutcome:
    """Rebuild similar lists for a group of products now (small groups) or first in line at the
    next scheduled runs (large ones), and optionally run the global steps too."""
    moment = now or datetime.now(UTC)
    scope = await _scope_clause(db, request)
    out = RefreshOutcome(scope=request.scope, matched=await repo.count_in_scope(db, scope))
    if out.matched:
        if db.get_bind().dialect.name != "postgresql":
            out.mode = "skipped"
        elif out.matched <= INLINE_LIMIT:
            ids = await repo.ids_in_scope(db, scope, INLINE_LIMIT)
            report = await jobs.recompute_similar(db, ids, moment)
            out.mode = "inline"
            out.recomputed = report["refreshed"]
            out.pushed = report["pushed"]
            out.slow = report.get("slow", 0)
        else:
            await repo.mark_similar_stale(db, scope, STALE_AT)
            out.mode, out.queued = "queued", out.matched
    if request.count_orders or request.trending:
        state = await repo.lock_state(db)
        busy = {"skipped": "another refresh is running"}
        if request.count_orders:
            out.orders = busy if state is None else await jobs.count_orders(db, state, moment)
        if request.trending:
            if state is None:
                out.trending = busy
            else:
                state.trending_dirty, state.trending_built_at = True, None
                out.trending = await jobs.rebuild_trending(db, state, moment)
    return out


# --- refund quality (admin) -------------------------------------------------------------


QUALITY_DAYS = 180
QUALITY_REFUND_LIMIT = 500


def thresholds() -> dict:
    return {
        "min_units": config.refund_guard_min_units(),
        "min_rate": config.refund_guard_min_percent() / 100,
        "multiple_of_average": config.refund_guard_multiple(),
    }


def _quality_numbers(stats, prior: float, today: date) -> dict:
    units = rmath.decay(stats.units_w, stats.as_of, today, rmath.HALF_LIFE_ORDERS_DAYS)
    refunded = rmath.decay(stats.refund_w, stats.as_of, today, rmath.HALF_LIFE_ORDERS_DAYS)
    return {
        "units": round(units, 2),
        "refunded": round(refunded, 2),
        "raw_rate": round(min(1.0, refunded / units), 4) if units > 0 else 0.0,
        "rate": round(rmath.refund_rate(units, refunded, prior), 4),
        "held_back": stats.held_back,
    }


async def quality_list(
    db: AsyncSession,
    held_back: bool | None,
    page: int,
    page_size: int,
    today: date | None = None,
) -> tuple[list[dict], int, float]:
    """Products with refunds, worst first by the smoothed rate, a page at a time; the total
    and the catalog average. The rows with refunds are few next to the catalog, so the page
    is cut here rather than in SQL, where the fading has no cheap form."""
    today = today or _today()
    state = await repo.get_state(db)
    prior = state.refund_prior if state else 0.0
    items = []
    for stats, title, slug, uid, product_status in await repo.quality_rows(db):
        if held_back is not None and stats.held_back != held_back:
            continue
        items.append(
            {
                "product_id": stats.product_id,
                "handle": f"{slug}-{uid}",
                "title": title,
                "status": product_status,
                **_quality_numbers(stats, prior, today),
            }
        )
    items.sort(key=lambda i: (-i["rate"], -i["units"], str(i["product_id"])))
    start = (page - 1) * page_size
    return items[start : start + page_size], len(items), prior


async def product_quality(
    db: AsyncSession, product_id: UUID, days: int = QUALITY_DAYS, today: date | None = None
) -> dict:
    """One product's refund picture, and where it comes from: by reason and by variant (a
    bad size or colour shows up here before it shows up on the whole product)."""
    today = today or _today()
    product = await catalog_service.get_by_id(db, product_id)
    state = await repo.get_state(db)
    prior = state.refund_prior if state else 0.0
    stats = (await repo.load_stats(db, {product_id})).get(product_id)
    numbers = (
        _quality_numbers(stats, prior, today)
        if stats
        else {
            "units": 0.0,
            "refunded": 0.0,
            "raw_rate": 0.0,
            "rate": round(prior, 4),
            "held_back": False,
        }
    )
    since = datetime.now(UTC) - timedelta(days=days)
    reasons: dict[str, list[float]] = {}
    refunded_by_variant: dict[UUID | None, float] = {}
    titles: dict[UUID | None, str] = {}
    for reason, share, lines in await repo.product_refunds(
        db, product_id, since, QUALITY_REFUND_LIMIT
    ):
        entry = reasons.setdefault(reason, [0, 0.0])
        entry[0] += 1
        for variant_id, (title, quantity) in lines.items():
            entry[1] += share * quantity
            refunded_by_variant[variant_id] = refunded_by_variant.get(variant_id, 0.0) + (
                share * quantity
            )
            titles[variant_id] = title
    sold = await repo.variant_sales(db, product_id, since)
    variants = [
        {
            "variant_id": variant_id,
            "title": sold[variant_id][0] if variant_id in sold else titles.get(variant_id, ""),
            "sold": sold[variant_id][1] if variant_id in sold else 0,
            "refunded": round(refunded_by_variant.get(variant_id, 0.0), 2),
        }
        for variant_id in set(sold) | set(refunded_by_variant)
    ]
    variants.sort(key=lambda v: (-v["refunded"], v["title"]))
    return {
        "product_id": product.id,
        "handle": product.handle,
        "title": product.title,
        **numbers,
        "average_rate": round(prior, 4),
        "thresholds": thresholds(),
        "days": days,
        "by_reason": [
            {"key": key, "refunds": int(count), "units": round(units, 2)}
            for key, (count, units) in sorted(reasons.items())
        ],
        "by_variant": variants,
    }
