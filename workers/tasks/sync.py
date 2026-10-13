"""Sync tasks. run_reconcile_fulfillments is the webhook-miss backstop:
non-terminal fulfillments are re-read from the provider in deterministic
order (bounded batch). Provider-call failures upsert dead letters (last
error wins, attempts counted) and re-raise for middleware backoff.

Catalog availability pull (provider catalog → inventory levels) is a
follow-up slice: it needs provider catalog endpoints pinned per adapter.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import async_session_factory
from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.adapters import registry
from domains.fulfillment.models import Fulfillment, FulfillmentStatus
from domains.ops import service as ops_service
from workers.taskiq_app import broker

TERMINAL = {FulfillmentStatus.DELIVERED, FulfillmentStatus.CANCELLED}
BATCH_SIZE = 100


async def run_reconcile_fulfillments(db: AsyncSession, limit: int = BATCH_SIZE) -> dict:
    rows = (
        await db.execute(
            select(Fulfillment)
            .where(Fulfillment.status.notin_(TERMINAL))
            .order_by(Fulfillment.updated_at, Fulfillment.id)
            .limit(limit)
        )
    ).scalars()
    swept, advanced, failed = 0, 0, 0
    for fulfillment in rows:
        swept += 1
        before = fulfillment.status
        try:
            adapter = registry.get(fulfillment.provider)
            live = await adapter.get_order(provider_order_id=fulfillment.provider_order_id)
            updated = await fulfillment_service.apply_update(
                db,
                fulfillment.provider,
                fulfillment.provider_order_id,
                live.status_raw,
                tracking_number=live.tracking_number,
                tracking_url=live.tracking_url,
                carrier=live.carrier,
                raw=live.raw,
                actor=f"sync:{fulfillment.provider}",
            )
            if updated is not None and updated.status != before:
                advanced += 1
        except Exception as exc:  # noqa: BLE001 — boundary: everything becomes a dead letter
            failed += 1
            await ops_service.record_failure(
                db,
                "sync.reconcile_fulfillments",
                fulfillment.provider_order_id,
                f"{type(exc).__name__}: {exc}",
                {"fulfillment_id": str(fulfillment.id)},
            )
    await db.commit()
    return {"swept": swept, "advanced": advanced, "failed": failed}


async def run_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            return await run_reconcile_fulfillments(session)
        except Exception as exc:
            await ops_service.record_failure(
                session, "sync.reconcile_fulfillments", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


reconcile_fulfillments = broker.task(task_name="sync.reconcile_fulfillments")(run_wrapper)
