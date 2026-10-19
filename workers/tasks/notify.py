"""Notification task. Primitive args only (taskiq serializes everything).
Each invocation opens its own session — the dedupe claim is the only
cross-invocation state, and it lives behind a unique constraint.

Retries: the broker only retries tasks labelled retry_on_error (see taskiq_app), so this task
is labelled; a transient provider failure is retried with backoff, and the dedupe ledger keeps
a retry from sending twice. A permanent refusal (bad key, no credits) stops at once.
"""

from taskiq.exceptions import NoResultError

from core.db import async_session_factory
from core.logging import get_logger
from domains.notify import service as notify_service
from shared.notify import NotifyPermanentError, mask_email, notifier_from_env
from workers.taskiq_app import broker

log = get_logger("paintacles.notify")

SEND_RETRIES = 5


class PermanentSendFailure(NoResultError):
    """Raised for a refusal no retry can fix. The broker never retries NoResultError; the
    failure itself is already recorded (ledger row and dead letter) before this is raised."""

    __template__ = "Permanent email failure: {detail}"
    detail: str


async def _record_failure(
    session, exc: Exception, dedupe_key: str, to_email: str, subject: str
) -> None:
    from domains.ops import service as ops_service

    try:
        await notify_service.mark_failed(
            session, "email", dedupe_key, notify_service.failure_label(exc)
        )
    except Exception:  # noqa: BLE001 (the session itself failed; the claim row stays as it was)
        await session.rollback()
    await ops_service.record_failure(
        session,
        "notify.send_email",
        dedupe_key,
        f"{type(exc).__name__}: {exc}",
        {"to": mask_email(to_email), "subject": subject},
    )
    await session.commit()


async def run_send_email(
    dedupe_key: str,
    to_email: str,
    to_name: str,
    subject: str,
    html: str,
    text: str,
    unsubscribe_url: str | None = None,
    template: str | None = None,
) -> dict:
    from domains.ops import service as ops_service

    async with async_session_factory() as session:
        port = None
        try:
            port = notifier_from_env()
            ref = await notify_service.send_email(
                session,
                port,
                dedupe_key=dedupe_key,
                to_email=to_email,
                to_name=to_name,
                subject=subject,
                html=html,
                text=text,
                unsubscribe_url=unsubscribe_url,
            )
            # Delivered (or already was): a failure recorded by an earlier attempt is resolved.
            await ops_service.clear_failure(session, "notify.send_email", dedupe_key)
            await session.commit()
        except Exception as exc:
            await _record_failure(session, exc, dedupe_key, to_email, subject)
            log.error("notify.failed template=%s error=%s", template or "-", type(exc).__name__)
            if isinstance(exc, NotifyPermanentError):
                raise PermanentSendFailure(detail=str(exc)) from exc
            raise
        finally:
            if port is not None:
                await port.aclose()
        log.info("notify.%s template=%s", "sent" if ref else "skipped", template or "-")
        return {"sent": ref is not None, "ref": ref}


send_email = broker.task(
    task_name="notify.send_email", retry_on_error=True, max_retries=SEND_RETRIES
)(run_send_email)
