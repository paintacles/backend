"""Relay task (worker mode): pump due outbox rows into Redis tasks.

Runs on the scheduler (every minute). Claiming is SKIP LOCKED — parallel
relays never double-pump. Each relayed row completes when kicked; execution
and retries happen in the real task with its own dedupe ledger.
"""

from core.db import async_session_factory
from domains.ops import service as ops_service
from workers.taskiq_app import broker
from workers.tasks import notify, sync  # noqa: F401 — registration side effects

_TASKS = {
    "notify.send_email": "notify.send_email",
    "sync.reconcile_fulfillments": "sync.reconcile_fulfillments",
    "sync.printify_availability": "sync.printify_availability",
    "sync.printify_import": "sync.printify_import",
    "sync.printify_refresh": "sync.printify_refresh",
    "sync.printify_publish": "sync.printify_publish",
    "sync.printify_shipping": "sync.printify_shipping",
    "fulfillment.release_order": "fulfillment.release_order",
    "gift.remind_owner": "gift.remind_owner",
    "gift.recipient_check_in": "gift.recipient_check_in",
    "gift.forget_recipient_email": "gift.forget_recipient_email",
    "catalog.image_renditions": "catalog.image_renditions",
    "catalog.image_cleanup": "catalog.image_cleanup",
    "catalog.indexnow_submit": "catalog.indexnow_submit",
}


async def run_relay(limit: int = 100) -> dict:
    relayed, failed = 0, 0
    async with async_session_factory() as session:
        rows = await ops_service.claim_due(session, "relay", limit=limit)
        await session.commit()
    for row in rows:
        try:
            if row.task_name not in _TASKS:
                raise ValueError(f"unknown task: {row.task_name}")
            task = broker.find_task(_TASKS[row.task_name])
            if task is None:
                raise ValueError(f"task not registered: {row.task_name}")
            await task.kiq(**row.payload)
            async with async_session_factory() as session:
                await ops_service.complete(session, row.id, ok=True)
                await session.commit()
            relayed += 1
        except Exception as exc:  # noqa: BLE001 — boundary: relay failures dead-letter the row
            async with async_session_factory() as session:
                await ops_service.complete(
                    session, row.id, ok=False, error=f"{type(exc).__name__}: {exc}"
                )
                await session.commit()
            failed += 1
    return {"relayed": relayed, "failed": failed}


relay_outbox = broker.task(task_name="sync.relay_outbox")(run_relay)
