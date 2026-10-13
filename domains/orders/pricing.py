"""Pricing engine: pure function, zero IO, deterministic by construction.

Same cart + address + catalog snapshot + availability → byte-identical
breakdown, regardless of entry point (storefront, admin, webhook replay).
Client-supplied totals are never an input — there is no parameter for them.

Money in minor units throughout. Tax/shipping tables are explicit config
defaults below, owned by finance; a jurisdiction table replaces them later
without changing this function's shape.
"""

from pydantic import BaseModel, Field

# --- Configurable tables (defaults; finance-owned) ---------------------------

# Flat shipping fee per destination country (minor units). "DEFAULT" catches
# every country not listed. Free shipping at or above FREE_SHIPPING_AT.
SHIPPING_FEES: dict[str, int] = {
    "GH": 1500,
    "NG": 1700,
    "US": 800,
    "GB": 900,
    "DEFAULT": 2500,
}
FREE_SHIPPING_AT = 20_000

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


class PricedLine(BaseModel):
    """One cart line resolved against the catalog snapshot (server truth)."""

    sku: str
    quantity: int = Field(..., ge=1, le=99)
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
    discount_minor: int = 0,
    discount_reason: str | None = None,
) -> PriceBreakdown:
    if discount_minor < 0:
        raise ValueError("discount_minor must be >= 0")
    priced = [
        PriceLine(
            sku=line.sku,
            quantity=line.quantity,
            unit_minor=line.unit_minor,
            line_total_minor=line.quantity * line.unit_minor,
        )
        for line in sorted(lines, key=lambda line: line.sku)
    ]
    subtotal = sum(line.line_total_minor for line in priced)
    discount = min(discount_minor, subtotal)

    if subtotal - discount >= FREE_SHIPPING_AT:
        shipping, shipping_rule = 0, f"free at >= {FREE_SHIPPING_AT}"
    else:
        shipping = SHIPPING_FEES.get(country, SHIPPING_FEES["DEFAULT"])
        shipping_rule = f"flat {country}" if country in SHIPPING_FEES else "flat DEFAULT"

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
        shipping_rule=shipping_rule,
        tax_minor=tax,
        tax_rule=tax_rule,
        total_minor=subtotal - discount + shipping + tax,
        provider=provider,
        provider_rationale=rationale,
    )
