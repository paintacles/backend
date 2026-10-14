"""Route-mode runner: execute claimed outbox rows inline (no broker).

Same claim/complete/dead-letter semantics as the worker relay; only the
execution differs (local function call vs Redis kick). Task functions are
shared — behavior is identical by construction.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from domains.ops import service as ops_service
from workers.tasks.notify import run_send_email
from workers.tasks.sync import run_reconcile_fulfillments

_LOCAL = {"notify.send_email", "sync.reconcile_fulfillments"}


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
            else:
                await run_reconcile_fulfillments(db)
            await ops_service.complete(db, row.id, ok=True)
            executed += 1
        except Exception as exc:  # noqa: BLE001 — boundary: pull failures dead-letter the row
            await ops_service.complete(db, row.id, ok=False, error=f"{type(exc).__name__}: {exc}")
            failed += 1
    return {"executed": executed, "failed": failed}
