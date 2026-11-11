"""Pricing engine: pure function, zero IO, deterministic by construction.

Same cart + address + catalog snapshot + availability → byte-identical
breakdown, regardless of entry point (storefront, admin, webhook replay).
Client-supplied totals are never an input — there is no parameter for them.

Money in minor units throughout. Tax/shipping tables are explicit config
defaults below, owned by finance; a jurisdiction table replaces them later
without changing this function's shape.
"""

from pydantic import BaseModel, Field

from core.config import free_shipping_at_usd_minor
from shared.fx import FxRate, convert_usd_minor

# --- Configurable tables (defaults; finance-owned) ---------------------------

# Shipping is not a table here: it is the provider's own price (a live quote, or its saved
# rates when the provider cannot be asked), resolved in domains/fulfillment/shipping.py and
# passed in. Free shipping is off unless FREE_SHIPPING_AT_USD_MINOR is set.

# Tax rate per destination country as a fraction (0.15 = 15%).
TAX_RATES: dict[str, float] = {
    "GH": 0.15,
    "NG": 0.075,
    "US": 0.0,
    "GB": 0.20,
    "DEFAULT": 0.0,
}

# Tie-break when providers are equivalent. Documented convention (symmetry
# breaking): alphabetical. Changing it re-routes ties — do so deliberately.
PREFERRED_PROVIDER = "printify"


class PriceLine(BaseModel):
    sku: str
    quantity: int
    unit_minor: int
    line_total_minor: int


class PriceBreakdown(BaseModel):
    lines: list[PriceLine]
    subtotal_minor: int
    discount_minor: int
    discount_reason: str | None
    shipping_minor: int
    shipping_rule: str
    tax_minor: int
    tax_rule: str
    total_minor: int
    provider: str
    provider_rationale: str
    currency: str = "USD"
    # The rate the amounts above were derived with (None for USD): an order explains its price.
    fx: dict | None = None
    # The promotion that produced `discount_minor`: {id, code, title, discount_by_sku}.
    promotion: dict | None = None
    # True when the cost floor held the discount back; the customer sees a fixed notice and
    # never the floor itself.
    discount_limited: bool = False
    # Internal only (stripped from customer views): where the shipping price came from.
    shipping_quote: dict | None = None


class PricedLine(BaseModel):
    """One cart line resolved against the catalog snapshot (server truth)."""

    sku: str
    # Carts keep their own 99 cap (CartItemAdd, CartLine, CartItemSet); an admin-created bulk
    # order may hold far more units on one line.
    quantity: int = Field(..., ge=1, le=10000)
    unit_minor: int = Field(..., ge=0)


def choose_provider(skus: list[str], availability: dict[str, dict[str, int]]) -> tuple[str, str]:
    """Pick the fulfilling provider. Deterministic; rationale is recorded."""
    covering = [
        provider
        for provider, levels in availability.items()
        if all(levels.get(sku, 0) > 0 for sku in skus)
    ]
    if len(covering) == 1:
        return covering[0], f"only {covering[0]} holds every line"
    if not covering:
        return PREFERRED_PROVIDER, "no provider holds stock — manual review required"
    totals = {p: sum(availability[p].get(s, 0) for s in skus) for p in covering}
    best = max(totals.values())
    winners = sorted(p for p in covering if totals[p] == best)
    if len(winners) == 1:
        return winners[0], f"best availability among {sorted(covering)}"
    if PREFERRED_PROVIDER in winners:
        return PREFERRED_PROVIDER, f"tie broken by convention ({PREFERRED_PROVIDER})"
    return winners[0], f"tie broken alphabetically among {winners}"


def price(
    lines: list[PricedLine],
    country: str,
    availability: dict[str, dict[str, int]],
    shipping_usd_minor: int,
    fx: FxRate | None = None,
    discount_minor: int = 0,
    discount_reason: str | None = None,
    shipping_rule: str = "provider quote",
    allow_free_shipping: bool = True,
) -> PriceBreakdown:
    """Lines and shipping arrive in USD; with `fx` every amount is converted by the single
    conversion function (unit prices first, so a line total is quantity times the displayed
    unit, then shipping), tax is computed on the converted taxable amount, and the total is
    the sum of the converted parts. The free-shipping threshold is compared in USD so
    rounding in another currency can never flip eligibility. `allow_free_shipping` is false for
    bulk orders: the store pays the provider's shipping on them, so they never ship free."""
    if discount_minor < 0 or shipping_usd_minor < 0:
        raise ValueError("discount_minor and shipping_usd_minor must be >= 0")
    ordered = sorted(lines, key=lambda line: line.sku)
    priced = [
        PriceLine(
            sku=line.sku,
            quantity=line.quantity,
            unit_minor=convert_usd_minor(line.unit_minor, fx),
            line_total_minor=line.quantity * convert_usd_minor(line.unit_minor, fx),
        )
        for line in ordered
    ]
    subtotal = sum(line.line_total_minor for line in priced)
    discount = min(discount_minor, subtotal)
    usd_subtotal = sum(line.quantity * line.unit_minor for line in ordered)
    usd_discount = discount if fx is None else 0

    threshold = free_shipping_at_usd_minor()
    if allow_free_shipping and threshold and usd_subtotal - usd_discount >= threshold:
        shipping, rule = 0, f"free at >= {threshold} USD minor units"
    else:
        shipping, rule = convert_usd_minor(shipping_usd_minor, fx), shipping_rule

    rate = TAX_RATES.get(country, TAX_RATES["DEFAULT"])
    taxable = subtotal - discount
    tax = round(taxable * rate)
    tax_rule = f"{country} {rate:.1%}" if country in TAX_RATES else f"DEFAULT {rate:.1%}"

    provider, rationale = choose_provider([line.sku for line in priced], availability)
    return PriceBreakdown(
        lines=priced,
        subtotal_minor=subtotal,
        discount_minor=discount,
        discount_reason=discount_reason,
        shipping_minor=shipping,
        shipping_rule=rule,
        tax_minor=tax,
        tax_rule=tax_rule,
        total_minor=subtotal - discount + shipping + tax,
        provider=provider,
        provider_rationale=rationale,
        currency=fx.currency if fx else "USD",
        fx=fx.snapshot() if fx else None,
    )
