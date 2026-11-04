"""Route-mode runner: execute claimed outbox rows inline (no broker).

Same claim/complete/dead-letter semantics as the worker relay; only the
execution differs (local function call vs Redis kick). Task functions are
shared — behavior is identical by construction.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from domains.ops import service as ops_service
from workers.tasks.notify import run_send_email
from workers.tasks.sync import (
    run_forget_gift_email,
    run_gift_check_in,
    run_gift_reminder,
    run_image_cleanup,
    run_image_renditions,
    run_indexnow_submit,
    run_printify_availability_sweep,
    run_printify_import,
    run_printify_publish,
    run_printify_shipping_sync,
    run_reconcile_fulfillments,
    run_release_order,
)

_LOCAL = {
    "notify.send_email",
    "sync.reconcile_fulfillments",
    "sync.printify_availability",
    "sync.printify_import",
    "sync.printify_refresh",
    "sync.printify_publish",
    "sync.printify_shipping",
    "fulfillment.release_order",
    "gift.remind_owner",
    "gift.recipient_check_in",
    "gift.forget_recipient_email",
    "catalog.image_renditions",
    "catalog.image_cleanup",
    "catalog.indexnow_submit",
}


async def _run_printify_refresh(db: AsyncSession, payload: dict) -> None:
    """Execute a provider-triggered content refresh (outbox row)."""
    from uuid import UUID

    from domains.admin import service as admin_service

    await admin_service.printify_refresh(
        db,
        UUID(str(payload["product_id"])),
        reason="printify product event",
        confirmed=True,
        actor="provider:printify",
    )


async def run_pulled(db: AsyncSession, worker_id: str, limit: int = 10) -> dict:
    rows = await ops_service.claim_due(db, worker_id, limit=limit)
    # Commit claims before executing: executors run in their own sessions
    # and must observe claimed state (and on SQLite, the write lock must
    # be released or executors block). Un-executed claims stay CLAIMED —
    # operators re-drive explicitly, never silently requeued.
    await db.commit()
    executed, failed = 0, 0
    for row in rows:
        try:
            if row.task_name not in _LOCAL:
                raise ValueError(f"unknown task: {row.task_name}")
            if row.task_name == "notify.send_email":
                await run_send_email(**row.payload)
            elif row.task_name == "sync.reconcile_fulfillments":
                await run_reconcile_fulfillments(db)
            elif row.task_name == "sync.printify_availability":
                await run_printify_availability_sweep(db)
            elif row.task_name == "sync.printify_shipping":
                await run_printify_shipping_sync(db)
            elif row.task_name == "fulfillment.release_order":
                await run_release_order(**row.payload)
            elif row.task_name == "gift.remind_owner":
                await run_gift_reminder(**row.payload)
            elif row.task_name == "gift.recipient_check_in":
                await run_gift_check_in(**row.payload)
            elif row.task_name == "gift.forget_recipient_email":
                await run_forget_gift_email(**row.payload)
            elif row.task_name == "catalog.image_renditions":
                await run_image_renditions(db)
            elif row.task_name == "catalog.image_cleanup":
                await run_image_cleanup(db, **row.payload)
            elif row.task_name == "catalog.indexnow_submit":
                await run_indexnow_submit(db, **row.payload)
            elif row.task_name == "sync.printify_publish":
                await run_printify_publish(db, **row.payload)
            elif row.task_name == "sync.printify_import":
                await run_printify_import(db, **row.payload)
            else:
                await _run_printify_refresh(db, row.payload)
            await ops_service.complete(db, row.id, ok=True)
            executed += 1
        except Exception as exc:  # noqa: BLE001 — boundary: pull failures dead-letter the row
            await ops_service.complete(db, row.id, ok=False, error=f"{type(exc).__name__}: {exc}")
            failed += 1
    if rows:
        await db.flush()
    return {"executed": executed, "failed": failed}
