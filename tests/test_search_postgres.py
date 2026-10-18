"""What only PostgreSQL gives search: stemming, accents, phrases, prefixes, typo tolerance,
ranking, and the indexes that keep it fast. Skipped on the default SQLite run."""

import os

import pytest
from sqlalchemy import text

from tests.search_support import P, product, titles, variant

pytestmark = pytest.mark.skipif(
    not os.environ.get("PAINT_TEST_DB_URL", "").startswith("postgresql"),
    reason="needs Postgres (full text and trigrams)",
)


async def test_words_are_stemmed(client, db):
    await product(db, "Logo Tee")
    await product(db, "Running Shoes")
    assert await titles(client, q="tees") == ["Logo Tee"]
    assert await titles(client, q="run shoe") == ["Running Shoes"]


async def test_accents_are_folded_both_ways(client, db):
    await product(db, "Café Mug")
    await product(db, "Plain Cup", description="Naïve design")
    assert await titles(client, q="cafe") == ["Café Mug"]
    assert await titles(client, q="CAFÉ") == ["Café Mug"]
    assert await titles(client, q="naive") == ["Plain Cup"]


async def test_phrases_exclusions_and_or(client, db):
    await product(db, "Blue Large Mug")
    await product(db, "Large Blue Poster")
    await product(db, "Red Mug")
    assert await titles(client, q='"large mug"') == ["Blue Large Mug"]
    assert sorted(await titles(client, q="blue -poster")) == ["Blue Large Mug"]
    assert sorted(await titles(client, q="poster or red")) == ["Large Blue Poster", "Red Mug"]


async def test_the_last_word_matches_as_a_prefix(client, db):
    await product(db, "Blue Hoodie")
    await product(db, "Red Hoodie")
    await product(db, "Blue Mug")
    assert sorted(await titles(client, q="hoo")) == ["Blue Hoodie", "Red Hoodie"]
    assert await titles(client, q="blue hoo") == ["Blue Hoodie"]
    # Only the last word is a prefix, so "hoo blue" matches nothing exactly; the forgiving
    # pass then finds the close match and says so.
    reply = (await client.get(f"{P}/search", params={"q": "hoo blue"})).json()
    assert reply["fuzzy"] is True and reply["items"][0]["title"] == "Blue Hoodie"


async def test_synonyms_find_each_other(client, db):
    await product(db, "Crewneck Classic")
    await product(db, "Logo T-Shirt")
    assert await titles(client, q="sweatshirt") == ["Crewneck Classic"]
    assert await titles(client, q="tee") == ["Logo T-Shirt"]
    assert await titles(client, q="tshirt") == ["Logo T-Shirt"]
    assert await titles(client, q="-tee crewneck") == ["Crewneck Classic"]
    # An exclusion means exactly the word typed: its synonyms are not excluded too.
    assert await titles(client, q="classic -sweatshirt") == ["Crewneck Classic"]
    assert await titles(client, q="classic -crewneck") == []


async def test_a_typo_finds_the_close_match_and_says_so(client, db):
    await product(db, "Blue Hoodie")
    await product(db, "Blue Mug")
    reply = (await client.get(f"{P}/search", params={"q": "hodie"})).json()
    assert [i["title"] for i in reply["items"]] == ["Blue Hoodie"]
    assert reply["fuzzy"] is True and reply["suggestion"] == "hoodie"
    reply = (await client.get(f"{P}/search", params={"q": "blue hodie"})).json()
    assert reply["items"][0]["title"] == "Blue Hoodie"
    assert reply["suggestion"] == "blue hoodie"


async def test_an_exact_match_is_not_fuzzy(client, db):
    await product(db, "Blue Hoodie")
    reply = (await client.get(f"{P}/search", params={"q": "hoodie"})).json()
    assert reply["fuzzy"] is False and reply["suggestion"] is None


async def test_gibberish_finds_nothing_even_when_forgiving(client, db):
    await product(db, "Blue Hoodie")
    reply = (await client.get(f"{P}/search", params={"q": "zzqqxx"})).json()
    assert reply["items"] == [] and reply["fuzzy"] is False


async def test_the_forgiving_pass_still_obeys_filters(client, db):
    await product(db, "Blue Hoodie", tags=["winter"])
    await product(db, "Red Hoodie", tags=["summer"])
    reply = (await client.get(f"{P}/search", params={"q": "hodie", "tag": "summer"})).json()
    assert [i["title"] for i in reply["items"]] == ["Red Hoodie"]


async def test_title_beats_tags_beats_description(client, db):
    await product(db, "Mountain Poster", description="a big sunset on it")
    await product(db, "Beach Print", tags=["sunset"])
    await product(db, "Sunset Mug")
    assert await titles(client, q="sunset") == ["Sunset Mug", "Beach Print", "Mountain Poster"]


async def test_exact_title_leads(client, db):
    await product(db, "Hoodie Deluxe Edition")
    await product(db, "Hoodie")
    await product(db, "Deluxe Hoodie")
    assert (await titles(client, q="hoodie"))[0] == "Hoodie"


async def test_a_buyable_product_leads_an_unbuyable_one_of_equal_text(client, db):
    await product(db, "Gone Mug", variants=[variant(2000, provider_available=False)])
    await product(db, "Here Mug")
    assert await titles(client, q="mug") == ["Here Mug", "Gone Mug"]


async def test_editing_a_product_updates_what_search_finds(client, db):
    made = await product(db, "Old Name", tags=["alpha"], description="first words")
    assert await titles(client, q="alpha") == ["Old Name"]
    made.title = "Brand New Name"
    made.metafields = {"tags": ["omega"]}
    made.description = "second words"
    await db.flush()
    assert await titles(client, q="alpha") == []
    assert await titles(client, q="omega") == ["Brand New Name"]
    assert await titles(client, q="second") == ["Brand New Name"]
    assert await titles(client, q="brand new") == ["Brand New Name"]


async def test_quotes_and_sql_in_the_query_are_just_text(client, db):
    await product(db, "Mug")
    for q in ["'; DROP TABLE products; --", "mug' OR '1'='1", "%", "\\", "mug:*&|!()"]:
        assert (await client.get(f"{P}/search", params={"q": q})).status_code == 200
    assert await titles(client, q="mug") == ["Mug"]


async def test_the_unaccent_wrapper_is_immutable_and_works(db):
    kind = await db.scalar(
        text("SELECT provolatile::text FROM pg_proc WHERE proname='immutable_unaccent'")
    )
    assert kind == "i"
    assert await db.scalar(text("SELECT immutable_unaccent('Café Ångström')")) == "Cafe Angstrom"


async def test_the_extensions_and_indexes_exist(db):
    names = set(await db.scalars(text("SELECT extname FROM pg_extension")))
    assert {"pg_trgm", "unaccent"} <= names
    indexes = set(
        await db.scalars(text("SELECT indexname FROM pg_indexes WHERE tablename = 'products'"))
    )
    assert {"ix_products_search_vector", "ix_products_search_text_trgm"} <= indexes


async def _plan(db, sql: str) -> str:
    await db.execute(text("SET LOCAL enable_seqscan = off"))
    rows = await db.execute(text(f"EXPLAIN {sql}"))
    return "\n".join(r[0] for r in rows)


async def test_full_text_uses_its_index(db):
    await product(db, "Mug")
    plan = await _plan(
        db,
        "SELECT id FROM products WHERE search_vector @@ websearch_to_tsquery('english', 'mug')",
    )
    assert "ix_products_search_vector" in plan


async def test_substring_and_typo_matches_use_the_trigram_index(db):
    await product(db, "Mug")
    like = await _plan(db, "SELECT id FROM products WHERE search_text LIKE '%mug%'")
    assert "ix_products_search_text_trgm" in like
    similar = await _plan(db, "SELECT id FROM products WHERE 'mug' <% search_text")
    assert "ix_products_search_text_trgm" in similar


async def test_the_forgiving_pass_still_honors_exclusions(client, db):
    await product(db, "Crewneck Classic")
    await product(db, "Blue Hoodie")
    # strict finds nothing for this typo'd query; the close match must still not be the
    # excluded product
    reply = (await client.get(f"{P}/search", params={"q": "hodie -crewneck"})).json()
    assert [i["title"] for i in reply["items"]] == ["Blue Hoodie"]
    only_exclusion = await titles(client, q="-crewneck")
    assert only_exclusion == ["Blue Hoodie"]
