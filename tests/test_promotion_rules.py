"""The arithmetic of a discount: percent and fixed, caps, the cost floor, exact cents."""

import random
from decimal import Decimal

import pytest

from domains.promotions.rules import DiscountLine, Terms, compute
from shared.fx import FxRate


def line(key, qty, unit, cost=None, eligible=True):
    return DiscountLine(key, qty, unit, cost, eligible)


def percent(bp, **kw):
    return Terms(kind="percent", percent_bp=bp, **kw)


def fixed(amount, **kw):
    return Terms(kind="fixed_amount", amount_usd_minor=amount, **kw)


def test_percent_of_the_eligible_lines():
    r = compute(percent(1000), [line("a", 2, 2500, 1000), line("b", 1, 1000, 400)], None)
    assert r.total_minor == 600 and not r.limited
    assert sum(r.by_key.values()) == 600
    assert r.by_key == {"a": 500, "b": 100}


def test_fixed_amount_never_exceeds_the_eligible_total():
    r = compute(fixed(99_999), [line("a", 1, 2000, 100)], None)
    assert r.total_minor == 1900 and r.limited  # held back to the cost floor, not the price


def test_a_cap_on_a_percent_discount_is_not_the_cost_floor():
    r = compute(percent(5000, max_discount_usd_minor=300), [line("a", 1, 4000, 500)], None)
    assert r.total_minor == 300 and not r.limited


def test_the_cost_floor_trims_and_says_so():
    # 90% off a 2000 item that costs 1500 can only take 500 off.
    r = compute(percent(9000), [line("a", 1, 2000, 1500)], None)
    assert r.total_minor == 500 and r.limited and r.by_key == {"a": 500}


def test_a_hundred_percent_never_makes_a_free_sale():
    lines = [line("a", 1, 2000, 1200), line("b", 3, 1000, 600)]
    r = compute(percent(10_000), lines, None)
    charged = sum(x.total for x in lines) - r.total_minor
    assert r.total_minor == 800 + 1200 and r.limited
    assert charged == 1200 + 1800 > 0  # every line still pays at least what it costs


def test_a_line_with_no_known_cost_is_never_discounted():
    r = compute(percent(5000), [line("known", 1, 2000, 500), line("unknown", 1, 2000, None)], None)
    assert set(r.by_key) == {"known"} and r.limited  # half of 4000 was wanted, 1000 given


def test_only_eligible_lines_are_discounted():
    r = compute(
        percent(1000),
        [line("in", 1, 2000, 100), line("out", 1, 8000, 100, eligible=False)],
        None,
    )
    assert r.total_minor == 200 and set(r.by_key) == {"in"}


def test_nothing_eligible_says_so():
    r = compute(percent(1000), [line("out", 1, 2000, 100, eligible=False)], None)
    assert r.total_minor == 0 and r.reason == "no_eligible_items"
    assert compute(percent(1000), [], None).reason == "no_eligible_items"


def test_minimum_subtotal_counts_the_whole_order():
    lines = [line("in", 1, 3000, 100), line("out", 1, 3000, 100, eligible=False)]
    ok = compute(percent(1000, min_subtotal_usd_minor=6000), lines, None)
    assert ok.total_minor == 300 and ok.reason is None
    short = compute(percent(1000, min_subtotal_usd_minor=6001), lines, None)
    assert short.total_minor == 0 and short.reason == "min_subtotal"
    assert short.min_subtotal_minor == 6001


def test_cents_add_up_exactly():
    lines = [line("a", 1, 333, 1), line("b", 1, 333, 1), line("c", 1, 334, 1)]
    r = compute(fixed(100), lines, None)
    assert r.total_minor == 100 and sum(r.by_key.values()) == 100
    assert r.by_key == {"a": 33, "b": 33, "c": 34}  # leftover cent to the larger remainder


def test_the_same_cart_always_gets_the_same_split():
    lines = [line(k, 1, 1000, 1) for k in "abcdef"]
    first = compute(fixed(100), lines, None)
    assert first == compute(fixed(100), list(reversed(lines)), None)


def test_a_capped_line_passes_its_share_to_the_others():
    # "a" can only give 100 (cost 900 of 1000), so "b" carries the rest of a 500 discount.
    r = compute(fixed(500), [line("a", 1, 1000, 900), line("b", 1, 1000, 100)], None)
    assert r.by_key == {"a": 100, "b": 400} and r.total_minor == 500 and not r.limited


def test_fixed_amounts_are_converted_to_the_order_currency():
    fx = FxRate("EUR", Decimal("0.9"), 1, None)
    r = compute(fixed(1000), [line("a", 1, 5000, 100)], fx)
    assert r.total_minor == 900


@pytest.mark.parametrize("seed", range(40))
def test_invariants_hold_for_arbitrary_carts(seed):
    rng = random.Random(seed)
    lines = [
        line(
            f"l{i}",
            rng.randint(1, 5),
            rng.randint(1, 9000),
            rng.choice([None, rng.randint(1, 8000)]),
            rng.random() < 0.8,
        )
        for i in range(rng.randint(1, 8))
    ]
    terms = rng.choice([percent(rng.randint(1, 10_000)), fixed(rng.randint(1, 50_000))])
    r = compute(terms, lines, None)
    assert r.total_minor >= 0 and sum(r.by_key.values()) == r.total_minor
    for x in lines:
        given = r.by_key.get(x.key, 0)
        assert given <= x.room  # never below cost, never any off an unknown-cost line
        if given:  # a discounted line still pays at least what it costs to make
            assert x.cost_unit_minor is not None
            assert x.total - given >= x.quantity * x.cost_unit_minor
    assert sum(x.total for x in lines) - r.total_minor >= 0
