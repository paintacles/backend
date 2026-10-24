"""What search remembers: a count per day per term, nothing about who searched, nothing that
looks personal, kept only for the retention window."""

from datetime import timedelta

from sqlalchemy import func, select

from domains.catalog import search_repository
from domains.catalog.models import SearchTerm
from tests.search_support import P, product


async def terms(db) -> dict[str, tuple[int, int]]:
    rows = await db.execute(select(SearchTerm.term, SearchTerm.searches, SearchTerm.zero_results))
    return {t: (s, z) for t, s, z in rows}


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
    assert columns == {"id", "day", "term", "searches", "zero_results"}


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
