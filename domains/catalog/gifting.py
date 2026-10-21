"""Which print providers this storefront may sell from.

Every product sold here must be able to carry a gift message, because gifting is what the
store is for. Printify offers gift messages per print provider (a "Gift messages" badge in its
catalog, which only the dashboard shows; the API has no field for it), so whoever sources a
product checks the badge there. This list is the safety net behind that check: a synced
product from any other provider cannot be published. A product with no Printify provider
(made by hand) is not affected.

To allow another provider, add its id here after confirming the badge in the Printify catalog.
The admin product view shows each product's `print_provider_id` for exactly that.
"""

# Printify Choice: every product it fulfils carries the gift message badge.
GIFT_PROVIDER_IDS: frozenset[int] = frozenset({99})


def print_provider_id(metafields: dict | None) -> int | None:
    provider = (metafields or {}).get("provider")
    value = provider.get("print_provider_id") if isinstance(provider, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def unsupported_reason(metafields: dict | None) -> str | None:
    """Why the product's print provider cannot be sold from, or None when it can."""
    provider_id = print_provider_id(metafields)
    if provider_id is None or provider_id in GIFT_PROVIDER_IDS:
        return None
    return (
        f"print provider {provider_id} is not cleared for gift messages "
        "(confirm the badge in the Printify catalog, then add it to GIFT_PROVIDER_IDS)"
    )
