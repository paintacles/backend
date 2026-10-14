"""Decimal money helpers: exact conversion at the provider boundary."""

from decimal import Decimal

import pytest

from shared.money import to_major_decimal, to_minor_from_decimal


@pytest.mark.parametrize(
    ("minor", "expected"),
    [
        (0, "0.00"),
        (1, "0.01"),
        (99, "0.99"),
        (4900, "49.00"),
        (4999, "49.99"),
        (2**31 - 1, "21474836.47"),
    ],
)
def test_to_major_decimal_is_exact(minor, expected):
    assert str(to_major_decimal(minor, "USD")) == expected


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("49.00", 4900),
        (Decimal("19.99"), 1999),
        (5, 500),
        ("0", 0),
        (Decimal("0.01"), 1),
        ("49.9", 4990),
    ],
)
def test_to_minor_from_decimal(amount, expected):
    assert to_minor_from_decimal(amount, "USD") == expected


def test_round_trip_every_cent_boundary():
    for minor in (0, 1, 9, 10, 99, 100, 101, 1999, 19999, 123456789):
        assert to_minor_from_decimal(to_major_decimal(minor, "USD"), "USD") == minor


@pytest.mark.parametrize("bad", [1.5, True, Decimal("1.005"), Decimal("NaN"), Decimal("Infinity")])
def test_rejects_float_and_sub_cent(bad):
    with pytest.raises((TypeError, ValueError)):
        to_minor_from_decimal(bad, "USD")


def test_rejects_unknown_currency_and_non_int_minor():
    with pytest.raises(ValueError):
        to_major_decimal(100, "EUR")
    with pytest.raises(ValueError):
        to_minor_from_decimal("1.00", "NGN")
    with pytest.raises(TypeError):
        to_major_decimal(1.5, "USD")  # type: ignore[arg-type]
