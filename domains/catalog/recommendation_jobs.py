"""The refresh behind recommendations: bounded steps, each safe to repeat, none able to stop
the others.

Run on a schedule (and by the serverless pull route). Each run does only the work there is:

1. count   Newly paid orders, once each, in the order they were paid. An order counts only
           after SETTLE has passed and only if it is still a sale, so a cancelled or quickly
           refunded order never counts. A bookmark (time, id) moves in the same transaction as
           the counters, so a crash counts nothing twice and loses nothing.
2. views   Fold the anonymous view counts into the counters.
3. trend   Rebuild the trending list when sales or views changed it, at most hourly.
4. similar Recompute the lists of products whose title or tags changed or that have none,
           plus the longest unrefreshed (monthly), a bounded number per run (PostgreSQL only:
           it reads the search index). A recomputed product is also pushed into the lists of
           the products most like it, so a new product shows up beside its neighbours now,
           not at their next recheck.
5. refunds Fold approved refunds into each product's refund rate, once each. A refund is a
           share of its order (amount over order total), spread over that order's products
           and scaled by its reason (see recommendation_math), and counts against the day
           the sale was made, so it cancels exactly the weight that sale added.
6. guard   Once a day, re-judge every product with sales or refunds against the catalog's
           average refund rate. A product with an unusually high rate is held back from
           recommendations (it stays on sale).
7. prune   Once a day, drop counters nothing has touched for two years.

A step that fails is recorded as a dead letter and reported; the others still run.
"""

import logging
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from core import config
from domains.catalog import recommendation_math as rmath
from domains.catalog import recommendation_repository as repo
from domains.catalog.recommendation_models import ProductPair, ProductStats
from domains.ops import service as ops_service

log = logging.getLogger("paintacles.recommendations")

# A paid order is counted a day later, when a quick cancel or refund has had its chance.
SETTLE = timedelta(hours=24)
ORDER_BATCH = 500
REFUND_BATCH = 500
# A run keeps counting while batches come back full, up to this many, so a store with a long
# history catches up in hours rather than weeks; a normal run is one small batch.
MAX_BATCHES_PER_RUN = 10
MAX_PRODUCTS_PER_ORDER = 10  # bounds the pairs per order at 45
VIEW_DAY_CAP = 1000  # views counted per product per day (a view is cheap to fake)

TRENDING_SIZE = 30
TRENDING_MIN_SCORE = 0.05
TRENDING_WINDOW_DAYS = 60  # older counters have faded below the minimum
TRENDING_REBUILD_EVERY = timedelta(hours=1)

SIMILAR_SIZE = 12
SIMILAR_BATCH = 100
# Changed products are pushed into their neighbours' lists at once (see refresh_similar), so
# this full recheck is only the safety net for drift: monthly.
SIMILAR_REFRESH_EVERY = timedelta(days=30)
SIMILAR_TERMS = 6
# A word in more than this share of products says little about which are alike.
COMMON_WORD_SHARE = 0.05
COMMON_WORD_MIN_CATALOG = 40  # below this every word is "common"; keep them all
# One product's similar list may take this long. A word set that matches much of the catalog
# is cut off and gives an empty list, rather than holding up the run (and the products after it).
SIMILAR_TIME_LIMIT = "3s"

SIMILAR_LOCK_KEY = 727001  # arbitrary, only has to be the same everywhere

RETENTION_DAYS = 730
TASK = "catalog.recommendations_refresh"


def _stats_row(product_id: UUID, day: date) -> ProductStats:
    return ProductStats(
        product_id=product_id,
        orders_w=0.0,
        trend_w=0.0,
        views_w=0.0,
        units_w=0.0,
        refund_w=0.0,
        held_back=False,
        orders_count=0,
        as_of=day,
    )


def _counters(row: ProductStats) -> rmath.Counters:
    return rmath.Counters(
        row.orders_w, row.trend_w, row.views_w, row.as_of, row.units_w, row.refund_w
    )


def _store(row: ProductStats, counters: rmath.Counters) -> None:
    row.orders_w, row.trend_w, row.views_w, row.as_of = (
        counters.orders,
        counters.trend,
        counters.views,
        counters.as_of,
    )
    row.units_w, row.refund_w = counters.units, counters.refunds


def _judge(rows: list[ProductStats], prior: float, today: date) -> int:
    """Set `held_back` on each row from its refund rate as of `today`; returns how many are
    held back."""
    min_units = float(config.refund_guard_min_units())
    min_rate = config.refund_guard_min_percent() / 100
    multiple = float(config.refund_guard_multiple())
    held = 0
    for row in rows:
        units = rmath.decay(row.units_w, row.as_of, today, rmath.HALF_LIFE_ORDERS_DAYS)
        refunds = rmath.decay(row.refund_w, row.as_of, today, rmath.HALF_LIFE_ORDERS_DAYS)
        row.held_back = rmath.is_held_back(
            units, refunds, prior, min_units=min_units, min_rate=min_rate, multiple=multiple
        )
        held += row.held_back
    return held


async def count_batch(db: AsyncSession, state, now: datetime) -> dict:
    after = None
    if state.cursor_at is not None and state.cursor_id is not None:
        after = (state.cursor_at, state.cursor_id)
    events = await repo.settled_events(db, after, now - SETTLE, ORDER_BATCH)
    if not events:
        return {"orders": 0}

    order_ids = list({order_id for order_id, _, _ in events})
    by_order = await repo.order_products(db, order_ids)
    units_by_order = await repo.order_units(db, order_ids)
    products: set[UUID] = set()
    pair_keys: set[tuple[UUID, UUID]] = set()
    plan: list[tuple[date, list[UUID], dict[UUID, int]]] = []
    counted: set[UUID] = set()
    for order_id, paid_at, _ in events:
        if order_id in counted:
            continue  # two paid events for one order is still one sale
        counted.add(order_id)
        items = by_order.get(order_id, [])[:MAX_PRODUCTS_PER_ORDER]
        if not items:
            continue
        plan.append((repo.utc_day(paid_at), items, units_by_order.get(order_id, {})))
        products.update(items)
        for index, first in enumerate(items):
            for second in items[index + 1 :]:
                pair_keys.add((min(first, second), max(first, second)))

    stats = await repo.load_stats(db, products)
    pairs = await repo.load_pairs(db, pair_keys)
    for day, items, units in plan:
        for product_id in items:
            row = stats.get(product_id)
            if row is None:
                row = stats[product_id] = _stats_row(product_id, day)
                db.add(row)
            _store(
                row,
                rmath.add_events(
                    _counters(row),
                    day,
                    orders=1.0,
                    trend=1.0,
                    units=float(max(1, units.get(product_id, 1))),
                ),
            )
            row.orders_count += 1
        for index, first in enumerate(items):
            for second in items[index + 1 :]:
                key = (min(first, second), max(first, second))
                pair = pairs.get(key)
                if pair is None:
                    pair = pairs[key] = ProductPair(
                        product_a=key[0], product_b=key[1], together=0, weight=0.0, as_of=day
                    )
                    db.add(pair)
                pair.weight, pair.as_of = rmath.bump(
                    pair.weight, pair.as_of, day, rmath.HALF_LIFE_ORDERS_DAYS
                )
                pair.together += 1

    # More sales lower a product's refund rate: re-judge those that have any refunds.
    _judge(
        [row for row in stats.values() if row.refund_w > 0 or row.held_back],
        state.refund_prior,
        repo.utc_day(now),
    )
    _, last_at, last_id = events[-1]
    state.cursor_at, state.cursor_id = last_at, last_id
    state.trending_dirty = True
    await db.flush()
    return {"orders": len(plan), "products": len(products), "pairs": len(pair_keys)}


async def count_orders(db: AsyncSession, state, now: datetime) -> dict:
    total = {"orders": 0}
    for _ in range(MAX_BATCHES_PER_RUN):
        batch = await count_batch(db, state, now)
        for key, value in batch.items():
            total[key] = total.get(key, 0) + value
        if batch["orders"] < ORDER_BATCH:
            break
    return total


async def fold_refunds(db: AsyncSession, state, now: datetime) -> dict:
    """Count each approved refund once, against the products of the order it refunds.

    A refund counts only if it was decided after the sale settled (inside the settle window
    the sale either never counted, because the order was cancelled or fully refunded, or
    counts in full, so there is nothing to take back) and only once the count step has
    reached that sale: a refund that overtakes it waits, and everything behind it with it, so
    the bookmark never skips one. In steady state the count step runs just before this one and
    there is no wait. (While a long history is being caught up for the first time, a refund of
    an old order that was no longer a sale when the count reached it can count without its
    sale; the effect fades with the same half-life and needs MIN_UNITS of sales to matter.)
    """
    order_cursor = None
    if state.cursor_at is not None and state.cursor_id is not None:
        order_cursor = (state.cursor_at, state.cursor_id)
    total = {"refunds": 0, "waiting": 0}
    for _ in range(MAX_BATCHES_PER_RUN):
        after = None
        if state.refund_cursor_at is not None and state.refund_cursor_id is not None:
            after = (state.refund_cursor_at, state.refund_cursor_id)
        rows = await repo.approved_refunds(db, after, REFUND_BATCH)
        if not rows:
            break
        order_ids = list({row[4] for row in rows})
        paid = await repo.first_paid(db, order_ids)
        units = await repo.order_units(db, order_ids)
        stats = await repo.load_stats(
            db, {product_id for per_order in units.values() for product_id in per_order}
        )
        last = None
        touched: dict[UUID, ProductStats] = {}
        waiting = False
        for request_id, decided_at, amount, reason, order_id, order_total in rows:
            key = paid.get(order_id)
            if key is not None and decided_at > key[0] + SETTLE:
                if order_cursor is None or key > order_cursor:
                    waiting = True  # the sale is not counted yet; this and later ones wait
                    break
                share = min(1.0, amount / order_total) if order_total > 0 else 0.0
                weight = share * rmath.refund_weight(reason)
                if weight > 0:
                    day = repo.utc_day(key[0])
                    for product_id, quantity in units.get(order_id, {}).items():
                        row = stats.get(product_id)
                        if row is None:
                            continue  # beyond the order's counted products: never a sale here
                        _store(
                            row,
                            rmath.add_events(_counters(row), day, refunds=quantity * weight),
                        )
                        touched[product_id] = row
                    total["refunds"] += 1
            last = (decided_at, request_id)
        if touched:
            _judge(list(touched.values()), state.refund_prior, repo.utc_day(now))
        if last is not None:
            state.refund_cursor_at, state.refund_cursor_id = last
        await db.flush()
        if waiting:
            total["waiting"] = 1
            break
        if len(rows) < REFUND_BATCH:
            break
    return total


async def guard_sweep(db: AsyncSession, state, now: datetime) -> dict:
    """Once a day: the catalog's average refund rate, then every product re-judged against
    it. Products fade and the average moves, so a flag set last month can lapse by itself."""
    today = repo.utc_day(now)
    if state.refund_swept_on == today:
        return {"swept": False}
    rows = await repo.refund_rows(db)
    units = refunds = 0.0
    for row in rows:
        units += rmath.decay(row.units_w, row.as_of, today, rmath.HALF_LIFE_ORDERS_DAYS)
        refunds += rmath.decay(row.refund_w, row.as_of, today, rmath.HALF_LIFE_ORDERS_DAYS)
    state.refund_prior = min(1.0, refunds / units) if units > 0 else 0.0
    held = _judge(rows, state.refund_prior, today)
    state.refund_swept_on = today
    return {"swept": True, "products": len(rows), "held_back": held}


async def fold_views(db: AsyncSession, state) -> dict:
    taken = await repo.take_views(db)
    if not taken:
        return {"views": 0}
    stats = await repo.load_stats(db, {product_id for _, product_id, _ in taken})
    for day, product_id, views in taken:
        row = stats.get(product_id)
        if row is None:
            row = stats[product_id] = _stats_row(product_id, day)
            db.add(row)
        _store(row, rmath.add_events(_counters(row), day, views=float(min(views, VIEW_DAY_CAP))))
    state.trending_dirty = True
    await db.flush()
    return {"views": sum(views for _, _, views in taken), "products": len(stats)}


async def rebuild_trending(db: AsyncSession, state, now: datetime) -> dict:
    due = (
        state.trending_built_at is None
        or now - _aware(state.trending_built_at) >= TRENDING_REBUILD_EVERY
    )
    if not (state.trending_dirty and due):
        return {"rebuilt": False}
    today = now.astimezone(UTC).date()
    ranked = []
    rows = await repo.trending_candidates(db, today - timedelta(days=TRENDING_WINDOW_DAYS))
    for row in rows:
        trend = rmath.decay(row.trend_w, row.as_of, today, rmath.HALF_LIFE_TREND_DAYS)
        views = rmath.decay(row.views_w, row.as_of, today, rmath.HALF_LIFE_TREND_DAYS)
        score = rmath.trend_score(trend, views)
        if score >= TRENDING_MIN_SCORE:
            ranked.append((score, str(row.product_id)))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    state.trending = [[product_id, round(score, 4)] for score, product_id in ranked[:TRENDING_SIZE]]
    state.trending_built_at = now
    state.trending_dirty = False
    await db.flush()
    return {"rebuilt": True, "listed": len(state.trending)}


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _tsquery(words: list[str]) -> str:
    quoted = ["'" + word.replace("\\", "\\\\").replace("'", "''") + "'" for word in words]
    return " | ".join(quoted)


async def recompute_similar(db: AsyncSession, product_ids: list[UUID], now: datetime) -> dict:
    """Recompute these products' similar lists now, changed or not, and push each into its
    neighbours' lists. Shared by the scheduled refresh and the admin's forced refresh, so the
    same inputs give the same lists either way."""
    if db.get_bind().dialect.name != "postgresql":
        return {"skipped": "needs PostgreSQL (reads the search index)"}
    if not product_ids:
        return {"refreshed": 0}
    # One batch of list writes at a time. Each product's write also touches its neighbours'
    # lists, so two batches overlapping could each wait on rows the other holds; taking turns
    # (until this transaction ends) rules that out.
    await db.execute(sa.text(f"SELECT pg_advisory_xact_lock({SIMILAR_LOCK_KEY})"))
    frequency, total = await repo.document_frequencies(db)
    judge_common = total >= COMMON_WORD_MIN_CATALOG
    refreshed = slow = pushed = 0
    # Set inside the caller's savepoint (or request transaction), so a failure undoes it; on
    # success it is lifted below so later work is not held to it.
    await db.execute(sa.text(f"SET LOCAL statement_timeout = '{SIMILAR_TIME_LIMIT}'"))
    for product_id in product_ids:
        digest, terms = await repo.product_terms(db, product_id)
        if digest is None:
            continue
        words = [
            lexeme
            for lexeme, weights in terms
            if weights
            and set(weights) & {"A", "B"}  # title and tag words, not the description
            and not (judge_common and frequency.get(lexeme, 0) > COMMON_WORD_SHARE * total)
        ]
        words.sort(key=lambda w: (frequency.get(w, 0), w))  # rarest first
        words = words[:SIMILAR_TERMS]
        related = []
        if words:
            try:
                async with db.begin_nested():
                    found = await repo.most_like(db, product_id, _tsquery(words), SIMILAR_SIZE)
                related = [[str(other), round(score, 4)] for other, score in found]
            except DBAPIError as exc:
                if "statement timeout" not in str(exc):
                    raise
                slow += 1
                log.warning("similar list for %s timed out; stored empty", product_id)
        await repo.save_similar(db, product_id, digest, now, related)
        pushed += await repo.merge_into_similar(
            db, {UUID(other): score for other, score in related}, product_id, SIMILAR_SIZE
        )
        refreshed += 1
    await db.execute(sa.text("RESET statement_timeout"))
    report = {"refreshed": refreshed, "pushed": pushed}
    return {**report, "slow": slow} if slow else report


async def refresh_similar(db: AsyncSession, now: datetime) -> dict:
    if db.get_bind().dialect.name != "postgresql":
        return {"skipped": "needs PostgreSQL (reads the search index)"}
    todo = await repo.stale_similar(db, now - SIMILAR_REFRESH_EVERY, SIMILAR_BATCH)
    if not todo:
        return {"refreshed": 0}
    report = await recompute_similar(db, todo, now)
    return {**report, "waiting": len(todo) == SIMILAR_BATCH}


async def prune(db: AsyncSession, state, now: datetime) -> dict:
    today = now.astimezone(UTC).date()
    if state.pruned_on == today:
        return {"pruned": False}
    dropped = await repo.prune(db, today - timedelta(days=RETENTION_DAYS))
    state.pruned_on = today
    return {"pruned": True, **dropped}


async def run_refresh(db: AsyncSession, now: datetime | None = None) -> dict:
    """One pass. Flushes only; the caller commits."""
    moment = now or datetime.now(UTC)
    state = await repo.lock_state(db)
    if state is None:
        return {"skipped": "another refresh is running"}
    report: dict = {}
    failures: dict[str, str] = {}
    steps = (
        ("count", lambda: count_orders(db, state, moment)),
        ("refunds", lambda: fold_refunds(db, state, moment)),
        ("views", lambda: fold_views(db, state)),
        ("trending", lambda: rebuild_trending(db, state, moment)),
        ("similar", lambda: refresh_similar(db, moment)),
        ("guard", lambda: guard_sweep(db, state, moment)),
        ("prune", lambda: prune(db, state, moment)),
    )
    for name, step in steps:
        try:
            async with db.begin_nested():
                report[name] = await step()
        except Exception as exc:
            log.exception("recommendations step failed: %s", name)
            failures[name] = f"{type(exc).__name__}: {exc}"
            await db.refresh(state)  # the rolled-back step may have left it half updated
    for name, error in failures.items():
        await ops_service.record_failure(db, TASK, name, error, {})
    if failures:
        report["failed"] = failures
    return report
