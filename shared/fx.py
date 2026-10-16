"""Currency conversion for derived prices: pure, Decimal-only, one function.

Catalog prices and provider costs are USD. Another currency's price is the USD price
times an admin-set rate, rounded UP to a multiple of the currency's step (so conversion
never loses a cent to rounding and a displayed price times quantity is always the line
total). Storefront, cart, quote, checkout and shipping all call convert_usd_minor and
nothing else, so a price cannot differ between surfaces (principles 3 and 7).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal

from shared.money import CURRENCY_EXPONENT

_USD_EXPONENT = CURRENCY_EXPONENT["USD"]


@dataclass(frozen=True)
class FxRate:
    currency: str
    per_usd: Decimal
    round_step_minor: int
    set_at: datetime

    def is_fresh(self, now: datetime, max_age_hours: int) -> bool:
        set_at = self.set_at if self.set_at.tzinfo else self.set_at.replace(tzinfo=UTC)
        return now - set_at <= timedelta(hours=max_age_hours)

    def snapshot(self) -> dict:
        """What an order freezes about the rate it was priced with."""
        return {
            "currency": self.currency,
            "per_usd": str(self.per_usd),
            "round_step_minor": self.round_step_minor,
            "set_at": self.set_at.isoformat(),
        }


def convert_usd_minor(usd_minor: int, rate: FxRate | None) -> int:
    """USD minor units to the rate's currency, rounded up to its step. None means USD."""
    if isinstance(usd_minor, bool) or not isinstance(usd_minor, int) or usd_minor < 0:
        raise ValueError("usd_minor must be a non-negative int")
    if rate is None:
        return usd_minor
    if rate.per_usd <= 0:
        raise ValueError("rate must be positive")
    if rate.round_step_minor < 1:
        raise ValueError("rounding step must be at least 1")
    exponent = CURRENCY_EXPONENT[rate.currency]
    exact = Decimal(usd_minor) * rate.per_usd * Decimal(10) ** (exponent - _USD_EXPONENT)
    step = Decimal(rate.round_step_minor)
    return int((exact / step).to_integral_value(rounding=ROUND_CEILING) * step)
