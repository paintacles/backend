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


# Refund rate. A refund counts against a product by how much it says about the product:
# a defect or a lost parcel in full, a change of mind at half, and a cancel before production
# not at all (nothing was made, so nothing is learned about the product).
REFUND_REASON_WEIGHT = {
    "defect": 1.0,
    "lost": 1.0,
    "preference": 0.5,
    "cancel_pre_production": 0.0,
}
# The rate is smoothed toward the catalog average as if each product had this many extra
# sales at that average, so one refund on two sales does not condemn a product.
SMOOTHING_UNITS = 10.0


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


def refund_weight(reason: str) -> float:
    return REFUND_REASON_WEIGHT.get(reason, 1.0)


def refund_rate(units: float, refunds: float, prior: float) -> float:
    """Refunded share of sales, smoothed toward `prior` (the catalog average). Both counts
    must be as of the same day; they fade at the same speed, so the rate of a product that
    stops selling drifts back to the average instead of staying condemned forever."""
    units, refunds = max(0.0, units), max(0.0, refunds)
    return min(1.0, (refunds + SMOOTHING_UNITS * prior) / (units + SMOOTHING_UNITS))


def is_held_back(
    units: float,
    refunds: float,
    prior: float,
    *,
    min_units: float,
    min_rate: float,
    multiple: float,
) -> bool:
    """High enough, often enough, and unusual for this catalog: all three, so a small shop
    with a high average, or a product with a handful of sales, is not flagged by accident."""
    if units < min_units:
        return False
    rate = refund_rate(units, refunds, prior)
    return rate >= min_rate and rate >= multiple * prior


@dataclass(frozen=True)
class Counters:
    orders: float
    trend: float
    views: float
    as_of: date
    units: float = 0.0
    refunds: float = 0.0


def add_events(
    counters: Counters,
    day: date,
    *,
    orders: float = 0.0,
    trend: float = 0.0,
    views: float = 0.0,
    units: float = 0.0,
    refunds: float = 0.0,
) -> Counters:
    """Bring all the counters to the later of their date and `day`, then add what happened
    on `day`. Used for a sale (orders, trend, units), a refund (refunds, dated by the sale it
    refunds so it cancels that sale's weight exactly) and viewings (views)."""
    ref = max(counters.as_of, day)
    return Counters(
        decay(counters.orders, counters.as_of, ref, HALF_LIFE_ORDERS_DAYS)
        + decay(orders, day, ref, HALF_LIFE_ORDERS_DAYS),
        decay(counters.trend, counters.as_of, ref, HALF_LIFE_TREND_DAYS)
        + decay(trend, day, ref, HALF_LIFE_TREND_DAYS),
        decay(counters.views, counters.as_of, ref, HALF_LIFE_TREND_DAYS)
        + decay(views, day, ref, HALF_LIFE_TREND_DAYS),
        ref,
        decay(counters.units, counters.as_of, ref, HALF_LIFE_ORDERS_DAYS)
        + decay(units, day, ref, HALF_LIFE_ORDERS_DAYS),
        decay(counters.refunds, counters.as_of, ref, HALF_LIFE_ORDERS_DAYS)
        + decay(refunds, day, ref, HALF_LIFE_ORDERS_DAYS),
    )
