"""The arithmetic of recommendations: counters that fade, and the blend of evidence."""

import math
import uuid
from datetime import date, timedelta

import pytest

from domains.catalog import recommendation_math as m

D0 = date(2026, 1, 1)


def test_a_counter_halves_every_half_life():
    assert m.decay(8.0, D0, D0 + timedelta(days=90), 90) == pytest.approx(4.0)
    assert m.decay(8.0, D0, D0 + timedelta(days=180), 90) == pytest.approx(2.0)
    assert m.decay(8.0, D0, D0, 90) == 8.0


def test_a_counter_never_grows_backwards_in_time():
    assert m.decay(5.0, D0, D0 - timedelta(days=30), 90) == 5.0


def test_bump_adds_to_the_faded_value():
    weight, as_of = m.bump(4.0, D0, D0 + timedelta(days=90), 90)
    assert (weight, as_of) == (pytest.approx(3.0), D0 + timedelta(days=90))


def test_bump_on_the_same_day_just_adds():
    assert m.bump(2.0, D0, D0, 90) == (3.0, D0)


def test_the_order_events_arrive_in_does_not_change_the_result():
    early, late = D0, D0 + timedelta(days=45)
    forward = m.bump(*m.bump(0.0, early, early, 90), late, 90)
    backward = m.bump(*m.bump(0.0, late, late, 90), early, 90)
    assert forward[0] == pytest.approx(backward[0]) and forward[1] == backward[1] == late


def test_many_small_steps_equal_one_big_step():
    weight, as_of = 0.0, D0
    for day in range(0, 91, 7):
        weight, as_of = m.bump(weight, as_of, D0 + timedelta(days=day), 30)
    direct = sum(m.decay(1.0, D0 + timedelta(days=d), as_of, 30) for d in range(0, 91, 7))
    assert weight == pytest.approx(direct)


def test_add_events_moves_all_three_counters_to_the_same_day():
    start = m.Counters(orders=10.0, trend=10.0, views=10.0, as_of=D0)
    later = D0 + timedelta(days=7)
    out = m.add_events(start, later, orders=1.0, trend=1.0, views=0.0)
    assert out.as_of == later
    assert out.orders == pytest.approx(10 * 0.5 ** (7 / 90) + 1)
    assert out.trend == pytest.approx(5.0 + 1)  # one trend half-life
    assert out.views == pytest.approx(5.0)


def test_add_events_folds_an_older_event_in_at_its_faded_value():
    start = m.Counters(1.0, 1.0, 1.0, D0 + timedelta(days=7))
    out = m.add_events(start, D0, trend=1.0)
    assert out.as_of == D0 + timedelta(days=7)
    assert out.trend == pytest.approx(1.0 + 0.5)


def test_together_score_is_a_cosine_not_a_count():
    # a best seller (100 orders) bought with a niche product (4 orders) in 4 orders
    assert m.together_score(4, 100, 4) == pytest.approx(4 / 20)
    # two niche products bought together as often score much higher
    assert m.together_score(4, 4, 4) == 1.0
    assert m.together_score(2, 4, 9) == pytest.approx(2 / 6)


def test_together_score_is_bounded_and_safe():
    assert m.together_score(0, 5, 5) == 0.0
    assert m.together_score(3, 0, 5) == 0.0
    assert m.together_score(9, 1, 1) == 1.0
    assert not math.isnan(m.together_score(1, 1e-300, 1e-300))


def test_views_add_little_and_are_capped():
    assert m.trend_score(3.0, 0.0) == 3.0
    assert m.trend_score(0.0, 100.0) == pytest.approx(2.0)
    assert m.trend_score(0.0, 1e9) == pytest.approx(m.VIEW_WEIGHT * m.VIEW_CAP)


A, B, C, D, E = (uuid.UUID(int=i) for i in (1, 2, 3, 4, 5))


def test_blend_ranks_by_evidence_and_labels_the_stronger_source():
    ranked = m.blend(
        [A],
        together={A: [(B, 0.9, 7), (C, 0.1, 3)]},
        similar={A: [(C, 0.9), (D, 0.5)]},
        exclude=set(),
    )
    assert [c.product_id for c in ranked] == [B, C, D]
    assert ranked[0].source == "bought_together" and ranked[0].times == 7
    assert ranked[1].source == "similar"  # 0.4 * 0.9 beats 0.1
    assert ranked[2].source == "similar"


def test_blend_never_returns_a_seed_or_an_excluded_product():
    ranked = m.blend(
        [A, B],
        together={A: [(B, 1.0, 5), (C, 0.5, 4)], B: [(A, 1.0, 5), (D, 0.5, 4)]},
        similar={A: [(E, 1.0)]},
        exclude={D},
    )
    assert {c.product_id for c in ranked} == {C, E}


def test_blend_adds_evidence_across_seeds():
    ranked = m.blend(
        [A, B],
        together={A: [(C, 0.3, 3), (D, 0.5, 3)], B: [(C, 0.3, 4)]},
        similar={},
        exclude=set(),
    )
    assert [c.product_id for c in ranked] == [C, D]  # goes with both: 0.6 beats 0.5
    assert ranked[0].times == 7


def test_blend_is_deterministic_on_ties():
    forward = m.blend([A], {A: [(C, 0.5, 3), (B, 0.5, 3), (D, 0.5, 3)]}, {}, set())
    backward = m.blend([A], {A: [(D, 0.5, 3), (B, 0.5, 3), (C, 0.5, 3)]}, {}, set())
    assert [c.product_id for c in forward] == [c.product_id for c in backward] == [B, C, D]


def test_blend_of_nothing_is_nothing():
    assert m.blend([], {}, {}, set()) == []
    assert m.blend([A], {}, {}, set()) == []


# --- refund rate -----------------------------------------------------------------------


def test_refund_reasons_count_by_how_much_they_say_about_the_product():
    assert m.refund_weight("defect") == 1.0 and m.refund_weight("lost") == 1.0
    assert m.refund_weight("preference") == 0.5  # a change of mind says less
    assert m.refund_weight("cancel_pre_production") == 0.0  # nothing was made
    assert m.refund_weight("something_new") == 1.0  # unknown: count it rather than hide it


def test_a_refund_cancels_exactly_the_sale_it_refunds_however_long_after():
    sale_day = D0
    start = m.Counters(0.0, 0.0, 0.0, sale_day)
    sold = m.add_events(start, sale_day, orders=1.0, trend=1.0, units=3.0)
    for weeks in (0, 2, 9, 40):
        later = sale_day + timedelta(days=7 * weeks)
        # The refund is folded in long after, but dated by the sale.
        aged = m.add_events(sold, later, orders=0.0)  # bring the counters to `later`
        refunded = m.add_events(aged, sale_day, refunds=3.0)
        assert refunded.units == pytest.approx(refunded.refunds)


def test_refund_folds_are_order_independent():
    a = m.add_events(m.Counters(0, 0, 0, D0), D0, units=2.0)
    b = m.add_events(a, D0 + timedelta(days=30), units=1.0)
    one = m.add_events(b, D0, refunds=1.0)
    other = m.add_events(m.add_events(a, D0, refunds=1.0), D0 + timedelta(days=30), units=1.0)
    assert one.units == pytest.approx(other.units) and one.refunds == pytest.approx(other.refunds)


def test_the_rate_is_smoothed_toward_the_catalog_average():
    assert m.refund_rate(0, 0, 0.05) == pytest.approx(0.05)  # nothing known: the average
    one_in_two = m.refund_rate(2, 1, 0.05)
    assert one_in_two < 0.2  # a single refund on two sales is nowhere near condemnation
    assert m.refund_rate(1000, 500, 0.05) == pytest.approx(0.5, abs=0.01)  # evidence wins
    assert m.refund_rate(5, 99, 0.05) == 1.0  # never above 100%
    assert m.refund_rate(-3, -1, 0.1) == pytest.approx(0.1)  # bad input cannot go negative


def test_the_guard_needs_sales_a_high_rate_and_an_unusual_one():
    kwargs = {"min_units": 10, "min_rate": 0.15, "multiple": 3.0}
    assert m.is_held_back(30, 12, 0.03, **kwargs)  # sold, high, and 10x the average
    assert not m.is_held_back(5, 5, 0.03, **kwargs)  # every unit refunded, but only 5 sales
    assert not m.is_held_back(100, 10, 0.03, **kwargs)  # 10% is under the floor
    assert not m.is_held_back(100, 20, 0.15, **kwargs)  # 20%, but the whole shop is that bad
    assert m.is_held_back(30, 12, 0.0, **kwargs)  # no average yet: the floor decides
