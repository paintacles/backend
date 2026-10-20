"""Product search over HTTP. Runs on SQLite (a plain every-word match) and on Postgres (full
text); everything here must hold on both. Stemming, typos, ranking and the indexes are in
test_search_postgres.py."""

import pytest
from sqlalchemy import select

from domains.catalog.models import ProductStatus, SearchTerm
from tests.search_support import P, product, rate, titles, variant


async def test_search_finds_words_in_title_description_and_tags(client, db):
    await product(db, "Sunset Poster")
    await product(db, "Plain Mug", description="Shows a sunset over the sea")
    await product(db, "Mountain Print", tags=["Sunset", "wall"])
    await product(db, "Winter Parka")
    found = await titles(client, q="sunset")
    assert sorted(found) == ["Mountain Print", "Plain Mug", "Sunset Poster"]


async def test_every_word_must_match(client, db):
    await product(db, "Blue Mug")
    await product(db, "Blue Poster")
    assert await titles(client, q="blue mug") == ["Blue Mug"]


async def test_the_public_sees_only_live_products(client, db):
    await product(db, "Live Mug")
    await product(db, "Draft Mug", status=ProductStatus.DRAFT)
    await product(db, "Old Mug", status=ProductStatus.ARCHIVED)
    assert await titles(client, q="mug") == ["Live Mug"]
    reply = await client.get(f"{P}/search", params={"q": "mug"})
    assert reply.json()["total"] == 1


async def test_the_status_filter_is_admin_only(client, db, admin_headers):
    await product(db, "Live Mug")
    await product(db, "Draft Mug", status=ProductStatus.DRAFT)
    refused = await client.get(f"{P}/search", params={"q": "mug", "status": "draft"})
    assert refused.status_code == 403
    mine = await client.get(
        f"{P}/search", params={"q": "mug", "status": "draft"}, headers=admin_headers
    )
    assert [i["title"] for i in mine.json()["items"]] == ["Draft Mug"]
    everything = await client.get(f"{P}/search", params={"q": "mug"}, headers=admin_headers)
    assert everything.json()["total"] == 2


async def test_synonyms_are_searched_together(client, db):
    await product(db, "Logo T-Shirt")
    await product(db, "Logo Mug")
    assert await titles(client, q="tee") == ["Logo T-Shirt"]


async def test_no_query_lists_newest_first(client, db):
    await product(db, "Older", age_days=9)
    await product(db, "Newer", age_days=1)
    assert await titles(client) == ["Newer", "Older"]


async def test_filters_narrow_the_matches(client, db):
    await product(db, "Red Tee", tags=["summer"], variants=[variant(1500, options={"Size": "M"})])
    await product(
        db,
        "Blue Tee",
        tags=["winter"],
        variants=[variant(4000, compare_at=5000, options={"Size": "L"})],
    )
    await product(
        db, "Gone Tee", tags=["summer"], variants=[variant(2500, provider_available=False)]
    )
    assert sorted(await titles(client, q="tee", tag="summer")) == ["Gone Tee", "Red Tee"]
    assert await titles(client, q="tee", option="Size:L") == ["Blue Tee"]
    assert await titles(client, q="tee", min_price=3000) == ["Blue Tee"]
    assert await titles(client, q="tee", max_price=2000) == ["Red Tee"]
    assert await titles(client, q="tee", on_sale="true") == ["Blue Tee"]
    assert sorted(await titles(client, q="tee", available="true")) == ["Blue Tee", "Red Tee"]
    assert await titles(client, q="tee", available="false") == ["Gone Tee"]
    assert await titles(client, q="tee", tag="summer", available="true") == ["Red Tee"]


async def test_sorting(client, db):
    await product(db, "Cheap Mug", variants=[variant(1000)], age_days=3)
    await product(db, "Dear Mug", variants=[variant(9000)], age_days=2)
    await product(db, "Mid Mug", variants=[variant(5000)], age_days=1)
    await product(db, "Unbuyable Mug", variants=[variant(100, listed=False)], age_days=0)
    assert await titles(client, q="mug", sort="price_asc") == [
        "Cheap Mug",
        "Mid Mug",
        "Dear Mug",
        "Unbuyable Mug",  # no buyable price sorts last, both ways
    ]
    assert await titles(client, q="mug", sort="price_desc") == [
        "Dear Mug",
        "Mid Mug",
        "Cheap Mug",
        "Unbuyable Mug",
    ]
    assert await titles(client, q="mug", sort="newest") == [
        "Unbuyable Mug",
        "Mid Mug",
        "Dear Mug",
        "Cheap Mug",
    ]


async def test_pages_and_totals(client, db):
    for n in range(5):
        await product(db, f"Mug {n}", age_days=n)
    first = (await client.get(f"{P}/search", params={"q": "mug", "page_size": 2})).json()
    assert (first["total"], first["pages"], len(first["items"])) == (5, 3, 2)
    last = (await client.get(f"{P}/search", params={"q": "mug", "page_size": 2, "page": 3})).json()
    assert [i["title"] for i in last["items"]] == ["Mug 4"]
    beyond = (
        await client.get(f"{P}/search", params={"q": "mug", "page_size": 2, "page": 9})
    ).json()
    assert beyond["items"] == [] and beyond["total"] == 5


async def test_like_wildcards_in_the_query_are_literal(client, db):
    await product(db, "100% Cotton")
    await product(db, "Plain Cotton")
    assert await titles(client, q="100%") == ["100% Cotton"]
    assert await titles(client, q="_") == []


@pytest.mark.parametrize(
    "params",
    [
        {"tag": ["a"] * 5},
        {"option": ["Size:S"] * 4},
        {"option": "nocolon"},
        {"option": ":L"},
        {"tag": "   "},
        {"min_price": 500, "max_price": 100},
    ],
)
async def test_bad_filters_are_refused(client, params):
    reply = await client.get(f"{P}/search", params=params)
    assert reply.status_code == 422
    assert reply.json()["error"]["code"] == "invalid_search_filter"


async def test_bad_parameters_are_refused(client):
    assert (await client.get(f"{P}/search", params={"sort": "luck"})).status_code == 422
    assert (await client.get(f"{P}/search", params={"q": "x" * 201})).status_code == 422
    assert (await client.get(f"{P}/search", params={"min_price": -1})).status_code == 422
    assert (await client.get(f"{P}/search", params={"currency": "XXX"})).status_code == 422


async def test_an_overlong_query_is_cut_not_refused(client, db):
    await product(db, "Mug")
    assert (await client.get(f"{P}/search", params={"q": "mug " + "z" * 150})).status_code == 200


async def test_query_syntax_never_errors(client, db):
    await product(db, "Mug")
    for q in ['"', "-", "- -", "'", "\\", "(", ")", ":*", "a:b", "!!", "&|", '"mug', "or", "OR OR"]:
        reply = await client.get(f"{P}/search", params={"q": q})
        assert reply.status_code == 200, q


async def test_the_storefront_view_hides_provider_fields(client, db):
    await product(db, "Mug")
    item = (await client.get(f"{P}/search", params={"q": "mug"})).json()["items"][0]
    assert "provider" not in item.get("metafields", {})
    assert item["variants"][0]["price_minor"] == 2000


# --- facets -----------------------------------------------------------------------------


async def test_facets_count_what_matched_not_just_the_page(client, db):
    await product(
        db, "Tee A", tags=["Summer", " new "], variants=[variant(1000, options={"Size": "M"})]
    )
    await product(
        db,
        "Tee B",
        tags=["summer"],
        variants=[variant(3000, compare_at=4000, options={"Size": "m", "Color": "Red"})],
    )
    await product(db, "Tee C", variants=[variant(2000, provider_available=False)])
    await product(db, "Mug D")
    reply = await client.get(f"{P}/search", params={"q": "tee", "facets": "true", "page_size": 1})
    facets = reply.json()["facets"]
    assert facets["total"] == 3
    assert {t["value"]: t["count"] for t in facets["tags"]} == {"summer": 2, "new": 1}
    sizes = facets["options"]["Size"]
    assert sizes == [{"value": sizes[0]["value"], "count": 2}]  # M and m are one value
    assert facets["options"]["Color"] == [{"value": "Red", "count": 1}]
    assert facets["price_minor"] == {"min": 1000, "max": 3000}
    assert facets["on_sale"] == 1
    assert facets["available"] == 2


async def test_facets_are_left_out_unless_asked_for(client, db):
    await product(db, "Mug")
    assert (await client.get(f"{P}/search", params={"q": "mug"})).json()["facets"] is None


async def test_facets_of_nothing(client, db):
    facets = (await client.get(f"{P}/search", params={"q": "nothing", "facets": "true"})).json()[
        "facets"
    ]
    assert facets["total"] == 0 and facets["tags"] == [] and facets["options"] == {}
    assert facets["price_minor"] == {"min": None, "max": None}


async def test_tags_that_are_not_lists_do_not_break_facets(client, db):
    await product(db, "Odd Mug", tags="summer")
    await product(db, "Odd Mug Two", tags=[1, None, "ok"])
    facets = (await client.get(f"{P}/search", params={"q": "mug", "facets": "true"})).json()[
        "facets"
    ]
    assert {t["value"] for t in facets["tags"]} <= {"1", "ok"}


# --- currency ---------------------------------------------------------------------------


async def test_price_filters_use_the_display_currency(client, db):
    await rate(db, "NGN", per_usd="1500")
    await product(db, "Cheap Mug", variants=[variant(1000)])  # $10.00 -> 15000 shown
    await product(db, "Dear Mug", variants=[variant(2000)])  # $20.00 -> 30000 shown
    shown = {
        i["title"]: i["variants"][0]["price_minor"]
        for i in (await client.get(f"{P}/search", params={"q": "mug", "currency": "NGN"})).json()[
            "items"
        ]
    }
    assert shown == {"Cheap Mug": 1_500_000, "Dear Mug": 3_000_000}  # kobo
    inside = await titles(client, q="mug", currency="NGN", min_price=1_500_000, max_price=2_999_999)
    assert inside == ["Cheap Mug"]
    assert (
        await titles(client, q="mug", currency="NGN", min_price=1_500_001, max_price=2_999_999)
        == []
    )
    assert sorted(await titles(client, q="mug", currency="NGN", max_price=3_000_000)) == [
        "Cheap Mug",
        "Dear Mug",
    ]
    assert await titles(client, q="mug", currency="NGN", min_price=3_000_000) == ["Dear Mug"]
    assert await titles(client, q="mug", currency="NGN", min_price=2_000_000_000) == []


async def test_a_bound_matches_exactly_the_products_whose_shown_price_is_inside(client, db):
    await rate(db, "NGN", per_usd="1537.33", step=50)
    prices = [199, 200, 333, 999, 1001, 1234]
    for cents in prices:
        await product(db, f"Mug {cents}", variants=[variant(cents)])
    shown = {
        i["title"]: i["variants"][0]["price_minor"]
        for i in (
            await client.get(f"{P}/search", params={"q": "mug", "currency": "NGN", "page_size": 50})
        ).json()["items"]
    }
    edges = sorted(shown.values())
    spans = [
        (0, edges[0] - 1),
        (edges[0], edges[0]),
        (edges[1], edges[3]),
        (edges[2] + 1, edges[4]),
        (edges[-1], 10**9),
    ]
    for low, high in spans:
        got = set(
            await titles(
                client, q="mug", currency="NGN", min_price=low, max_price=high, page_size=50
            )
        )
        want = {t for t, p in shown.items() if low <= p <= high}
        assert got == want, (low, high)


async def test_a_currency_without_a_fresh_rate_prices_and_sells_nothing(client, db):
    await product(db, "Mug")
    unpriced = await client.get(
        f"{P}/search", params={"q": "mug", "currency": "NGN", "min_price": 1}
    )
    assert unpriced.status_code == 422
    assert unpriced.json()["error"]["code"] == "currency_unavailable"
    nothing = (
        await client.get(
            f"{P}/search",
            params={"q": "mug", "currency": "NGN", "available": "true", "facets": "true"},
        )
    ).json()
    assert nothing["items"] == [] and nothing["facets"]["available"] == 0
    stale = await rate(db, "NGN", age_hours=24 * 30)
    assert stale is None
    still = await client.get(f"{P}/search", params={"q": "mug", "currency": "NGN", "min_price": 1})
    assert still.status_code == 422
    listed = (await client.get(f"{P}/search", params={"q": "mug", "currency": "NGN"})).json()
    assert listed["total"] == 1
    assert listed["items"][0]["variants"][0]["available"] is False


# --- suggestions ------------------------------------------------------------------------


async def test_suggest_returns_live_products_best_first(client, db):
    await product(db, "Hoodie Classic")
    await product(db, "Blue Hoodie")
    await product(db, "Hoodie")
    await product(db, "Draft Hoodie", status=ProductStatus.DRAFT)
    await product(db, "Winter Parka")
    reply = await client.get(f"{P}/suggest", params={"q": "hood"})
    assert reply.status_code == 200
    assert [p["title"] for p in reply.json()["products"]] == [
        "Hoodie",
        "Hoodie Classic",
        "Blue Hoodie",
    ]


async def test_suggest_needs_two_characters_and_remembers_nothing(client, db):
    await product(db, "Hoodie")
    assert (await client.get(f"{P}/suggest", params={"q": "h"})).json()["products"] == []
    assert (await client.get(f"{P}/suggest")).json()["products"] == []
    await client.get(f"{P}/suggest", params={"q": "hoodie"})
    assert (await db.execute(select(SearchTerm))).first() is None


async def test_suggest_offers_popular_searches_only(client, db):
    from domains.catalog import search_repository

    for _ in range(search_repository.SUGGEST_MIN_SEARCHES):
        await search_repository.record_term(db, "hoodie sale", found_nothing=False)
    for _ in range(search_repository.SUGGEST_MIN_SEARCHES - 1):
        await search_repository.record_term(db, "hoodie rare", found_nothing=False)
    for _ in range(10):
        await search_repository.record_term(db, "hoodie nothing", found_nothing=True)
    reply = await client.get(f"{P}/suggest", params={"q": "hood"})
    assert reply.json()["queries"] == ["hoodie sale"]
