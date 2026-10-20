"""One definition of "can this variant be shown / sold".

Storefront, cart, checkout and the publish gate all call these, so a variant a
customer can see is judged by the same rule that decides whether they can buy
it (principle: no split-brain across surfaces). Pure functions over a loaded
Variant: no IO, no HTTP.
"""

from datetime import UTC, datetime

from core.config import fx_max_age_hours
from domains.catalog.models import ProductStatus, Variant
from shared.fx import FxRate, convert_usd_minor


def is_listed(variant: Variant) -> bool:
    """Shown on the storefront: not retired by the provider, not hidden by us.
    Flags default to True so manually created variants (no sync attributes)
    are listed."""
    attrs = variant.attributes or {}
    return bool(attrs.get("provider_enabled", True)) and bool(attrs.get("listed", True))


def unavailable_reason(
    variant: Variant,
    product_status: ProductStatus | None = None,
    rate: FxRate | None = None,
    *,
    currency: str = "USD",
    now: datetime | None = None,
) -> str | None:
    """Why this variant cannot be bought right now, or None when it can.

    Reasons: not_active (product not live), not_listed, retired (provider stopped
    offering it), out_of_stock (provider reports it unavailable), not_priced (USD base
    price below 1, which would sell it free), currency_unavailable (a non-USD currency was
    asked for and its rate is missing or stale). One definition for every surface.
    """
    attrs = variant.attributes or {}
    if product_status is not None and product_status != ProductStatus.ACTIVE:
        return "not_active"
    if not bool(attrs.get("listed", True)):
        return "not_listed"
    if not bool(attrs.get("provider_enabled", True)):
        return "retired"
    if not bool(attrs.get("provider_available", True)):
        return "out_of_stock"
    if variant.price_minor < 1:
        return "not_priced"
    if currency != "USD" and (
        rate is None
        or rate.currency != currency
        or not rate.is_fresh(now or datetime.now(UTC), fx_max_age_hours())
    ):
        return "currency_unavailable"
    return None


def is_sellable(variant: Variant, rate: FxRate | None = None, *, currency: str = "USD") -> bool:
    """Purchasable now (product status is judged separately by the caller)."""
    return unavailable_reason(variant, None, rate, currency=currency) is None


def price_for(variant: Variant, rate: FxRate | None) -> int:
    """The variant's price in the rate's currency (USD when rate is None)."""
    return convert_usd_minor(variant.price_minor, rate)


def compare_at_for(variant: Variant, rate: FxRate | None) -> int | None:
    if variant.compare_at_minor is None:
        return None
    return convert_usd_minor(variant.compare_at_minor, rate)


def cost_minor(variant: Variant) -> int | None:
    """What the provider charges us to make and ship this variant, if known.
    Sync records it; manually created variants have none."""
    cost = (variant.attributes or {}).get("cost_minor")
    return cost if isinstance(cost, int) and not isinstance(cost, bool) and cost > 0 else None


def is_below_cost(variant: Variant) -> bool:
    """Retail at or under production cost: every sale loses money (zero margin
    still loses the payment fee). Unknown cost is not flagged: we cannot say."""
    cost = cost_minor(variant)
    return cost is not None and variant.price_minor <= cost
