"""What search remembers: a count per day per term, nothing about who searched, nothing that
looks personal, kept only for the retention window."""

from datetime import timedelta

from sqlalchemy import func, select

from domains.catalog import search_repository, search_service
from domains.catalog.models import SearchTerm
from domains.catalog.search_repository import Hits, SearchFilters
from tests.search_support import P, product, variant


async def terms(db) -> dict[str, tuple[int, int]]:
    rows = await db.execute(select(SearchTerm.term, SearchTerm.searches, SearchTerm.zero_results))
    return {t: (s, z) for t, s, z in rows}


async def outcomes(db) -> dict[str, tuple[int, int, int, int]]:
    """Per term: searches, found nothing, only close matches, sold out."""
    rows = await db.execute(
        select(
            SearchTerm.term,
            SearchTerm.searches,
            SearchTerm.zero_results,
            SearchTerm.near_misses,
            SearchTerm.unavailable,
        )
    )
    return {t: (s, z, n, u) for t, s, z, n, u in rows}


async def test_a_search_is_counted_by_day_and_term(client, db):
    await product(db, "Blue Mug")
    for _ in range(3):
        await client.get(f"{P}/search", params={"q": "Blue  MUG"})
    await client.get(f"{P}/search", params={"q": "nothing like it"})
    assert await terms(db) == {"blue mug": (3, 0), "nothing like it": (1, 1)}
    row = (await db.execute(select(SearchTerm).where(SearchTerm.term == "blue mug"))).scalar_one()
    assert row.day == search_repository.today()


async def test_the_stored_row_holds_no_one(db):
    columns = {c.name for c in SearchTerm.__table__.columns}
    assert columns == {
        "id",
        "day",
        "term",
        "searches",
        "zero_results",
        "near_misses",
        "unavailable",
    }


async def test_only_the_first_page_counts_and_admins_do_not(client, db, admin_headers):
    for n in range(3):
        await product(db, f"Mug {n}")
    await client.get(f"{P}/search", params={"q": "mug", "page": 2, "page_size": 1})
    assert await terms(db) == {}
    await client.get(f"{P}/search", params={"q": "mug"}, headers=admin_headers)
    assert await terms(db) == {}
    await client.get(f"{P}/search", params={"q": "mug", "page_size": 1})
    assert await terms(db) == {"mug": (1, 0)}


async def test_count_false_skips_the_count_and_the_search_still_answers(client, db):
    await product(db, "Mug")
    again = await client.get(
        f"{P}/search", params={"q": "mug", "sort": "price_asc", "count": False}
    )
    assert again.status_code == 200 and again.json()["total"] == 1
    assert await terms(db) == {}
    await client.get(f"{P}/search", params={"q": "mug", "count": True})
    await client.get(f"{P}/search", params={"q": "mug"})  # the default counts
    assert await terms(db) == {"mug": (2, 0)}


async def test_no_query_and_personal_looking_queries_are_not_counted(client, db):
    await product(db, "Mug")
    for q in [
        "someone@example.com",
        "08031234567",
        "https://example.com/x",
        "4242 4242 4242 4242",
        "a",
        "my name is a b c d e f g h and i want mug",
    ]:
        assert (await client.get(f"{P}/search", params={"q": q})).status_code == 200
    await client.get(f"{P}/search")
    assert await terms(db) == {}


async def test_operators_are_not_part_of_the_stored_term(client, db):
    await product(db, "Blue Mug")
    await client.get(f"{P}/search", params={"q": '"Blue" -Poster'})
    assert list(await terms(db)) == ["blue poster"]


async def test_a_failed_count_never_fails_the_search(client, db, monkeypatch):
    await product(db, "Mug")

    async def boom(*_a, **_k):
        raise RuntimeError("database says no")

    monkeypatch.setattr(search_repository, "record_term", boom)
    reply = await client.get(f"{P}/search", params={"q": "mug"})
    assert reply.status_code == 200 and reply.json()["total"] == 1
    assert (await client.get(f"{P}/search", params={"q": "mug"})).status_code == 200


async def test_filters_and_ids_are_never_stored(client, db):
    await product(db, "Mug", tags=["secret"])
    await client.get(f"{P}/search", params={"q": "mug", "tag": "secret", "min_price": 5})
    assert list(await terms(db)) == ["mug"]


# --- how a search went --------------------------------------------------------------------


async def test_words_that_match_only_sold_out_designs_count_as_unavailable(client, db):
    await product(db, "Gone Mug", variants=[variant(2500, provider_available=False)])
    reply = await client.get(f"{P}/search", params={"q": "gone mug"})
    assert reply.json()["total"] == 1  # the shopper still sees it
    assert await outcomes(db) == {"gone mug": (1, 0, 0, 1)}


async def test_one_design_that_can_be_bought_is_enough_to_have_found_it(client, db):
    await product(db, "Blue Mug", variants=[variant(2500, provider_available=False)])
    await product(db, "Blue Mug Set")
    await client.get(f"{P}/search", params={"q": "blue mug"})
    assert await outcomes(db) == {"blue mug": (1, 0, 0, 0)}


async def test_words_that_match_nothing_count_as_found_nothing(client, db):
    await product(db, "Mug")
    await client.get(f"{P}/search", params={"q": "neon sign"})
    assert await outcomes(db) == {"neon sign": (1, 1, 0, 0)}


async def test_a_filter_that_empties_the_page_is_not_found_nothing(client, db):
    await product(db, "Mug", variants=[variant(2500)])
    reply = await client.get(f"{P}/search", params={"q": "mug", "max_price": 100})
    assert reply.json()["total"] == 0  # the filter left nothing on the page
    assert await outcomes(db) == {"mug": (1, 0, 0, 0)}  # but the words are served


async def test_a_category_or_tag_that_empties_the_page_is_not_found_nothing(client, db):
    await product(db, "Mug", tags=["summer"])
    reply = await client.get(f"{P}/search", params={"q": "mug", "tag": "winter"})
    assert reply.json()["total"] == 0
    assert await outcomes(db) == {"mug": (1, 0, 0, 0)}


async def test_a_currency_without_a_rate_does_not_make_the_words_unmet_demand(client, db):
    await product(db, "Mug")
    reply = await client.get(
        f"{P}/search", params={"q": "mug", "available": True, "currency": "NGN"}
    )
    assert reply.json()["total"] == 0  # nothing is sold in a currency with no rate
    assert await outcomes(db) == {"mug": (1, 0, 0, 0)}


async def test_the_extra_lookups_never_fail_the_search(client, db, monkeypatch):
    await product(db, "Mug")

    async def boom(*_a, **_k):
        raise RuntimeError("database says no")

    monkeypatch.setattr(search_repository, "any_buyable", boom)
    reply = await client.get(f"{P}/search", params={"q": "mug"})
    assert reply.status_code == 200 and reply.json()["total"] == 1
    assert await outcomes(db) == {}  # the search is not half counted


async def test_only_close_matches_count_as_near_misses(db):
    """Close matches need PostgreSQL's trigrams, so the rule is checked on the hits it reads."""
    close = Hits(products=[], total=3, fuzzy=True)
    assert await search_service._outcome(db, "hodie", SearchFilters(), close) == "near"
    nothing = Hits(products=[], total=0, fuzzy=False)
    assert await search_service._outcome(db, "zzzz", SearchFilters(), nothing) == "none"
    # A filter on top is looked through: what the words alone find decides.
    await product(db, "Hoodie")
    narrowed = SearchFilters(max_price=1)
    assert await search_service._outcome(db, "hoodie", narrowed, nothing) == "found"


async def test_record_term_puts_a_search_in_one_bucket(db):
    await search_repository.record_term(db, "a", found_nothing=True)
    await search_repository.record_term(db, "a", found_nothing=False, near_miss=True)
    await search_repository.record_term(db, "a", found_nothing=False, unavailable=True)
    await search_repository.record_term(db, "a", found_nothing=False)
    assert await outcomes(db) == {"a": (4, 1, 1, 1)}


# --- insights ---------------------------------------------------------------------------


async def seed_counts(db):
    for term, searches, zero in [
        ("hoodie", 6, 0),
        ("hodie", 3, 3),
        ("one off", 1, 1),
        ("mug", 2, 0),
    ]:
        for _ in range(searches):
            await search_repository.record_term(db, term, found_nothing=zero > 0)
    await db.flush()


async def test_insights_are_admin_only(client):
    assert (await client.get(f"{P}/search/insights")).status_code in (401, 403)


async def test_insights_rank_terms_and_hide_one_offs(client, db, admin_headers):
    await seed_counts(db)
    body = (await client.get(f"{P}/search/insights", headers=admin_headers)).json()
    assert [t["term"] for t in body["top"]] == ["hoodie", "hodie", "mug"]
    assert [t["term"] for t in body["zero_results"]] == ["hodie"]
    assert body["searches"] == 12 and body["zero_result_searches"] == 4  # totals include one-offs
    assert body["distinct_terms"] == 4 and body["min_count"] == 2
    wide = (
        await client.get(f"{P}/search/insights", params={"min_count": 1}, headers=admin_headers)
    ).json()
    assert "one off" in [t["term"] for t in wide["top"]]


async def test_insights_look_back_only_the_window(client, db, admin_headers):
    await seed_counts(db)
    old = SearchTerm(
        day=search_repository.today() - timedelta(days=40),
        term="ancient",
        searches=9,
        zero_results=9,
    )
    db.add(old)
    await db.flush()
    body = (
        await client.get(f"{P}/search/insights", params={"days": 30}, headers=admin_headers)
    ).json()
    assert "ancient" not in [t["term"] for t in body["top"]]
    body = (
        await client.get(f"{P}/search/insights", params={"days": 60}, headers=admin_headers)
    ).json()
    assert "ancient" in [t["term"] for t in body["top"]]


# --- retention --------------------------------------------------------------------------


async def test_the_purge_drops_days_past_retention_and_keeps_the_rest(db):
    today = search_repository.today()
    db.add_all(
        [
            SearchTerm(day=today - timedelta(days=91), term="old", searches=1, zero_results=0),
            SearchTerm(day=today - timedelta(days=90), term="edge", searches=1, zero_results=0),
            SearchTerm(day=today, term="new", searches=1, zero_results=0),
        ]
    )
    await db.flush()
    assert await search_repository.purge_terms(db, 90) == 1
    assert set(await terms(db)) == {"edge", "new"}
    assert await db.scalar(select(func.count()).select_from(SearchTerm)) == 2


async def test_the_daily_purge_job_runs_it(db, monkeypatch):
    from workers.tasks.sync import run_purge_outbox

    monkeypatch.setenv("SEARCH_LOG_RETENTION_DAYS", "7")
    today = search_repository.today()
    db.add_all(
        [
            SearchTerm(day=today - timedelta(days=8), term="old", searches=1, zero_results=0),
            SearchTerm(day=today - timedelta(days=6), term="kept", searches=1, zero_results=0),
        ]
    )
    await db.flush()
    report = await run_purge_outbox(db)
    assert report["search_terms_purged"] == 1 and set(await terms(db)) == {"kept"}


def test_retention_setting_is_bounded(monkeypatch):
    import pytest

    from core.config import ConfigError, search_log_retention_days

    monkeypatch.delenv("SEARCH_LOG_RETENTION_DAYS", raising=False)
    assert search_log_retention_days() == 90
    for bad in ("0", "731", "soon"):
        monkeypatch.setenv("SEARCH_LOG_RETENTION_DAYS", bad)
        with pytest.raises(ConfigError):
            search_log_retention_days()


async def test_insights_list_what_could_not_be_bought_and_what_only_nearly_matched(
    client, db, admin_headers
):
    for _ in range(3):
        await search_repository.record_term(db, "gone mug", found_nothing=False, unavailable=True)
    for _ in range(2):
        await search_repository.record_term(db, "hodie", found_nothing=False, near_miss=True)
    await search_repository.record_term(db, "lonely", found_nothing=False, unavailable=True)
    await db.flush()
    body = (await client.get(f"{P}/search/insights", headers=admin_headers)).json()
    assert [t["term"] for t in body["unavailable"]] == ["gone mug"]  # the one-off stays hidden
    assert [t["term"] for t in body["near_misses"]] == ["hodie"]
    assert body["zero_results"] == []
    assert body["unavailable_searches"] == 4 and body["near_miss_searches"] == 2
    assert body["unavailable"][0] == {
        "term": "gone mug",
        "searches": 3,
        "zero_results": 0,
        "near_misses": 0,
        "unavailable": 3,
    }
    top = {t["term"]: t for t in body["top"]}
    assert top["hodie"]["near_misses"] == 2


async def test_insights_give_one_row_per_day_oldest_first_with_quiet_days_at_zero(
    client, db, admin_headers
):
    today = search_repository.today()
    db.add_all(
        [
            SearchTerm(day=today - timedelta(days=2), term="mug", searches=5, zero_results=1),
            SearchTerm(
                day=today - timedelta(days=2),
                term="one off",
                searches=1,
                zero_results=0,
                unavailable=1,
            ),
            SearchTerm(day=today, term="mug", searches=2, zero_results=0, near_misses=1),
        ]
    )
    await db.flush()
    body = (
        await client.get(f"{P}/search/insights", params={"days": 4}, headers=admin_headers)
    ).json()
    days = body["daily"]
    assert [d["day"] for d in days] == [
        (today - timedelta(days=n)).isoformat() for n in (3, 2, 1, 0)
    ]
    assert [d["searches"] for d in days] == [0, 6, 0, 2]  # the one-off counts in its day's total
    assert days[1]["zero_results"] == 1 and days[1]["unavailable"] == 1
    assert days[3]["near_misses"] == 1
    assert sum(d["searches"] for d in days) == body["searches"]


async def test_the_daily_totals_name_no_term(client, db, admin_headers):
    await seed_counts(db)
    day = (await client.get(f"{P}/search/insights", headers=admin_headers)).json()["daily"][-1]
    assert set(day) == {"day", "searches", "zero_results", "near_misses", "unavailable"}
