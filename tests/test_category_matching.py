"""How a product is matched to a category: whole words from the blueprint title and tags, never
letters, in the owner's order."""

import pytest

from domains.catalog.category_matching import (
    classify,
    matched_words,
    metafield_clues,
    normalize_word,
    tokenize,
    word_matches,
)
from domains.catalog.models import Category


def _cat(name, words, position, *, fallback=False, exclude=None):
    # exclude=None leaves the column unset, as on a category that is not saved yet.
    return Category(
        name=name, words=words, exclude_words=exclude, position=position, is_fallback=fallback
    )


# --- words ----------------------------------------------------------------------------------


def test_text_is_split_into_lowercase_words_without_symbols_or_accents():
    assert tokenize("Unisex Heavy Blend™ Hooded Sweatshirt") == {
        "unisex",
        "heavy",
        "blend",
        "hooded",
        "sweatshirt",
    }
    assert tokenize("Café Latte Mug 11oz") == {"cafe", "latte", "mug", "11oz"}
    assert tokenize("Men's Tee") == {"mens", "tee"}


def test_a_hyphenated_word_is_kept_whole_as_well_as_in_parts():
    assert tokenize("Garment-Dyed T-shirt") >= {
        "garment",
        "dyed",
        "garmentdyed",
        "t",
        "shirt",
        "tshirt",
    }


def test_nothing_gives_no_words():
    assert tokenize(None) == set() and tokenize("") == set() and tokenize("™ ®") == set()


@pytest.mark.parametrize(
    ("raw", "stored"),
    [("Mug", "mug"), ("  T-Shirt ", "tshirt"), ("Café", "cafe"), ("11OZ", "11oz")],
)
def test_a_word_is_stored_in_one_form(raw, stored):
    assert normalize_word(raw) == stored


@pytest.mark.parametrize("raw", ["", "   ", "™", "crew neck", "x" * 33, 7, None])
def test_what_is_not_one_word_is_refused(raw):
    assert normalize_word(raw) is None


# --- whole words ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("clue", "word", "expected"),
    [
        ("mug", "mug", True),
        ("mugs", "mug", True),
        ("mug", "mugs", True),
        ("box", "boxes", True),
        ("smug", "mug", False),
        ("muggler", "mug", False),
        ("mugshot", "mug", False),
        ("humus", "mug", False),
        ("tee", "te", False),
    ],
)
def test_a_word_matches_itself_and_its_plain_plural_only(clue, word, expected):
    assert word_matches(clue, word) is expected


def test_mug_catches_mug_and_mugs_but_not_smug_or_muggler():
    words = ["mug"]
    for title in ("Ceramic Mug 11oz", "Mugs Set", "Travel mug"):
        assert matched_words(tokenize(title), words) == ["mug"], title
    for title in ("Smug Cat Poster", "Muggler Cap", "Mugshot Frame"):
        assert matched_words(tokenize(title), words) == [], title


# --- clues ----------------------------------------------------------------------------------


def test_clues_come_from_the_blueprint_title_and_both_kinds_of_tags_only():
    meta = {
        "provider": {"blueprint_title": "Ceramic Mug 11oz"},
        "tags": ["Christmas"],
        "owner_tags": ["Gift Set"],
        "title": "Smug Cat Poster",  # not a clue: it names the design, not the blank
    }
    assert metafield_clues(meta) == {"ceramic", "mug", "11oz", "christmas", "gift", "set"}


def test_odd_stored_data_gives_no_clues_instead_of_an_error():
    assert metafield_clues(None) == set()
    assert metafield_clues({"provider": "x", "tags": "y", "owner_tags": [1, None]}) == set()


# --- choosing -------------------------------------------------------------------------------


def test_the_first_category_in_the_owners_order_wins():
    hoodies = _cat("Hoodies", ["hooded", "hoodie"], 0)
    sweatshirts = _cat("Sweatshirts", ["sweatshirt"], 1)
    clues = tokenize("Unisex Heavy Blend Hooded Sweatshirt")
    assert classify(clues, [sweatshirts, hoodies]) is hoodies
    reordered = _cat("Hoodies", ["hooded", "hoodie"], 5)
    assert classify(clues, [reordered, sweatshirts]) is sweatshirts


def test_nothing_matching_gives_none_and_the_fallback_is_never_chosen_here():
    mugs = _cat("Mugs", ["mug"], 0)
    others = _cat("Others", [], 1_000_000, fallback=True)
    assert classify(tokenize("Spiral Notebook"), [mugs, others]) is None
    assert classify(set(), [mugs, others]) is None
    # Even a stray word on the fallback is ignored: it holds the rest, it does not claim.
    sneaky = _cat("Others", ["notebook"], 1_000_000, fallback=True)
    assert classify(tokenize("Spiral Notebook"), [mugs, sneaky]) is None


def test_an_excluded_word_keeps_a_product_out_even_when_a_word_matches():
    wall = _cat("Wall Art", ["canvas", "poster"], 0, exclude=["tote", "bag"])
    bags = _cat("Bags", ["tote", "bag"], 1)
    assert classify(tokenize("Canvas Tote Bag"), [wall, bags]) is bags
    assert classify(tokenize("Canvas Poster"), [wall, bags]) is wall


def test_an_excluded_word_can_come_from_a_tag_and_wins_over_every_matching_word():
    wall = _cat("Wall Art", ["canvas", "poster"], 0, exclude=["tote"])
    clues = metafield_clues(
        {"provider": {"blueprint_title": "Canvas Poster"}, "owner_tags": ["Tote"]}
    )
    assert classify(clues, [wall]) is None


def test_excluded_words_match_whole_words_and_plain_plurals_like_the_others():
    wall = _cat("Wall Art", ["canvas"], 0, exclude=["bag"])
    assert classify(tokenize("Canvas Bags"), [wall]) is None  # plural of an excluded word
    assert classify(tokenize("Canvas Baggage"), [wall]) is wall  # a different word
    assert classify(tokenize("Canvas Print"), [wall]) is wall


def test_a_product_turned_away_goes_to_the_next_match_or_nowhere():
    wall = _cat("Wall Art", ["canvas"], 0, exclude=["tote"])
    decor = _cat("Home Decor", ["decor"], 1)
    clues = tokenize("Canvas Tote Decor")
    assert classify(clues, [wall, decor]) is decor
    assert classify(tokenize("Canvas Tote"), [wall, decor]) is None


def test_an_exclusion_on_one_category_does_not_touch_the_others():
    wall = _cat("Wall Art", ["canvas"], 0, exclude=["tote"])
    bags = _cat("Bags", ["canvas"], 1)
    assert classify(tokenize("Canvas Tote"), [wall, bags]) is bags


# The titles the old pattern table was tested with, so the owner's first categories (seeded
# with the words in the migration) place every one exactly where it was placed before.
SEEDED = [
    (_cat("Hoodies", ["hood", "hooded", "hoodie"], 0)),
    (_cat("Sweatshirts", ["sweatshirt", "crewneck"], 1)),
    (_cat("T-Shirts", ["tshirt", "tee"], 2)),
    (_cat("Mugs", ["mug", "tumbler"], 3)),
    (_cat("Blankets", ["blanket"], 4)),
    (_cat("Wall Art", ["poster", "canvas", "print", "framed"], 5)),
    (_cat("Ornaments", ["ornament"], 6)),
]


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Unisex Heavy Blend™ Hooded Sweatshirt", "Hoodies"),
        ("Unisex Heavy Blend™ Crewneck Sweatshirt", "Sweatshirts"),
        ("Unisex Garment-Dyed T-shirt", "T-Shirts"),
        ("Kids Heavy Cotton™ Tee", "T-Shirts"),
        ("Ceramic Mug 11oz", "Mugs"),
        ("Stainless Steel Tumbler", "Mugs"),
        ("Velveteen Plush Blanket", "Blankets"),
        ("Matte Vertical Posters", "Wall Art"),
        ("Canvas Gallery Wraps", "Wall Art"),
        ("Ceramic Ornaments", "Ornaments"),
        ("Spiral Notebook", None),
        ("Smug Cat Notebook", None),
    ],
)
def test_the_seeded_categories_place_the_titles_the_old_patterns_did(title, expected):
    found = classify(tokenize(title), SEEDED)
    assert (found.name if found else None) == expected
