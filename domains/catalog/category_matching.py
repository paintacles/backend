"""Which category a product belongs to, decided by words the owner picked.

The supplier never says "this is a mug": a product only points at a blueprint, whose title reads
like "Ceramic Mug 11oz", and carries tags. Those are the only clues, so they are what we read.
The product's own title is left out on purpose: it names the design ("Smug Cat Poster"), not the
blank it is printed on.

Matching is by whole word, never by letters, so there is no pattern to get wrong: `mug` is a word
in "Ceramic Mug 11oz" and "Mugs Set" but `smug` and `muggler` are different words. A word and its
plain plural (`s` or `es`) count as the same word. Each category owns a list of words; a product
belongs to the first category, in the owner's order, with a word among the product's clues, and
to the fallback category when none does.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from enum import StrEnum
from typing import Protocol

MAX_WORD_LENGTH = 32
MAX_WORDS_PER_CATEGORY = 60

# A run of letters and digits, optionally joined by hyphens ("T-shirt", "Garment-Dyed").
_CHUNK = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_APOSTROPHES = re.compile(r"['’ʼ]")
_NOT_WORD_CHARS = re.compile(r"[^a-z0-9]")


class CategorySource(StrEnum):
    AUTO = "auto"  # matched from the clues; kept current by sync and by the owner's word lists
    MANUAL = "manual"  # chosen by the owner for this product; nothing else changes it


class HasWords(Protocol):
    words: list
    exclude_words: list | None  # None on a category not saved yet: the same as none
    position: int
    is_fallback: bool


def _plain(text: str) -> str:
    """Lowercase, accents and apostrophes removed ("Café" -> "cafe", "Men's" -> "mens"). Canonical
    decomposition only: the compatibility one would turn ™ into the letters "tm"."""
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _APOSTROPHES.sub("", stripped.lower())


def tokenize(text: str | None) -> set[str]:
    """The words in some text. Symbols and punctuation separate words, and a hyphenated word is
    also kept whole without its hyphens, so "T-shirt" gives t, shirt and tshirt."""
    if not text:
        return set()
    words: set[str] = set()
    for chunk in _CHUNK.findall(_plain(text)):
        parts = chunk.split("-")
        words.update(parts)
        if len(parts) > 1:
            words.add("".join(parts))
    return words


def normalize_word(raw: object) -> str | None:
    """One word as it is stored: lowercase, no accents, hyphens and symbols dropped
    ("T-Shirt" -> "tshirt"). None when nothing is left, when it holds several words (a space
    would never match a single word of a title), or when it is too long."""
    if not isinstance(raw, str):
        return None
    text = _plain(raw.strip())
    if re.search(r"\s", text):
        return None
    word = _NOT_WORD_CHARS.sub("", text)
    return word if word and len(word) <= MAX_WORD_LENGTH else None


def word_matches(clue: str, word: str) -> bool:
    """The same word, or the same word with a plain plural on either side."""
    if clue == word:
        return True
    short, long = (clue, word) if len(clue) < len(word) else (word, clue)
    return long in (short + "s", short + "es")


def matched_words(clues: Iterable[str], words: Iterable[str]) -> list[str]:
    """The category words that appear among the clues, in the category's order."""
    found = list(clues)
    return [w for w in words if any(word_matches(c, w) for c in found)]


def metafield_clues(metafields: object) -> set[str]:
    """The words a product can be matched on, from its stored metafields: the supplier's
    blueprint title and the tags (the supplier's, and the owner's own)."""
    meta = metafields if isinstance(metafields, dict) else {}
    provider = meta.get("provider")
    title = provider.get("blueprint_title") if isinstance(provider, dict) else None
    clues = tokenize(title if isinstance(title, str) else None)
    for key in ("tags", "owner_tags"):
        tags = meta.get(key)
        if isinstance(tags, list):
            for tag in tags:
                clues |= tokenize(tag if isinstance(tag, str) else None)
    return clues


def product_clues(product) -> set[str]:
    """A product's clues. Reads only stored data, so it is the same at sync time and later."""
    return metafield_clues(product.metafields)


def vetoed_by(clues: Iterable[str], category: HasWords) -> list[str]:
    """The category's excluded words that appear among the clues. Any one of them keeps the
    product out of the category, whatever else of its words matched."""
    return matched_words(clues, category.exclude_words or [])


def classify[C: HasWords](clues: set[str], categories: Sequence[C]) -> C | None:
    """The first category (by position) with a word among the clues and none of its excluded
    words; None when nothing claims it, which the caller turns into the fallback. A product that
    an exclusion turns away from one category goes on to the next that matches. The fallback
    itself has no words."""
    if not clues:
        return None
    for category in sorted(categories, key=lambda c: c.position):
        if category.is_fallback:
            continue
        if matched_words(clues, category.words or []) and not vetoed_by(clues, category):
            return category
    return None
