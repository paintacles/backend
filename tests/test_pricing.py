"""Pricing engine: determinism, math, rules, rationale, FX conversion."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from domains.orders.pricing import PricedLine, price
from shared.fx import FxRate, convert_usd_minor


def _lines():
    return [
        PricedLine(sku="MP-A2", quantity=2, unit_minor=2999),
        PricedLine(sku="MP-A3", quantity=1, unit_minor=1999),
    ]


def _avail():
    return {"printify": {"MP-A2": 50, "MP-A3": 3}, "printful": {"MP-A2": 7, "MP-A3": 0}}


def _rate(currency="EUR", per_usd="0.92", step=50):
    return FxRate(currency, Decimal(per_usd), step, datetime(2026, 10, 16, tzinfo=UTC))


def test_deterministic_regardless_of_line_order():
    a = price(_lines(), "GH", _avail(), 1500)
    assert a == price(list(reversed(_lines())), "GH", _avail(), 1500)


def test_math_and_rules():
    b = price(_lines(), "GH", _avail(), 1500)
    assert b.subtotal_minor == 7997
    assert (b.shipping_minor, b.tax_minor, b.total_minor) == (1500, 1200, 10697)
    assert b.provider == "printify" and b.currency == "USD" and b.fx is None


def test_tie_break():
    tie = price(
        _lines(),
        "GH",
        {"printify": {"MP-A2": 5, "MP-A3": 5}, "printful": {"MP-A2": 5, "MP-A3": 5}},
        0,
    )
    assert tie.provider == "printify" and "convention" in tie.provider_rationale


def test_free_shipping_is_off_unless_configured(monkeypatch):
    big = [PricedLine(sku="X", quantity=10, unit_minor=2999)]
    monkeypatch.delenv("FREE_SHIPPING_AT_USD_MINOR", raising=False)
    assert price(big, "US", {"printify": {"X": 9}}, 800).shipping_minor == 800
    monkeypatch.setenv("FREE_SHIPPING_AT_USD_MINOR", "20000")
    free = price(big, "US", {"printify": {"X": 9}}, 800)
    assert (free.shipping_minor, free.tax_minor) == (0, 0) and "free" in free.shipping_rule
    small = [PricedLine(sku="X", quantity=1, unit_minor=19999)]
    assert price(small, "US", {"printify": {"X": 9}}, 800).shipping_minor == 800  # just below


def test_discount_capped_at_subtotal():
    b = price(_lines(), "GH", _avail(), 1500, discount_minor=99999, discount_reason="goodwill")
    assert b.discount_minor == 7997 and b.total_minor == 1500


def test_negative_inputs_rejected():
    with pytest.raises(ValueError):
        price(_lines(), "GH", _avail(), -1)


def test_converted_breakdown_adds_up_and_freezes_the_rate():
    rate = _rate()
    b = price(_lines(), "GB", _avail(), 600, fx=rate)
    unit_a, unit_b = convert_usd_minor(2999, rate), convert_usd_minor(1999, rate)
    assert [line.unit_minor for line in b.lines] == [unit_a, unit_b]  # sorted by sku
    assert b.subtotal_minor == 2 * unit_a + unit_b
    assert b.lines[0].line_total_minor == 2 * unit_a  # displayed unit times quantity
    assert b.shipping_minor == convert_usd_minor(600, rate)
    assert b.tax_minor == round(b.subtotal_minor * 0.20)
    assert b.total_minor == b.subtotal_minor + b.shipping_minor + b.tax_minor
    assert b.currency == "EUR" and b.fx["per_usd"] == "0.92" and b.fx["round_step_minor"] == 50


def test_free_shipping_threshold_compares_usd_not_the_converted_amount(monkeypatch):
    monkeypatch.setenv("FREE_SHIPPING_AT_USD_MINOR", "5000")
    rate = _rate("NGN", "1500", 10000)
    below = price(
        [PricedLine(sku="X", quantity=1, unit_minor=4999)],
        "NG",
        {"printify": {"X": 1}},
        500,
        fx=rate,
    )
    at = price(
        [PricedLine(sku="X", quantity=1, unit_minor=5000)],
        "NG",
        {"printify": {"X": 1}},
        500,
        fx=rate,
    )
    assert below.shipping_minor > 0 and at.shipping_minor == 0


@pytest.mark.parametrize(
    ("usd", "currency", "per_usd", "step", "expected"),
    [
        (1999, "EUR", "0.92", 50, 1850),  # 1839.08 rounds up to the next 0.50
        (1999, "NGN", "1500", 10000, 3_000_000),  # 2,998,500 kobo up to the next 100 NGN
        (2500, "EUR", "0.92", 50, 2300),  # already on the step
        (0, "EUR", "0.92", 50, 0),
        (1, "GBP", "0.79", 1, 1),
    ],
)
def test_conversion_rounds_up_to_the_step(usd, currency, per_usd, step, expected):
    assert convert_usd_minor(usd, _rate(currency, per_usd, step)) == expected


def test_conversion_identity_and_guards():
    assert convert_usd_minor(1234, None) == 1234
    for bad in (-1, True, 1.5):
        with pytest.raises(ValueError):
            convert_usd_minor(bad, None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        convert_usd_minor(100, _rate(per_usd="0"))
    with pytest.raises(ValueError):
        convert_usd_minor(100, _rate(step=0))
