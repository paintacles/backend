"""Operator tools for email: the suppression list, replaying a failed email, the health check."""

import inspect
import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from domains.admin.models import AdminAuditLog
from domains.notify import service
from domains.notify.models import NotificationLog, SuppressionReason
from domains.ops.models import DeadLetter, OutboxStatus, TaskOutbox

AD = "/api/v1/admin"
REASON = {"reason": "the customer fixed their mailbox", "confirmed": True}


async def audit(db, action):
    rows = await db.execute(select(AdminAuditLog).where(AdminAuditLog.action == action))
    return list(rows.scalars())


# -- suppressions --------------------------------------------------------------------------------


async def test_suppressions_need_an_admin(client):
    assert (await client.get(f"{AD}/notify/suppressions")).status_code == 401
    assert (
        await client.post(f"{AD}/notify/suppressions/{uuid.uuid4()}/lift", json=REASON)
    ).status_code == 401


async def test_the_list_filters_by_address_and_names_the_reason(client, db, admin_headers):
    await service.suppress(db, "a@example.com", SuppressionReason.HARD_BOUNCE, None)
    await service.suppress(db, "b@example.com", SuppressionReason.COMPLAINT, None)
    everyone = (await client.get(f"{AD}/notify/suppressions", headers=admin_headers)).json()
    assert everyone["total"] == 2
    one = (
        await client.get(f"{AD}/notify/suppressions?email=B@Example.com", headers=admin_headers)
    ).json()
    assert [(i["email"], i["reason"]) for i in one["items"]] == [("b@example.com", "complaint")]


async def test_lifting_needs_confirmation_and_is_audited_without_the_full_address(
    client, db, admin_headers
):
    await service.suppress(db, "alice@example.com", SuppressionReason.BLOCKED, None)
    row = await service.get_suppression(db, "alice@example.com")
    url = f"{AD}/notify/suppressions/{row.id}/lift"

    unconfirmed = await client.post(
        url,
        json={"reason": "the customer fixed their mailbox", "confirmed": False},
        headers=admin_headers,
    )
    assert unconfirmed.status_code == 422
    assert await service.get_suppression(db, "alice@example.com") is not None

    assert (await client.post(url, json=REASON, headers=admin_headers)).status_code == 204
    assert await service.get_suppression(db, "alice@example.com") is None
    (entry,) = await audit(db, "email_suppression_lifted")
    assert entry.meta["email"] == "a***@example.com" and entry.meta["was"] == "blocked"
    assert "alice@" not in str(entry.meta)
    again = await client.post(url, json=REASON, headers=admin_headers)
    assert again.status_code == 404 and again.json()["error"]["code"] == "suppression_not_found"


async def test_a_lifted_address_can_be_written_to_again(client, db, admin_headers):
    await service.suppress(db, "alice@example.com", SuppressionReason.HARD_BOUNCE, None)
    row = await service.get_suppression(db, "alice@example.com")
    await client.post(f"{AD}/notify/suppressions/{row.id}/lift", json=REASON, headers=admin_headers)
    assert (
        await service.skip_reason(
            db, template="order_receipt", to_email="alice@example.com", customer_id=None
        )
        is None
    )


@pytest.mark.parametrize("reason", ["short", ""])
async def test_lifting_needs_a_real_reason(client, db, admin_headers, reason):
    await service.suppress(db, "alice@example.com", SuppressionReason.BLOCKED, None)
    row = await service.get_suppression(db, "alice@example.com")
    r = await client.post(
        f"{AD}/notify/suppressions/{row.id}/lift",
        json={"reason": reason, "confirmed": True},
        headers=admin_headers,
    )
    assert r.status_code == 422


# -- replaying a failed email --------------------------------------------------------------------


async def failed_email(db, *, status=OutboxStatus.DONE, key="account:verify:1"):
    outbox = TaskOutbox(
        task_name="notify.send_email",
        dedupe_key=key,
        payload={"dedupe_key": key, "to_email": "alice@example.com"},
        status=status,
    )
    letter = DeadLetter(
        task_name="notify.send_email", dedupe_key=key, last_error="brevo down", payload={}
    )
    db.add_all([outbox, letter])
    await db.flush()
    return outbox, letter


async def test_replay_queues_the_original_message_again_and_is_audited(client, db, admin_headers):
    outbox, letter = await failed_email(db)
    r = await client.post(
        f"{AD}/ops/dead-letters/{letter.id}/replay", json=REASON, headers=admin_headers
    )
    assert r.status_code == 204
    await db.refresh(outbox)
    assert outbox.status == OutboxStatus.PENDING and outbox.claimed_by is None
    run_at = outbox.run_at if outbox.run_at.tzinfo else outbox.run_at.replace(tzinfo=UTC)
    assert run_at <= datetime.now(UTC) + timedelta(seconds=5)
    (entry,) = await audit(db, "notification_replayed")
    assert entry.meta["key"] == "account:verify:1"
    assert (await db.get(DeadLetter, letter.id)) is not None  # cleared by the send, not the click


async def test_replaying_twice_does_not_queue_it_twice(client, db, admin_headers):
    _, letter = await failed_email(db)
    url = f"{AD}/ops/dead-letters/{letter.id}/replay"
    assert (await client.post(url, json=REASON, headers=admin_headers)).status_code == 204
    again = await client.post(url, json=REASON, headers=admin_headers)
    assert again.status_code == 409 and again.json()["error"]["code"] == "replay_unavailable"


async def test_replay_says_so_when_the_message_was_purged(client, db, admin_headers):
    letter = DeadLetter(
        task_name="notify.send_email", dedupe_key="gone", last_error="x", payload={}
    )
    db.add(letter)
    await db.flush()
    r = await client.post(
        f"{AD}/ops/dead-letters/{letter.id}/replay", json=REASON, headers=admin_headers
    )
    assert r.status_code == 409 and "purged" in r.json()["error"]["message"]


async def test_only_emails_can_be_replayed_here(client, db, admin_headers):
    letter = DeadLetter(task_name="shipping.sync", dedupe_key="k", last_error="x", payload={})
    db.add(letter)
    await db.flush()
    r = await client.post(
        f"{AD}/ops/dead-letters/{letter.id}/replay", json=REASON, headers=admin_headers
    )
    assert r.status_code == 409


async def test_replay_needs_confirmation_an_admin_and_a_real_letter(client, db, admin_headers):
    _, letter = await failed_email(db)
    url = f"{AD}/ops/dead-letters/{letter.id}/replay"
    assert (await client.post(url, json=REASON)).status_code == 401
    no = await client.post(url, json={**REASON, "confirmed": False}, headers=admin_headers)
    assert no.status_code == 422
    missing = await client.post(
        f"{AD}/ops/dead-letters/{uuid.uuid4()}/replay", json=REASON, headers=admin_headers
    )
    assert missing.status_code == 404


async def test_a_replayed_email_that_already_went_out_is_not_sent_twice(db, monkeypatch):
    """The ledger, not the operator, guarantees once: replaying a delivered email is a skip."""
    from tests.test_notify_task import Scripted
    from workers.tasks import notify as notify_task

    port = Scripted("m1")
    monkeypatch.setattr(notify_task, "notifier_from_env", lambda: port)

    class Factory:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(notify_task, "async_session_factory", lambda: Factory())
    payload = {
        "dedupe_key": "k",
        "to_email": "a@example.com",
        "to_name": "A",
        "subject": "s",
        "html": "h",
        "text": "t",
    }
    await notify_task.run_send_email(**payload)
    await notify_task.run_send_email(**payload)
    assert len(port.sent) == 1
    row = (await db.execute(select(NotificationLog))).scalar_one()
    assert row.status.value == "sent"


# -- the health check ----------------------------------------------------------------------------


async def test_the_sweep_stays_quiet_below_the_threshold(db, monkeypatch, caplog):
    from workers.tasks.sync import run_notify_health

    monkeypatch.setenv("NOTIFY_ALERT_THRESHOLD", "3")
    for i in range(2):
        db.add(
            DeadLetter(
                task_name="notify.send_email", dedupe_key=f"k{i}", last_error="x", payload={}
            )
        )
    await db.flush()
    with caplog.at_level(logging.ERROR, logger="paintacles.notify"):
        report = await run_notify_health(db)
    assert report == {"failing": 2, "threshold": 3, "alert": False}
    assert not caplog.records


async def test_the_sweep_alerts_when_failures_pile_up(db, monkeypatch, caplog):
    from workers.tasks.sync import run_notify_health

    monkeypatch.setenv("NOTIFY_ALERT_THRESHOLD", "3")
    for i in range(3):
        db.add(
            DeadLetter(
                task_name="notify.send_email", dedupe_key=f"k{i}", last_error="x", payload={}
            )
        )
    db.add(DeadLetter(task_name="shipping.sync", dedupe_key="other", last_error="x", payload={}))
    await db.flush()
    with caplog.at_level(logging.ERROR, logger="paintacles.notify"):
        report = await run_notify_health(db)
    assert report == {"failing": 3, "threshold": 3, "alert": True}
    assert [r.levelno for r in caplog.records] == [logging.ERROR]
    assert "notify.failure_spike" in caplog.text and "@" not in caplog.text


async def test_old_failures_do_not_count(db, monkeypatch):
    from workers.tasks.sync import run_notify_health

    monkeypatch.setenv("NOTIFY_ALERT_THRESHOLD", "1")
    letter = DeadLetter(task_name="notify.send_email", dedupe_key="old", last_error="x", payload={})
    db.add(letter)
    await db.flush()
    letter.updated_at = datetime.now(UTC) - timedelta(hours=3)
    await db.flush()
    assert (await run_notify_health(db))["failing"] == 0


@pytest.mark.parametrize("value", ["0", "-1", "x", "10001"])
def test_a_nonsense_threshold_is_refused_at_use(monkeypatch, value):
    from core.config import notify_alert_threshold

    monkeypatch.setenv("NOTIFY_ALERT_THRESHOLD", value)
    with pytest.raises(Exception):  # noqa: B017 - config errors are the repo's ConfigError/ValueError
        notify_alert_threshold()


# -- both runners ----------------------------------------------------------------------------------


def test_the_health_check_runs_under_the_worker_and_as_a_serverless_route():
    from workers import scheduler
    from workers.taskiq_app import broker
    from workers.tasks import sync

    assert broker.find_task("sync.notify_health") is sync.notify_health
    assert 'sync.notify_health.schedule_by_cron(source, "5 * * * *")' in inspect.getsource(
        scheduler.main
    )
    import domains.ops.router as ops_router

    assert "/internal/sync/notify-health" in {r.path for r in ops_router.router.routes}
    assert "run_notify_health" in inspect.getsource(ops_router.pull_notify_health)


async def test_the_serverless_route_needs_the_pull_secret(client, monkeypatch):
    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    assert (await client.post("/internal/sync/notify-health")).status_code == 401
    ok = await client.post(
        "/internal/sync/notify-health", headers={"X-Task-Secret": "pull-secret-for-tests"}
    )
    assert ok.status_code == 200 and set(ok.json()) == {"failing", "threshold", "alert"}


# -- retention -------------------------------------------------------------------------------------


def test_finished_emails_are_kept_longer_than_any_link_in_them_lives():
    """The outbox holds rendered emails, live links included, until the purge. The purge must
    not run before the longest configurable link lifetime (and a replay needs the row too)."""
    from workers.tasks.sync import OUTBOX_RETENTION

    longest_hours = max(24 * 14, 168, 1440 / 60)  # admin invite, email verify, password reset
    assert OUTBOX_RETENTION >= timedelta(hours=longest_hours)
