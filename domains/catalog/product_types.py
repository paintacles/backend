"""The option names the storefront filters on.

Each blank names the same option its own way: "Comfort Colors® Colors", "Colour", "Clothing
sizes". Filters, facets and collection rules compare names exactly, so every name is stored
and looked up in one spelling. What kind of thing a product is lives in `category_matching`.
"""

import re

# The supplier's option `type` decides when it is given; the words decide otherwise (search links
# and collection rules carry only a name).
_COLOUR_WORD = re.compile(r"\bcolou?rs?\b", re.IGNORECASE)
_SIZE_WORD = re.compile(r"\bsizes?\b", re.IGNORECASE)


def canonical_option_name(name: str | None, kind: str | None = None) -> str:
    cleaned = (name or "").strip()
    kind = (kind or "").strip().lower()
    if kind == "color" or (kind != "size" and _COLOUR_WORD.search(cleaned)):
        return "Color"
    if kind == "size" or _SIZE_WORD.search(cleaned):
        return "Size"
    return cleaned
