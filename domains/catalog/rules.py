"""One definition of "can this variant be shown / sold".

Storefront, cart, checkout and the publish gate all call these, so a variant a
customer can see is judged by the same rule that decides whether they can buy
it (principle: no split-brain across surfaces). Pure functions over a loaded
Variant: no IO, no HTTP.
"""

from domains.catalog.models import Variant


def is_listed(variant: Variant) -> bool:
    """Shown on the storefront: not retired by the provider, not hidden by us.
    Flags default to True so manually created variants (no sync attributes)
    are listed."""
    attrs = variant.attributes or {}
    return bool(attrs.get("provider_enabled", True)) and bool(attrs.get("listed", True))


def is_sellable(variant: Variant) -> bool:
    """Purchasable now: listed, the provider reports it available, and priced
    above zero (a zero price would sell the print for free)."""
    attrs = variant.attributes or {}
    return (
        is_listed(variant)
        and bool(attrs.get("provider_available", True))
        and variant.price_minor >= 1
    )
