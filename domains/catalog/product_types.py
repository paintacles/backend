"""What kind of thing a product is, and the option names the storefront filters on.

The supplier never says "this is a hoodie": a product only points at a blueprint, whose title
reads like "Unisex Heavy Blend Hooded Sweatshirt". The type is read from that title once per
sync, and the owner can override it when the words mislead (`products.product_type_source`).
"""

from __future__ import annotations

import re
from enum import StrEnum


class ProductType(StrEnum):
    HOODIES = "hoodies"
    SWEATSHIRTS = "sweatshirts"
    T_SHIRTS = "t_shirts"
    MUGS = "mugs"
    BLANKETS = "blankets"
    WALL_ART = "wall_art"
    ORNAMENTS = "ornaments"
    OTHER = "other"


class ProductTypeSource(StrEnum):
    AUTO = "auto"  # read from the blueprint title on every sync
    MANUAL = "manual"  # set by the owner; a sync never changes it


# First match wins, so the order carries meaning: a "Hooded Sweatshirt" is a hoodie, and
# a "Crewneck Sweatshirt" is not a tee even though both are tops.
_RULES: tuple[tuple[re.Pattern[str], ProductType], ...] = (
    (re.compile(r"\bhood"), ProductType.HOODIES),
    (re.compile(r"\bsweatshirt|\bcrew\s?neck"), ProductType.SWEATSHIRTS),
    (re.compile(r"\bt-?shirts?\b|\btees?\b"), ProductType.T_SHIRTS),
    (re.compile(r"\bmugs?\b|\btumblers?\b"), ProductType.MUGS),
    (re.compile(r"\bblankets?\b"), ProductType.BLANKETS),
    (re.compile(r"\bposters?\b|\bcanvas\b|\bprints?\b|\bframed\b"), ProductType.WALL_ART),
    (re.compile(r"\bornaments?\b"), ProductType.ORNAMENTS),
)


def classify_blueprint(title: str | None) -> ProductType | None:
    """The type a blueprint title describes; None when there is no title to read."""
    if not title or not title.strip():
        return None
    words = title.lower()
    for pattern, product_type in _RULES:
        if pattern.search(words):
            return product_type
    return ProductType.OTHER


# Each blank names the same option its own way: "Comfort Colors® Colors", "Colour", "Clothing
# sizes". Filters, facets and collection rules compare names exactly, so every name is stored
# and looked up in one spelling. The supplier's option `type` decides when it is given; the words
# decide otherwise (search links and collection rules carry only a name).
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
