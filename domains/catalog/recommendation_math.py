"""The arithmetic behind recommendations, with no database in it.

Counters that fade. A count that only grows ranks last year's bestseller above this month's
and never forgets a pair that stopped selling. Instead each counter halves every `half_life`
days. It is stored as (weight, as_of): the weight is its value on day `as_of`, and its value
on any later day is `weight * 0.5 ** (days / half_life)`. So a counter costs one number and
one date however long it lives, adding an order is one multiplication, and reading it
never needs a background job to have aged it.

Scores are deterministic: the same counters and the same day give the same list, whichever
surface asks (product page, cart, account).
"""

import math
from dataclasses import dataclass
from datetime import date
from uuid import UUID

# How fast things fade. Purchases that go together stay meaningful for months; what is
# trending should reflect this fortnight.
HALF_LIFE_ORDERS_DAYS = 90.0
HALF_LIFE_TREND_DAYS = 7.0

# A pair is only suggested after this many co-purchases (ever) and while its faded weight is
# still at least MIN_TOGETHER_WEIGHT, so an old coincidence stops being shown.
MIN_TOGETHER = 3
MIN_TOGETHER_WEIGHT = 1.0

# Blend weights: a purchase signal counts more than similar wording.
WEIGHT_TOGETHER = 1.0
WEIGHT_SIMILAR = 0.4

# Views are a weak, inflatable signal: they add a little to trending, and only up to a cap.
VIEW_WEIGHT = 0.02
VIEW_CAP = 200.0


def age_days(since: date, today: date) -> int:
    return max(0, (today - since).days)


def decay(weight: float, since: date, today: date, half_life: float) -> float:
    """The counter's value on `today`."""
    return weight * 0.5 ** (age_days(since, today) / half_life)


def bump(
    weight: float, as_of: date, day: date, half_life: float, amount: float = 1.0
) -> tuple[float, date]:
    """Add `amount` that happened on `day` to a counter valid as of `as_of`.

    Returns the new (weight, as_of). An event older than the counter's date is folded in at
    its faded value, so the order events arrive in does not change the result."""
    reference = max(as_of, day)
    return (
        decay(weight, as_of, reference, half_life) + decay(amount, day, reference, half_life),
        reference,
    )


def together_score(pair_weight: float, orders_a: float, orders_b: float) -> float:
    """How strongly two products go together: their shared purchases against how often each
    sells at all (cosine). A best seller that is in everyone's order is not a good partner
    for everything, which raw counts would say."""
    if pair_weight <= 0 or orders_a <= 0 or orders_b <= 0:
        return 0.0
    denominator = math.sqrt(orders_a) * math.sqrt(orders_b)  # not sqrt(a * b): that underflows
    return min(1.0, pair_weight / denominator) if denominator > 0 else 0.0


def trend_score(trend_w: float, views_w: float) -> float:
    return trend_w + VIEW_WEIGHT * min(views_w, VIEW_CAP)


@dataclass(frozen=True)
class Candidate:
    product_id: UUID
    score: float
    source: str  # "bought_together" | "similar"
    times: int = 0  # co-purchases behind a bought_together suggestion


def blend(
    seeds: list[UUID],
    together: dict[UUID, list[tuple[UUID, float, int]]],
    similar: dict[UUID, list[tuple[UUID, float]]],
    exclude: set[UUID],
) -> list[Candidate]:
    """One ranked list for one or many seed products (a product page, a cart, a customer's
    recent purchases). Each seed adds `together` and `similar` evidence for its neighbours;
    evidence adds up across seeds, so a product that goes with two things in the cart ranks
    above one that goes with a single thing. Ties break on id so the order never flickers."""
    totals: dict[UUID, list[float]] = {}  # id -> [together, similar, times]
    skip = exclude | set(seeds)
    for seed in seeds:
        for other, score, times in together.get(seed, ()):
            if other not in skip:
                entry = totals.setdefault(other, [0.0, 0.0, 0])
                entry[0] += WEIGHT_TOGETHER * score
                entry[2] += times
        for other, score in similar.get(seed, ()):
            if other not in skip:
                totals.setdefault(other, [0.0, 0.0, 0])[1] += WEIGHT_SIMILAR * score
    ranked = [
        Candidate(
            other,
            entry[0] + entry[1],
            "bought_together" if entry[0] >= entry[1] else "similar",
            int(entry[2]),
        )
        for other, entry in totals.items()
    ]
    ranked.sort(key=lambda c: (-c.score, str(c.product_id)))
    return ranked


@dataclass(frozen=True)
class Counters:
    orders: float
    trend: float
    views: float
    as_of: date


def add_events(
    counters: Counters, day: date, *, orders: float = 0.0, trend: float = 0.0, views: float = 0.0
) -> Counters:
    """Bring all three counters to the later of their date and `day`, then add what happened
    on `day`. Used for a sale (orders and trend) and for viewings (views)."""
    ref = max(counters.as_of, day)
    return Counters(
        decay(counters.orders, counters.as_of, ref, HALF_LIFE_ORDERS_DAYS)
        + decay(orders, day, ref, HALF_LIFE_ORDERS_DAYS),
        decay(counters.trend, counters.as_of, ref, HALF_LIFE_TREND_DAYS)
        + decay(trend, day, ref, HALF_LIFE_TREND_DAYS),
        decay(counters.views, counters.as_of, ref, HALF_LIFE_TREND_DAYS)
        + decay(views, day, ref, HALF_LIFE_TREND_DAYS),
        ref,
    )
