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
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import recommendation_math as rmath
from domains.catalog import recommendation_repository as repo
from domains.catalog.errors import ProductNotFoundError
from domains.catalog.models import Product
from domains.catalog.recommendation_models import OverrideAction, RecommendationOverride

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

    chosen: list[tuple[UUID, str, int | None]] = []
    taken: set[UUID] = set()

    def take(product_id: UUID, source: str, times: int | None = None) -> None:
        if len(chosen) < limit and product_id in live and product_id not in taken:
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


async def trending(db: AsyncSession, limit: int = DEFAULT_LIMIT) -> list[Recommended]:
    return await _assemble(db, [], limit)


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
    for each in (product_id, related_id):
        if not await db.get(Product, each):
            raise ProductNotFoundError(each)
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
