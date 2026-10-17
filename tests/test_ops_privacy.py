"""What the operations tables keep: bounded webhook bodies, no recipient data in alerts, and
outbox rows that are over do not outlive their retention."""

import json
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from sqlalchemy import select

from domains.ops import service as ops_service
from domains.ops.models import DeadLetter, OutboxStatus, TaskOutbox
from domains.webhooks import repository as webhooks_repo
from domains.webhooks.models import ProcessedEvent
from shared.notify import BrevoNotifier, EmailMessage, NotificationPort, NotifyError, mask_email
from workers.tasks import notify as notify_task

# -- webhook bodies are stored with a ceiling -------------------------------------------------


def test_a_small_body_is_stored_whole_and_a_large_one_as_a_fingerprint():
    small = {"event_id": "e", "pad": "x" * 100}
    assert webhooks_repo.bounded_raw(small) == small
    assert webhooks_repo.bounded_raw(None) == {} and webhooks_repo.bounded_raw({}) == {}
    big = {"event_id": "e", "pad": "x" * webhooks_repo.MAX_RAW_BYTES}
    kept = webhooks_repo.bounded_raw(big)
    assert kept["truncated"] is True and kept["bytes"] > webhooks_repo.MAX_RAW_BYTES
    assert len(kept["sha256"]) == 64 and "pad" not in kept


def test_a_body_exactly_at_the_ceiling_is_kept():
    base = {"p": ""}
    overhead = len(json.dumps(base, separators=(",", ":")))
    exact = {"p": "x" * (webhooks_repo.MAX_RAW_BYTES - overhead)}
    assert webhooks_repo.bounded_raw(exact) == exact


async def test_an_unconfirmable_event_is_recorded_with_a_bounded_body(client, db, monkeypatch):
    monkeypatch.setenv("ENV", "local")
    body = {"provider": "test", "event_id": "huge-1", "event_type": "test", "pad": "x" * 200_000}
    sent = await client.post("/api/v1/webhooks/test", json=body)
    assert sent.status_code == 202
    row = (
        await db.execute(select(ProcessedEvent).where(ProcessedEvent.event_id == "huge-1"))
    ).scalar_one()
    assert row.applied is True and row.raw["truncated"] is True and "pad" not in row.raw
    again = await client.post("/api/v1/webhooks/test", json=body)
    assert again.json()["note"] == "duplicate acknowledged"  # dedupe still keys on the event id


# -- outbox rows that are over are purged -------------------------------------------------------


def _row(status: OutboxStatus, days_old: float, name: str = "notify.send_email") -> TaskOutbox:
    return TaskOutbox(
        task_name=name,
        payload={"to_email": "a@example.com"},
        status=status,
        run_at=datetime.now(UTC) - timedelta(days=days_old),
        updated_at=datetime.now(UTC) - timedelta(days=days_old),
    )


async def test_purge_removes_old_done_and_failed_rows_only(db):
    old = {s: _row(s, 20) for s in OutboxStatus}
    fresh_failed = _row(OutboxStatus.FAILED, 1)
    db.add_all([*old.values(), fresh_failed])
    await db.flush()
    purged = await ops_service.purge_finished(db, timedelta(days=14))
    left = {r.id for r in (await db.execute(select(TaskOutbox))).scalars()}
    assert purged == 2
    assert old[OutboxStatus.DONE].id not in left and old[OutboxStatus.FAILED].id not in left
    assert old[OutboxStatus.PENDING].id in left  # live work stays, however old
    assert old[OutboxStatus.CLAIMED].id in left
    assert fresh_failed.id in left  # inside the window: still there for an operator


async def test_deleting_an_account_drops_its_failed_emails_too(db):
    done = _row(OutboxStatus.DONE, 0.1)
    failed = _row(OutboxStatus.FAILED, 0.1)
    unsent = _row(OutboxStatus.PENDING, 0.1)
    other = _row(OutboxStatus.FAILED, 0.1)
    other.payload = {"to_email": "someone-else@example.com"}
    db.add_all([done, failed, unsent, other])
    await db.flush()
    assert await ops_service.forget_recipient(db, "a@example.com") == 2
    left = {r.id for r in (await db.execute(select(TaskOutbox))).scalars()}
    assert left == {unsent.id, other.id}


# -- alerts do not keep the message -------------------------------------------------------------

EMAIL_PAYLOAD = {
    "dedupe_key": "reset:1",
    "to_email": "alice@example.com",
    "to_name": "Alice",
    "subject": "Reset your password",
    "html": "<a href='https://shop.example.com/reset?token=SECRET'>reset</a>",
    "text": "https://shop.example.com/reset?token=SECRET",
}


def test_masking_keeps_the_domain_and_one_letter():
    assert mask_email("alice@example.com") == "a***@example.com"
    assert mask_email("not-an-address") == "***" and mask_email("") == "***"


async def test_a_failed_email_task_leaves_no_message_in_its_dead_letter(db):
    row = TaskOutbox(task_name="notify.send_email", dedupe_key="reset:1", payload=EMAIL_PAYLOAD)
    db.add(row)
    await db.flush()
    await ops_service.complete(db, row.id, ok=False, error="NotifyError: brevo down")
    letter = (await db.execute(select(DeadLetter))).scalar_one()
    assert letter.payload == {
        "dedupe_key": "reset:1",
        "to": "a***@example.com",
        "subject": "Reset your password",
    }
    dump = json.dumps(letter.payload) + letter.last_error
    assert "alice" not in dump and "SECRET" not in dump and "token" not in dump


async def test_other_failed_tasks_keep_their_payload_for_the_operator(db):
    row = TaskOutbox(
        task_name="fulfillment.release_order", dedupe_key="k", payload={"order_id": "abc"}
    )
    db.add(row)
    await db.flush()
    await ops_service.complete(db, row.id, ok=False, error="boom")
    letter = (await db.execute(select(DeadLetter))).scalar_one()
    assert letter.payload == {"order_id": "abc"}


class Failing(NotificationPort):
    async def send_email(self, message: EmailMessage) -> str:
        raise NotifyError("brevo down")


async def test_the_send_task_alerts_with_a_masked_recipient(db, monkeypatch):
    class Factory:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(notify_task, "async_session_factory", lambda: Factory())
    monkeypatch.setattr(notify_task, "notifier_from_env", lambda: Failing())
    with pytest.raises(NotifyError):
        await notify_task.run_send_email(**EMAIL_PAYLOAD)
    letter = (await db.execute(select(DeadLetter))).scalar_one()
    assert letter.payload == {"to": "a***@example.com", "subject": "Reset your password"}


# -- the provider's error body is not copied into errors ----------------------------------------


def brevo(handler) -> BrevoNotifier:
    notifier = BrevoNotifier("key", "from@example.com", "Shop")
    notifier._client = httpx2.AsyncClient(
        base_url="https://api.brevo.com", transport=httpx2.MockTransport(handler)
    )
    return notifier


MESSAGE = EmailMessage("alice@example.com", "Alice", "Hi", "<p>hi</p>", "hi")


async def test_a_rejected_send_reports_status_and_code_only():
    def handler(request):
        return httpx2.Response(
            400,
            json={"code": "invalid_parameter", "message": "alice@example.com is not valid"},
        )

    with pytest.raises(NotifyError) as exc:
        await brevo(handler).send_email(MESSAGE)
    assert str(exc.value) == "brevo send failed: 400 invalid_parameter"
    assert "alice" not in str(exc.value)


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(502, text="<html>alice@example.com</html>"),
        httpx2.Response(400, json=["alice@example.com"]),
        httpx2.Response(400, json={"code": "Weird Code!!"}),
    ],
)
async def test_an_unreadable_error_body_is_summarised_not_echoed(response):
    with pytest.raises(NotifyError) as exc:
        await brevo(lambda request: response).send_email(MESSAGE)
    assert "alice" not in str(exc.value) and "<html>" not in str(exc.value)
    assert str(exc.value).startswith("brevo send failed: ")


async def test_a_reply_without_a_message_id_does_not_echo_the_body():
    def handler(request):
        return httpx2.Response(201, json={"email": "alice@example.com"})

    with pytest.raises(NotifyError) as exc:
        await brevo(handler).send_email(MESSAGE)
    assert str(exc.value) == "brevo returned no message id"
