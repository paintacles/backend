"""Money helpers. Amounts are integers in minor units, computed server-side.

`to_major`/`to_minor` are the legacy float helpers. Anything that crosses a
provider boundary (decimal major units on the wire) must use the Decimal
helpers below: floats can emit values like 19.989999.
"""

from decimal import ROUND_HALF_EVEN, Decimal

CURRENCY_SCALE = 100

# Minor-unit exponent per supported currency (USD: 100 cents per dollar).
CURRENCY_EXPONENT: dict[str, int] = {"USD": 2, "EUR": 2, "GBP": 2, "NGN": 2}


def to_minor(amount: float, scale: int = CURRENCY_SCALE) -> int:
    return round(amount * scale)


def to_major(minor: int, scale: int = CURRENCY_SCALE) -> float:
    return minor / scale


def _exponent(currency: str) -> int:
    try:
        return CURRENCY_EXPONENT[currency]
    except KeyError:
        raise ValueError(f"unsupported currency: {currency}") from None


def to_major_decimal(minor: int, currency: str) -> Decimal:
    """Integer minor units to an exact decimal in major units (4999 -> 49.99)."""
    if isinstance(minor, bool) or not isinstance(minor, int):
        raise TypeError("minor units must be an int")
    return Decimal(minor).scaleb(-_exponent(currency))


def to_minor_from_decimal(amount: Decimal | int | str, currency: str) -> int:
    """Provider decimal major units to integer minor units.

    Rejects floats (precision already lost) and amounts with more fractional
    digits than the currency allows, instead of silently rounding money.
    """
    if isinstance(amount, float | bool):
        raise TypeError("pass Decimal, int or str, never float")
    value = Decimal(str(amount)) if not isinstance(amount, Decimal) else amount
    if not value.is_finite():
        raise ValueError("amount must be finite")
    exponent = _exponent(currency)
    scaled = value.scaleb(exponent)
    if scaled != scaled.to_integral_value(rounding=ROUND_HALF_EVEN):
        raise ValueError(f"amount has more than {exponent} decimal places: {value}")
    return int(scaled)


_SYMBOL = {"USD": "$", "EUR": "\u20ac", "GBP": "\u00a3", "NGN": "\u20a6"}


def format_money(minor: int, currency: str) -> str:
    """Human display for receipts and emails: 4900 USD -> "$49.00"."""
    amount = to_major_decimal(minor, currency)
    sign = "-" if amount < 0 else ""
    body = f"{abs(amount):,.{_exponent(currency)}f}"
    symbol = _SYMBOL.get(currency)
    return f"{sign}{symbol}{body}" if symbol else f"{sign}{currency} {body}"
