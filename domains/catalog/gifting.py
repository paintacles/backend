"""Which products can carry a gift message, and the hidden tag that marks them.

Printify exposes no gift field through its API: support is a per print provider badge in its
dashboard. So the list lives here, in code. A product can take a gift message when its print
provider is in GIFT_PROVIDER_IDS, unless an admin has overridden it for that product
(`gift_override` in the metafields: true forces it on, false forces it off, absent follows the
provider). To add a provider the sync missed, add its id below; the admin product view shows
each product's `print_provider_id` for exactly that.

The answer is also stored as GIFT_TAG in `metafields.tags`, so collections and searches can
match it in SQL. The tag is a fixed number nobody types, shown nowhere to shoppers (facets
skip it) and matched by the `gift` collection rule, so admins never handle it directly. Every
write that can change the answer goes through apply_tag, which is the only thing that adds or
removes it.
"""

# Printify Choice (id 99) is the provider Printify lists as compatible with gift messages.
# Confirm any other against the "Gift messages" badge in the Printify catalog before adding it.
GIFT_PROVIDER_IDS: frozenset[int] = frozenset({99})

GIFT_TAG = "39543402"


def print_provider_id(metafields: dict | None) -> int | None:
    provider = (metafields or {}).get("provider")
    value = provider.get("print_provider_id") if isinstance(provider, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def override(metafields: dict | None) -> bool | None:
    value = (metafields or {}).get("gift_override")
    return value if isinstance(value, bool) else None


def is_available(metafields: dict | None) -> bool:
    forced = override(metafields)
    if forced is not None:
        return forced
    return print_provider_id(metafields) in GIFT_PROVIDER_IDS


def apply_tag(metafields: dict) -> dict:
    """The metafields with GIFT_TAG present exactly when the product can take a gift message.

    Any copy of the tag already in `tags` is dropped first, so a hand-edited or synced list
    cannot leave it on the wrong product. A product with no tags and no gift support keeps no
    `tags` key at all.
    """
    raw = metafields.get("tags")
    tags = [t for t in raw if str(t).strip() != GIFT_TAG] if isinstance(raw, list) else []
    if is_available(metafields):
        tags.append(GIFT_TAG)
    out = dict(metafields)
    if tags or isinstance(raw, list):
        out["tags"] = tags
    return out
