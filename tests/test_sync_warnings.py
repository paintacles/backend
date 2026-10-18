"""Sync warnings: a log of what provider syncs did that an admin should see, with read/unread.

Written by the sync itself (see test_store_highlights for the highlight case); here, the admin
API over the log and the purge of old read entries.
"""

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from domains.ops import service as ops_service
from domains.ops.models import SyncWarning
from tests.test_catalog_audit import one, rows
from workers.tasks.sync import run_purge_outbox

W = "/api/v1/admin/sync-warnings"


async def _warn(db, kind="highlight_removed", title="Tee", **kw) -> SyncWarning:
    return await ops_service.record_warning(
        db, kind, "availability_sync", f"{title} was removed", product_title=title, **kw
    )


async def _list(client, admin, query=""):
    r = await client.get(f"{W}{query}", headers=admin)
    assert r.status_code == 200, r.text[:300]
    return r.json()


async def test_warnings_list_newest_first_and_filter_by_read_and_kind(client, admin_headers, db):
    old = await _warn(db, title="Old")
    old.created_at = datetime.now(UTC) - timedelta(days=2)
    mid = await _warn(db, kind="other_kind", title="Mid")
    mid.created_at = datetime.now(UTC) - timedelta(days=1)
    new = await _warn(db, title="New")
    new.created_at = datetime.now(UTC)  # a transaction's rows otherwise share one timestamp
    await db.flush()
    await client.post(f"{W}/{mid.id}/read", headers=admin_headers)

    everything = await _list(client, admin_headers)
    assert [i["product_title"] for i in everything["items"]] == ["New", "Mid", "Old"]
    assert everything["total"] == 3
    unread = await _list(client, admin_headers, "?unread=true")
    assert {i["product_title"] for i in unread["items"]} == {"New", "Old"}
    assert all(i["unread"] for i in unread["items"])
    read = await _list(client, admin_headers, "?unread=false")
    assert [i["product_title"] for i in read["items"]] == ["Mid"] and read["items"][0][
        "unread"
    ] is False
    kind = await _list(client, admin_headers, "?kind=other_kind")
    assert [i["id"] for i in kind["items"]] == [str(mid.id)]
    both = await _list(client, admin_headers, "?kind=highlight_removed&unread=true")
    assert both["total"] == 2 and str(new.id) in {i["id"] for i in both["items"]}


async def test_pagination(client, admin_headers, db):
    for n in range(5):
        await _warn(db, title=f"W{n}")
    page = await _list(client, admin_headers, "?page_size=2&page=3")
    assert page["total"] == 5 and len(page["items"]) == 1


async def test_the_unread_count_follows_reading(client, admin_headers, db):
    a, b = await _warn(db), await _warn(db)
    count = lambda: client.get(f"{W}/unread-count", headers=admin_headers)
    assert (await count()).json() == {"unread": 2}
    await client.post(f"{W}/{a.id}/read", headers=admin_headers)
    assert (await count()).json() == {"unread": 1}
    await client.post(f"{W}/{b.id}/read", headers=admin_headers)
    assert (await count()).json() == {"unread": 0}


async def test_marking_one_read_records_who_and_when_and_keeps_the_first_reader(
    client, admin_headers, db
):
    warning = await _warn(db)
    r = await client.post(f"{W}/{warning.id}/read", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["unread"] is False and body["read_by"] == "pytest-admin@example.com"
    first = body["read_at"]
    again = await client.post(f"{W}/{warning.id}/read", headers=admin_headers)
    assert again.status_code == 200 and again.json()["read_at"] == first  # reading twice is fine
    assert len(await rows(db, "sync_warnings_marked_read")) == 1  # and logs once
    row = await one(db, "sync_warnings_marked_read", "sync_warning", str(warning.id))
    assert row.meta == {"count": 1}


async def test_an_unknown_warning_is_a_404(client, admin_headers):
    r = await client.post(f"{W}/{uuid.uuid4()}/read", headers=admin_headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "warning_not_found"


async def test_mark_several_or_all_read(client, admin_headers, db):
    ws = [await _warn(db, title=f"W{n}") for n in range(4)]
    some = await client.post(
        f"{W}/read",
        json={"ids": [str(ws[0].id), str(ws[1].id), str(uuid.uuid4())]},
        headers=admin_headers,
    )
    assert some.status_code == 200 and some.json() == {"marked": 2}  # unknown ids are ignored
    everything = await client.post(f"{W}/read", json={"all": True}, headers=admin_headers)
    assert everything.json() == {"marked": 2}  # only the two that were still unread
    nothing = await client.post(f"{W}/read", json={"all": True}, headers=admin_headers)
    assert nothing.json() == {"marked": 0}
    entries = await rows(db, "sync_warnings_marked_read")
    assert sorted(e.meta.get("count") for e in entries) == [2, 2]  # nothing logged for 0
    assert any(e.meta.get("all") is True for e in entries)
    assert (await _list(client, admin_headers, "?unread=true"))["total"] == 0


async def test_mark_read_needs_exactly_one_of_ids_or_all(client, admin_headers):
    for bad in ({}, {"ids": []}, {"all": False}, {"ids": [str(uuid.uuid4())], "all": True}):
        r = await client.post(f"{W}/read", json=bad, headers=admin_headers)
        assert r.status_code == 422, bad
    too_many = {"ids": [str(uuid.uuid4()) for _ in range(201)]}
    assert (await client.post(f"{W}/read", json=too_many, headers=admin_headers)).status_code == 422


async def test_only_admins_may_see_or_clear_warnings(client, customer_headers, db):
    warning = await _warn(db)
    calls = [
        ("get", W, None),
        ("get", f"{W}/unread-count", None),
        ("post", f"{W}/read", {"all": True}),
        ("post", f"{W}/{warning.id}/read", None),
    ]
    for headers, expected in ((None, 401), (customer_headers, 403)):
        for method, url, body in calls:
            r = await getattr(client, method)(
                url, headers=headers, **({"json": body} if body else {})
            )
            assert r.status_code == expected, (method, url)


@pytest.mark.skipif(
    not os.environ.get("PAINT_TEST_DB_URL", "").startswith("postgresql"),
    reason="SQLite does not enforce ON DELETE SET NULL",
)
async def test_a_warning_outlives_its_product(client, admin_headers, db):
    from domains.catalog.models import Product

    product = Product(slug="gone-soon", title="Gone Soon")
    db.add(product)
    await db.flush()
    warning = await _warn(db, title="Gone Soon", product_id=product.id)
    await db.delete(product)
    await db.flush()
    await db.refresh(warning)
    item = (await _list(client, admin_headers))["items"][0]
    assert item["product_id"] is None and item["product_title"] == "Gone Soon"


# --- retention -----------------------------------------------------------------------------------


async def _remaining(db) -> set[str]:
    from sqlalchemy import select

    return {w.product_title for w in (await db.execute(select(SyncWarning))).scalars()}


async def test_the_daily_purge_deletes_only_old_read_warnings(db):
    now = datetime.now(UTC)
    old_read = await _warn(db, title="old read")
    old_read.read_at = now - timedelta(days=181)
    recent_read = await _warn(db, title="recent read")
    recent_read.read_at = now - timedelta(days=10)
    old_unread = await _warn(db, title="old unread")
    old_unread.created_at = now - timedelta(days=400)
    await db.flush()
    report = await run_purge_outbox(db)
    assert report["sync_warnings_purged"] == 1
    assert await _remaining(db) == {"recent read", "old unread"}  # unread is never purged


async def test_the_retention_window_is_a_setting(db, monkeypatch):
    from core.config import ConfigError, sync_warning_retention_days

    monkeypatch.delenv("SYNC_WARNING_RETENTION_DAYS", raising=False)
    assert sync_warning_retention_days() == 180
    monkeypatch.setenv("SYNC_WARNING_RETENTION_DAYS", "7")
    warning = await _warn(db, title="week old")
    warning.read_at = datetime.now(UTC) - timedelta(days=8)
    await db.flush()
    assert (await run_purge_outbox(db))["sync_warnings_purged"] == 1
    for bad in ("0", "-1", "abc", "5000"):
        monkeypatch.setenv("SYNC_WARNING_RETENTION_DAYS", bad)
        with pytest.raises(ConfigError):
            sync_warning_retention_days()
