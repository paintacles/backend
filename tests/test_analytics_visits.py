"""Analytics release 2: the anonymous visit beacon, the two visit insights and the retention
sweep. A visit becomes a number under four closed labels and nothing else."""

import inspect
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from domains.admin.models import AdminAuditLog
from domains.analytics import classify, service
from domains.analytics.classify import VisitDevice, VisitSystem
from domains.analytics.models import VisitTally
from tests.analytics_support import read

BEACON = "/api/v1/analytics/visits"
ANDROID = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36"
)
ANDROID_TABLET = (
    "Mozilla/5.0 (Linux; Android 13; SM-X700) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
)
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
IPAD = "Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15"
LINUX = "Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20100101 Firefox/121.0"
RARE = "SomeRareBrowser/1.0"
GOOGLEBOT = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"


async def visit(client, agent, **headers):
    return await client.post(BEACON, headers={"User-Agent": agent, **headers})


async def tallies(db) -> list[VisitTally]:
    return list((await db.execute(select(VisitTally))).scalars())


@pytest.fixture
def edge(monkeypatch):
    """An edge network in front of the app, as in production."""
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Real-IP")


# -- classification -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("agent", "expected"),
    [
        (ANDROID, (VisitDevice.MOBILE, VisitSystem.ANDROID)),
        (ANDROID_TABLET, (VisitDevice.TABLET, VisitSystem.ANDROID)),
        (IPHONE, (VisitDevice.MOBILE, VisitSystem.IOS)),
        (IPAD, (VisitDevice.TABLET, VisitSystem.IOS)),
        (WINDOWS, (VisitDevice.DESKTOP, VisitSystem.WINDOWS)),
        (MAC, (VisitDevice.DESKTOP, VisitSystem.MACOS)),
        (LINUX, (VisitDevice.DESKTOP, VisitSystem.LINUX)),
        (RARE, (VisitDevice.OTHER, VisitSystem.OTHER)),
        (None, (VisitDevice.OTHER, VisitSystem.OTHER)),
        ("", (VisitDevice.OTHER, VisitSystem.OTHER)),
        (GOOGLEBOT, None),
        ("curl/8.4.0", None),
        ("python-requests/2.31", None),
    ],
)
def test_the_server_maps_a_browser_description_to_closed_labels(agent, expected):
    assert classify.classify_agent(agent) == expected


def test_an_absurdly_long_description_is_cut_before_it_is_read():
    assert classify.classify_agent(WINDOWS + " " * 100_000 + "bot") == (
        VisitDevice.DESKTOP,
        VisitSystem.WINDOWS,
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("US", "US"),
        ("gb", "GB"),
        (" ng ", "NG"),
        ("ZZZ", "unknown"),
        ("", "unknown"),
        ("XX", "unknown"),
        ("T1", "unknown"),
        ("U1", "unknown"),
        ("1A", "unknown"),
        ("US;DROP", "unknown"),
    ],
)
def test_only_a_clean_two_letter_edge_code_becomes_a_country(monkeypatch, value, expected):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Real-IP")
    assert classify.visitor_country({"CF-IPCountry": value}) == expected


def test_without_an_edge_the_country_header_is_not_believed(monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_HEADER", raising=False)
    assert classify.visitor_country({"CF-IPCountry": "US"}) == "unknown"


def test_the_country_header_name_is_configurable(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "X-Real-IP")
    monkeypatch.setenv("VISITOR_COUNTRY_HEADER", "X-Country")
    assert classify.visitor_country({"X-Country": "ca", "CF-IPCountry": "US"}) == "CA"


# -- the beacon and the insights ------------------------------------------------------------


async def test_visits_by_device_counts_closed_labels_and_withholds_small_groups(
    client, db, admin_headers
):
    for agent in (ANDROID, IPHONE, WINDOWS, IPAD):
        for _ in range(10):
            assert (await visit(client, agent)).status_code == 204
    for _ in range(3):
        await visit(client, RARE)

    body = (await read(client, admin_headers, "visits_by_device")).json()
    assert body["unit"] == "visits"
    month = datetime.now(UTC).strftime("%Y-%m")
    assert {(r["group"], r["count"], r["withheld"]) for r in body["items"]} == {
        ("mobile/android", 10, False),
        ("mobile/ios", 10, False),
        ("desktop/windows", 10, False),
        ("tablet/ios", 10, False),
        ("other/other", None, True),
    }
    assert {r["month"] for r in body["items"]} == {month}


async def test_visits_by_country_uses_only_the_edge_value(client, db, admin_headers, edge):
    for _ in range(10):
        await visit(client, WINDOWS, **{"CF-IPCountry": "US"})
    for _ in range(10):
        await visit(client, WINDOWS, **{"CF-IPCountry": "gb"})
    for _ in range(3):
        await visit(client, WINDOWS, **{"CF-IPCountry": "ZZZ"})
    for _ in range(3):
        await visit(client, WINDOWS)

    body = (await read(client, admin_headers, "visits_by_country")).json()
    assert {(r["group"], r["count"], r["withheld"]) for r in body["items"]} == {
        ("US", 10, False),
        ("GB", 10, False),
        ("unknown", None, True),
    }


async def test_a_direct_caller_cannot_choose_a_country(client, db, admin_headers, monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_HEADER", raising=False)
    for _ in range(10):
        await visit(client, WINDOWS, **{"CF-IPCountry": "US"})

    body = (await read(client, admin_headers, "visits_by_country")).json()
    assert [(r["group"], r["count"]) for r in body["items"]] == [("unknown", 10)]


async def test_a_crawler_and_a_browser_get_the_same_answer_but_only_the_browser_counts(client, db):
    bot = await visit(client, GOOGLEBOT)
    real = await visit(client, WINDOWS)

    assert (bot.status_code, bot.content) == (real.status_code, real.content) == (204, b"")
    assert bot.headers.keys() == real.headers.keys()
    assert sum(t.visits for t in await tallies(db)) == 1


async def test_a_stored_row_holds_four_labels_and_a_count_and_nothing_the_visitor_sent(
    client, db, edge
):
    sentinels = {
        "X-Real-IP": "203.0.113.77",
        "Cookie": "session=secret-cookie-value",
        "Referer": "https://example.test/private/page?token=abc",
        "Authorization": "Bearer secret-token-value",
        "CF-IPCountry": "US",
    }
    agent = WINDOWS + " TrackMe/9.9 " + "x" * 400
    await visit(client, agent, **sentinels)

    assert [c.name for c in VisitTally.__table__.columns] == [
        "day",
        "device",
        "system",
        "country",
        "visits",
    ]
    (row,) = await tallies(db)
    stored = [str(v) for v in (row.day, row.device, row.system, row.country, row.visits)]
    assert stored == [str(datetime.now(UTC).date()), "desktop", "windows", "US", "1"]
    flat = " ".join(stored)
    for needle in ("203.0.113.77", "secret-cookie-value", "private/page", "TrackMe", "xxxx"):
        assert needle not in flat


async def test_repeated_visits_add_to_one_row_instead_of_adding_rows(client, db):
    for _ in range(7):
        await visit(client, ANDROID)

    (row,) = await tallies(db)
    assert row.visits == 7


async def test_the_beacon_is_limited_per_address_and_never_counts_past_the_limit(
    client, db, edge, rate_limits_on
):
    first = [await visit(client, WINDOWS, **{"X-Real-IP": "198.51.100.1"}) for _ in range(31)]
    other = await visit(client, WINDOWS, **{"X-Real-IP": "198.51.100.2"})

    assert [r.status_code for r in first] == [204] * 30 + [429]
    assert first[-1].headers["Retry-After"]
    assert other.status_code == 204
    assert sum(t.visits for t in await tallies(db)) == 31


async def test_visit_insights_refuse_everyone_but_an_admin_and_audit_a_good_read(
    client, db, admin_headers, customer_headers
):
    async def audited() -> int:
        return await db.scalar(
            select(func.count())
            .select_from(AdminAuditLog)
            .where(AdminAuditLog.action == "analytics.insight_read")
        )

    url = "/api/v1/admin/analytics/insights/visits_by_country"
    refused = [
        await client.get(url),
        await client.get(url, headers=customer_headers),
        await read(
            client, admin_headers, "visits_by_country", start="2025-01-01", end="2026-02-05"
        ),
    ]
    assert [r.status_code for r in refused] == [401, 403, 422]
    assert await audited() == 0

    assert (await read(client, admin_headers, "visits_by_country")).status_code == 200
    assert await audited() == 1


async def test_a_range_picks_only_the_days_inside_it(client, db, admin_headers):
    for day in (date(2026, 5, 31), date(2026, 6, 1), date(2026, 6, 30), date(2026, 7, 1)):
        db.add(VisitTally(day=day, device="desktop", system="linux", country="US", visits=10))
    await db.flush()

    body = (
        await read(client, admin_headers, "visits_by_country", start="2026-06-01", end="2026-06-30")
    ).json()
    assert body["items"] == [{"group": "US", "month": "2026-06", "count": 20, "withheld": False}]


# -- retention ----------------------------------------------------------------------------


def test_the_cutoff_is_the_first_of_the_month_twenty_six_months_back():
    assert service.retention_cutoff(date(2026, 6, 15)) == date(2024, 4, 1)
    assert service.retention_cutoff(date(2026, 1, 31)) == date(2023, 11, 1)
    assert service.retention_cutoff(date(2026, 3, 1)) == date(2024, 1, 1)


async def test_the_sweep_deletes_only_tallies_past_the_window_and_is_safe_to_repeat(db):
    today = date(2026, 6, 15)
    for day in (date(2024, 3, 20), date(2024, 3, 31), date(2024, 4, 10), date(2026, 5, 15)):
        db.add(VisitTally(day=day, device="mobile", system="ios", country="US", visits=3))
    await db.flush()

    assert await service.prune_visits(db, today) == {"swept": 2}
    assert sorted(t.day for t in await tallies(db)) == [date(2024, 4, 10), date(2026, 5, 15)]
    assert await service.prune_visits(db, today) == {"swept": 0}


async def test_the_sweep_is_scheduled_registered_and_served_without_a_worker(client, monkeypatch):
    from workers import scheduler
    from workers.taskiq_app import broker
    from workers.tasks import sync

    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    assert '"40 4 * * *"' in inspect.getsource(scheduler.main)
    assert "sync.prune_visits" in broker.find_task("sync.prune_visits").task_name
    assert sync.prune_visits is not None

    refused = await client.post("/internal/sync/prune-visits")
    served = await client.post(
        "/internal/sync/prune-visits", headers={"X-Task-Secret": "pull-secret-for-tests"}
    )
    assert refused.status_code in (401, 403)
    assert served.status_code == 200 and "swept" in served.json()


def test_the_cutoff_is_never_in_the_future():
    today = datetime.now(UTC).date()
    assert service.retention_cutoff(today) < today - timedelta(days=700)
