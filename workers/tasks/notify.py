"""Notification task. Primitive args only (taskiq serializes everything).
Each invocation opens its own session — the dedupe claim is the only
cross-invocation state, and it lives behind a unique constraint.
"""

from core.db import async_session_factory
from domains.notify import service as notify_service
from shared.notify import mask_email, notifier_from_env
from workers.taskiq_app import broker


async def run_send_email(
    dedupe_key: str,
    to_email: str,
    to_name: str,
    subject: str,
    html: str,
    text: str,
) -> dict:
    async with async_session_factory() as session:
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
            )
            await session.commit()
        except Exception as exc:
            from domains.ops import service as ops_service

            await ops_service.record_failure(
                session,
                "notify.send_email",
                dedupe_key,
                f"{type(exc).__name__}: {exc}",
                {"to": mask_email(to_email), "subject": subject},
            )
            await session.commit()
            raise
        return {"sent": ref is not None, "ref": ref}


send_email = broker.task(task_name="notify.send_email")(run_send_email)
