"""The pure parts of search: cleaning a query, synonym variants, prefix, and what may be logged."""

import pytest

from domains.catalog import search_query, search_synonyms


def test_normalize_cleans_and_bounds():
    assert search_query.normalize("  Blue \t\n Tee  ") == "Blue Tee"
    assert search_query.normalize("a\x00b\x07c") == "a b c"
    assert search_query.normalize("ﬁsh") == "fish"  # NFKC
    assert search_query.normalize(None) == ""
    assert len(search_query.normalize("x" * 500)) == search_query.MAX_QUERY_CHARS


def test_variants_swap_one_run_of_words_for_each_synonym():
    found = search_query.variants("blue tee")
    assert found[0] == "blue tee"
    assert "blue t-shirt" in found and "blue tshirt" in found
    assert all(v.startswith("blue ") for v in found)


def test_variants_match_multi_word_terms_and_accents():
    assert "blue hoodie" in search_query.variants("blue hooded sweatshirt")
    assert "grey cat" in search_query.variants("Gray cat")
    assert "tee" in search_query.variants("t shirt")


def test_variants_leave_operators_and_phrases_alone():
    assert search_query.variants("-tee") == ["-tee"]
    assert search_query.variants('"tee"') == ['"tee"']
    assert search_query.variants("mug or tee")[0] == "mug or tee"
    assert not any(
        v.startswith("mug or") and "or or" in v for v in search_query.variants("mug or tee")
    )


def test_variants_are_bounded():
    many = "tee mug cap tote poster pillow kids mens"
    assert len(search_query.variants(many)) <= search_query.MAX_VARIANTS


def test_prefix_split_takes_the_last_plain_word():
    assert search_query.prefix_split("blue hoo") == ("blue", "hoo")
    assert search_query.prefix_split("hoo") == ("", "hoo")
    assert search_query.prefix_split("blue h") is None  # one letter is not a prefix
    assert search_query.prefix_split('blue "hoodie"') is None
    assert search_query.prefix_split("blue -hoo") is None
    assert search_query.prefix_split("blue or") is None


@pytest.mark.parametrize(
    "text",
    [
        "me@example.com",
        "call 0803 123 4567",
        "08031234567",
        "https://evil.example",
        "www.example.com",
        "4242424242424242",
        "x",
        "",
        "   ",
        "one two three four five six seven eight nine",
        "a" * 80,
    ],
)
def test_terms_that_look_personal_or_are_not_product_searches_are_not_loggable(text):
    assert search_query.loggable_term(text) is None


def test_a_loggable_term_is_words_only_lower_case():
    assert search_query.loggable_term('  "Blue"  -Tee  ') == "blue tee"
    assert search_query.loggable_term("Café Mug") == "cafe mug"
    assert search_query.loggable_term("t-shirt 2024") == "t shirt 2024"


def test_synonym_groups_are_sound():
    seen: dict[str, int] = {}
    for number, group in enumerate(search_synonyms.GROUPS):
        assert len(group) >= 2, group
        folded = [search_synonyms.fold(t) for t in group]
        assert len(set(folded)) == len(folded), group
        for term in folded:
            assert term, group
            assert term not in seen, f"{term!r} is in two groups"
            seen[term] = number
    assert set(seen) == set(search_synonyms.INDEX)


def test_synonyms_look_up_by_folded_words():
    assert "t-shirt" in search_synonyms.alternatives(["tee"])
    assert search_synonyms.alternatives(["nothing", "like", "this"]) == []
    assert search_synonyms.fold("Café  T-Shirt!") == "cafe t shirt"


def test_positive_text_and_exclusions_split_the_query():
    assert search_query.positive_text('blue -tee "large mug" or red') == "blue large mug red"
    assert search_query.exclusions('blue -tee -"large mug" - red') == ["tee", "large mug"]
    assert search_query.positive_text("-tee") == ""
