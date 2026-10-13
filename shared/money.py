"""Money helpers. Amounts are integers in minor units, computed server-side."""

CURRENCY_SCALE = 100


def to_minor(amount: float, scale: int = CURRENCY_SCALE) -> int:
    return int(round(amount * scale))


def to_major(minor: int, scale: int = CURRENCY_SCALE) -> float:
    return minor / scale
