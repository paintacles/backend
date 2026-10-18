"""Words a shopper may use for the same thing, so a search for one finds the others.

Each group lists terms that mean the same product. Searching any one of them also searches the
rest. Matching is whole word, case and accent insensitive; a term may be several words. Keep
groups tight: a loose group (a color with a style) makes results worse, not better.

This is configuration, not data: edit the groups below and deploy. tests/test_search_synonyms.py
rejects a term that appears in two groups (its meaning would be ambiguous) and any group of one.
"""

import unicodedata

GROUPS: tuple[tuple[str, ...], ...] = (
    ("tee", "t-shirt", "tshirt"),
    ("hoodie", "hooded sweatshirt", "pullover hoodie"),
    ("sweatshirt", "crewneck", "crew neck"),
    ("tank", "tank top", "singlet"),
    ("long sleeve", "longsleeve"),
    ("mug", "cup", "coffee mug"),
    ("tumbler", "travel mug"),
    ("tote", "tote bag", "shopping bag"),
    ("poster", "print", "wall art"),
    ("canvas", "canvas print"),
    ("sticker", "decal"),
    ("cap", "hat", "baseball cap"),
    ("beanie", "knit hat", "winter hat"),
    ("case", "phone case", "cover"),
    ("pillow", "cushion"),
    ("blanket", "throw"),
    ("notebook", "journal"),
    ("kids", "children", "youth", "toddler"),
    ("womens", "women", "ladies"),
    ("mens", "men", "gents"),
    ("gray", "grey"),
    ("tshirt dress", "shirt dress"),
)

MAX_PER_TERM = 4


def fold(text: str) -> str:
    """The form terms are compared in: lower case, accents removed, single spaces, no
    punctuation except hyphens and apostrophes inside words dissolved into spaces."""
    base = unicodedata.normalize("NFKD", text.casefold())
    base = "".join(ch for ch in base if not unicodedata.combining(ch))
    cleaned = "".join(ch if ch.isalnum() else " " for ch in base)
    return " ".join(cleaned.split())


def _index(groups) -> dict[str, tuple[str, ...]]:
    found: dict[str, tuple[str, ...]] = {}
    for group in groups:
        for term in group:
            found[fold(term)] = tuple(t for t in group if fold(t) != fold(term))
    return found


# folded term -> the other terms of its group, as written (the shopper-facing form)
INDEX = _index(GROUPS)
LONGEST = max(len(term.split()) for term in INDEX)


def alternatives(words: list[str]) -> list[str]:
    """Other terms for the folded words, [] when there are none."""
    return list(INDEX.get(" ".join(words), ()))[:MAX_PER_TERM]
