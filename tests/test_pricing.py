"""Pricing engine: determinism, math, rules, rationale."""

from domains.orders.pricing import PricedLine, price


def _lines():
    return [
        PricedLine(sku="MP-A2", quantity=2, unit_minor=2999),
        PricedLine(sku="MP-A3", quantity=1, unit_minor=1999),
    ]


def _avail():
    return {"printify": {"MP-A2": 50, "MP-A3": 3}, "printful": {"MP-A2": 7, "MP-A3": 0}}


def test_deterministic_regardless_of_line_order():
    assert price(_lines(), "GH", _avail()) == price(list(reversed(_lines())), "GH", _avail())


def test_math_and_rules():
    b = price(_lines(), "GH", _avail())
    assert b.subtotal_minor == 7997
    assert (b.shipping_minor, b.tax_minor, b.total_minor) == (1500, 1200, 10697)
    assert b.provider == "printify"


def test_free_shipping_and_tie_break():
    big = price([PricedLine(sku="X", quantity=10, unit_minor=2999)], "US", {"printify": {"X": 9}})
    assert (big.shipping_minor, big.tax_minor) == (0, 0)
    tie = price(
        _lines(), "GH", {"printify": {"MP-A2": 5, "MP-A3": 5}, "printful": {"MP-A2": 5, "MP-A3": 5}}
    )
    assert tie.provider == "printify" and "convention" in tie.provider_rationale


def test_discount_capped_at_subtotal():
    b = price(_lines(), "GH", _avail(), discount_minor=99999, discount_reason="goodwill")
    assert b.discount_minor == 7997 and b.total_minor == 1500
