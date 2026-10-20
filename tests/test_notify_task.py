"""The send task and the Brevo adapter: failures recorded, retried or stopped, nothing leaked."""

import httpx2
import pytest
from sqlalchemy import select
from taskiq.exceptions import NoResultError

from domains.notify.models import NotificationLog, NotificationStatus
from domains.ops.models import DeadLetter
from shared.notify import (
    BrevoNotifier,
    EmailMessage,
    NotificationPort,
    NotifyError,
    NotifyPermanentError,
)
from shared.notify import TestNotifier as Sink
from workers.taskiq_app import broker
from workers.tasks import notify as notify_task

PAYLOAD = {
    "dedupe_key": "account:verify:1",
    "to_email": "alice@example.com",
    "to_name": "Alice",
    "subject": "Confirm your email",
    "html": "<p>hi</p>",
    "text": "hi",
}


@pytest.fixture
def session(db, monkeypatch):
    class Factory:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(notify_task, "async_session_factory", lambda: Factory())
    return db


class Scripted(NotificationPort):
    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)
        self.closed = 0
        self.sent: list[EmailMessage] = []

    async def send_email(self, message: EmailMessage) -> str:
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        self.sent.append(message)
        return outcome

    async def aclose(self) -> None:
        self.closed += 1


def use(monkeypatch, port) -> None:
    monkeypatch.setattr(notify_task, "notifier_from_env", lambda: port)


async def ledger(db) -> NotificationLog:
    return (await db.execute(select(NotificationLog))).scalar_one()


async def letters(db) -> list[DeadLetter]:
    return list((await db.execute(select(DeadLetter))).scalars())


# -- failure and success are both recorded -------------------------------------------------------


async def test_a_failed_send_is_marked_failed_alerted_and_raised(session, monkeypatch):
    use(monkeypatch, Scripted(NotifyError("brevo rate limited")))
    with pytest.raises(NotifyError):
        await notify_task.run_send_email(**PAYLOAD)
    row = await ledger(session)
    assert row.status == NotificationStatus.FAILED and row.error == "brevo rate limited"
    (letter,) = await letters(session)
    assert letter.attempts == 1 and letter.payload["to"] == "a***@example.com"


async def test_the_retry_sends_once_and_clears_the_alert(session, monkeypatch):
    port = Scripted(NotifyError("brevo down"), "msg-1")
    use(monkeypatch, port)
    with pytest.raises(NotifyError):
        await notify_task.run_send_email(**PAYLOAD)
    again = await notify_task.run_send_email(**PAYLOAD)
    assert again == {"sent": True, "ref": "msg-1"}
    assert (await ledger(session)).status == NotificationStatus.SENT
    assert await letters(session) == []  # nothing is broken any more


async def test_a_repeated_failure_counts_attempts_on_one_alert(session, monkeypatch):
    use(monkeypatch, Scripted(NotifyError("a"), NotifyError("b")))
    for _ in range(2):
        with pytest.raises(NotifyError):
            await notify_task.run_send_email(**PAYLOAD)
    (letter,) = await letters(session)
    assert letter.attempts == 2


async def test_an_email_already_sent_is_skipped_and_still_clears_its_alert(session, monkeypatch):
    use(monkeypatch, Scripted("msg-1"))
    await notify_task.run_send_email(**PAYLOAD)
    session.add(
        DeadLetter(
            task_name="notify.send_email", dedupe_key=PAYLOAD["dedupe_key"], last_error="old"
        )
    )
    await session.flush()
    port = Scripted()
    use(monkeypatch, port)
    assert await notify_task.run_send_email(**PAYLOAD) == {"sent": False, "ref": None}
    assert await letters(session) == []


async def test_the_provider_connection_is_closed_after_success_and_after_failure(
    session, monkeypatch
):
    ok = Scripted("m1")
    use(monkeypatch, ok)
    await notify_task.run_send_email(**PAYLOAD)
    bad = Scripted(NotifyError("x"))
    use(monkeypatch, bad)
    with pytest.raises(NotifyError):
        await notify_task.run_send_email(**{**PAYLOAD, "dedupe_key": "other"})
    assert (ok.closed, bad.closed) == (1, 1)


async def test_a_provider_that_cannot_be_built_still_fails_cleanly(session, monkeypatch):
    def broken():
        raise NotifyError("BREVO_API_KEY/SENDER_EMAIL must all be set")

    monkeypatch.setattr(notify_task, "notifier_from_env", broken)
    with pytest.raises(NotifyError):
        await notify_task.run_send_email(**PAYLOAD)
    assert len(await letters(session)) == 1


async def test_the_unsubscribe_link_and_template_travel_to_the_provider(session, monkeypatch):
    port = Scripted("m1")
    use(monkeypatch, port)
    await notify_task.run_send_email(
        **PAYLOAD, unsubscribe_url="https://api.example.com/u?token=t", template="order_shipped"
    )
    assert port.sent[0].unsubscribe_url == "https://api.example.com/u?token=t"


async def test_the_test_sink_is_still_what_a_dev_box_gets(monkeypatch):
    monkeypatch.setenv("NOTIFY_PROVIDER", "test")
    from shared.notify import notifier_from_env

    assert isinstance(notifier_from_env(), Sink)


# -- retries ---------------------------------------------------------------------------------------


def test_the_send_task_is_retried_by_the_broker():
    """SmartRetryMiddleware only retries tasks labelled retry_on_error; without the label a
    transient provider failure lost the email."""
    task = broker.find_task("notify.send_email")
    assert task.labels["retry_on_error"] is True and task.labels["max_retries"] == 5
    assert task.original_func is notify_task.run_send_email


async def test_a_permanent_refusal_stops_the_retries_but_is_still_recorded(session, monkeypatch):
    use(monkeypatch, Scripted(NotifyPermanentError("brevo auth failed: invalid api key")))
    with pytest.raises(notify_task.PermanentSendFailure) as caught:
        await notify_task.run_send_email(**PAYLOAD)
    assert isinstance(caught.value, NoResultError)  # the broker never retries these
    assert "invalid api key" in str(caught.value)
    assert len(await letters(session)) == 1
    assert (await ledger(session)).status == NotificationStatus.FAILED


async def test_a_transient_failure_is_not_the_no_retry_kind(session, monkeypatch):
    use(monkeypatch, Scripted(NotifyError("brevo rate limited")))
    with pytest.raises(NotifyError) as caught:
        await notify_task.run_send_email(**PAYLOAD)
    assert not isinstance(caught.value, NoResultError)


# -- the Brevo adapter -----------------------------------------------------------------------------


def brevo(handler) -> BrevoNotifier:
    notifier = BrevoNotifier("key", "from@example.com", "Shop")
    notifier._client = httpx2.AsyncClient(
        base_url="https://api.brevo.com", transport=httpx2.MockTransport(handler)
    )
    return notifier


def message(**kw) -> EmailMessage:
    return EmailMessage("alice@example.com", "Alice", "Hi", "<p>hi</p>", "hi", **kw)


async def test_optional_mail_asks_for_a_one_click_unsubscribe():
    seen = {}

    def handler(request):
        seen.update(__import__("json").loads(request.content))
        return httpx2.Response(201, json={"messageId": "<m1>"})

    url = "https://api.example.com/api/v1/email/unsubscribe?token=t"
    assert await brevo(handler).send_email(message(unsubscribe_url=url)) == "<m1>"
    assert seen["headers"] == {
        "List-Unsubscribe": f"<{url}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }


@pytest.mark.parametrize("url", [None, "", "http://api.example.com/u", "javascript:alert(1)"])
async def test_mail_without_a_safe_unsubscribe_url_carries_no_header(url):
    seen = {}

    def handler(request):
        seen.update(__import__("json").loads(request.content))
        return httpx2.Response(201, json={"messageId": "<m1>"})

    await brevo(handler).send_email(message(unsubscribe_url=url))
    assert "headers" not in seen


@pytest.mark.parametrize("status", [401, 402, 403])
async def test_a_refusal_no_retry_can_fix_is_marked_permanent(status):
    with pytest.raises(NotifyPermanentError):
        await brevo(lambda request: httpx2.Response(status, json={"code": "x"})).send_email(
            message()
        )


@pytest.mark.parametrize("status", [429, 500, 502, 503])
async def test_a_failure_a_retry_can_fix_stays_retryable(status):
    with pytest.raises(NotifyError) as caught:
        await brevo(lambda request: httpx2.Response(status, text="busy")).send_email(message())
    assert not isinstance(caught.value, NotifyPermanentError)


async def test_a_network_error_is_retryable():
    def handler(request):
        raise httpx2.ConnectError("boom", request=request)

    with pytest.raises(NotifyError) as caught:
        await brevo(handler).send_email(message())
    assert not isinstance(caught.value, NotifyPermanentError)
