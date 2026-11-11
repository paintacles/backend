"""Sync tasks. run_reconcile_fulfillments is the webhook-miss backstop:
non-terminal fulfillments are re-read from the provider in deterministic
order (bounded batch). Provider-call failures upsert dead letters (last
error wins, attempts counted) and re-raise for middleware backoff.

Catalog availability pull (provider catalog → inventory levels) is a
follow-up slice: it needs provider catalog endpoints pinned per adapter.
"""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import async_session_factory
from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.adapters import registry
from domains.fulfillment.models import Fulfillment, FulfillmentStatus
from domains.ops import service as ops_service
from domains.payments import service as payments_service
from workers.taskiq_app import broker

log = logging.getLogger("paintacles.tasks.sync")

TERMINAL = {FulfillmentStatus.DELIVERED, FulfillmentStatus.CANCELLED}
BATCH_SIZE = 100
AVAILABILITY_BATCH = 25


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


async def run_printify_availability_sweep(
    db: AsyncSession, limit: int = AVAILABILITY_BATCH
) -> dict:
    """Availability sweep: least-recently-checked Printify products first.

    Bounded (one provider fetch per product, well under rate limits).
    Per-product failures dead-letter and continue. Flushes only — the
    caller owns the commit (get_db in routes, the wrapper in worker mode).
    Same function in worker cron and serverless pull — behavior identical.
    """
    from domains.catalog import printify_sync
    from domains.catalog import repository as catalog_repo

    adapter = None
    # Whole catalog, one light page at a time (no variant/image loads): only the
    # ids and sync timestamps are needed to pick the least-recently-checked.
    linked: list[tuple[str, object, str]] = []
    async for page in catalog_repo.iter_products(db, detail=False):
        for p in page:
            meta = p.metafields or {}
            printify_id = (meta.get("provider", {}) or {}).get("printify_product_id")
            if printify_id:
                checked = (meta.get("sync", {}) or {}).get("availability_checked_at") or ""
                linked.append((checked, p.id, str(printify_id)))
    linked.sort(key=lambda item: (item[0], str(item[1])))
    if not linked:
        return {"swept": 0, "flags_changed": 0, "levels_written": 0, "failed": 0, "warnings": []}
    adapter = registry.get("printify")  # fail fast → caller dead-letters
    swept = flags_changed = levels_written = failed = 0
    warnings: list[dict] = []

    async def dead_letter(product_id: object, exc: Exception) -> None:
        await ops_service.record_failure(
            db,
            "sync.printify_availability",
            str(product_id),
            f"{type(exc).__name__}: {exc}",
            {"product_id": str(product_id)},
        )

    # Phase 1: provider fetches, no locks held. Network time must never sit
    # inside a row lock that admin edits and publishes are waiting on.
    fetched: list[tuple[object, dict]] = []
    for _checked, product_id, printify_id in linked[:limit]:
        swept += 1
        try:
            fetched.append(
                (product_id, await adapter.get_shop_product(printify_product_id=printify_id))
            )
        except Exception as exc:  # noqa: BLE001 — boundary: per-product dead letter
            failed += 1
            await dead_letter(product_id, exc)

    # Phase 2: database work only. Lock + fresh read: the admin refresh writes
    # the same metafields JSON, and the lock lasts until the caller commits.
    for product_id, raw in fetched:
        try:
            product = await catalog_repo.get_product(db, product_id, for_update=True)
            if product is None:
                continue  # deleted since the scan
            report = await printify_sync.apply_availability_sync(db, product, raw)
            flags_changed += report["flags_changed"]
            levels_written += report["levels_written"]
            warnings.extend(report["warnings"])
        except Exception as exc:  # noqa: BLE001 — boundary: per-product dead letter
            failed += 1
            await dead_letter(product_id, exc)
    await db.flush()
    return {
        "swept": swept,
        "flags_changed": flags_changed,
        "levels_written": levels_written,
        "failed": failed,
        "warnings": warnings,
    }


async def run_availability_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_printify_availability_sweep(session)
            await session.commit()
            return report
        except Exception as exc:
            await ops_service.record_failure(
                session, "sync.printify_availability", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


printify_availability = broker.task(task_name="sync.printify_availability")(
    run_availability_wrapper
)


async def run_refresh_wrapper(product_id: str) -> dict:
    from uuid import UUID

    from domains.admin import service as admin_service

    async with async_session_factory() as session:
        try:
            _, report = await admin_service.printify_refresh(
                session,
                UUID(product_id),
                reason="printify product event",
                confirmed=True,
                actor="provider:printify",
            )
            await session.commit()
            return report
        except Exception as exc:
            await ops_service.record_failure(
                session,
                "sync.printify_refresh",
                product_id,
                f"{type(exc).__name__}: {exc}",
                {"product_id": product_id},
            )
            await session.commit()
            raise


printify_refresh = broker.task(task_name="sync.printify_refresh")(run_refresh_wrapper)


async def run_printify_import(
    db: AsyncSession,
    printify_product_id: str,
    mirror_images: bool = False,
    reason: str = "printify import task",
    actor: str = "sync:discovery",
) -> dict:
    from domains.admin import service as admin_service

    _, report = await admin_service.printify_import(
        db,
        printify_product_id,
        reason=reason,
        confirmed=True,
        actor=actor,
        mirror_images=mirror_images,
    )
    return report


async def run_import_wrapper(
    printify_product_id: str,
    mirror_images: bool = False,
    reason: str = "printify import task",
    actor: str = "sync:discovery",
) -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_printify_import(
                session,
                printify_product_id,
                mirror_images=mirror_images,
                reason=reason,
                actor=actor,
            )
            await session.commit()
            return report
        except Exception as exc:
            await ops_service.record_failure(
                session,
                "sync.printify_import",
                printify_product_id,
                f"{type(exc).__name__}: {exc}",
                {"printify_product_id": printify_product_id},
            )
            await session.commit()
            raise


printify_import = broker.task(task_name="sync.printify_import")(run_import_wrapper)


PUBLISH_ATTEMPTS = 5


async def run_printify_publish(
    db: AsyncSession, printify_product_id: str, attempt: int = 1
) -> dict:
    """Close a Printify publish handshake, queued by the `product:publish:started` webhook
    (which answers at once: importing a new product can outlast Printify's wait).

    Printify keeps the product locked until this reports an outcome, so a Printify or
    network failure is not the end of it: the task is queued again after 1, 2, 4 and 8
    minutes (or after Printify's own Retry-After) before it dead-letters for an operator.
    Flushes only: the caller owns the commit."""
    import httpx2

    from domains.webhooks import service as webhooks_service
    from shared.providers import ProviderError, ProviderRateLimited

    try:
        await webhooks_service.close_publish_handshake(db, printify_product_id)
    except (ProviderError, httpx2.HTTPError) as exc:
        if attempt >= PUBLISH_ATTEMPTS:
            raise
        delay = exc.retry_after if isinstance(exc, ProviderRateLimited) else 60 * 2 ** (attempt - 1)
        await ops_service.enqueue(
            db,
            webhooks_service.PUBLISH_TASK,
            {"printify_product_id": printify_product_id, "attempt": attempt + 1},
            dedupe_key=f"printify-publish:{printify_product_id}",
            run_at=datetime.now(UTC) + timedelta(seconds=delay),
        )
        return {"retry_in_seconds": delay, "attempt": attempt}
    return {"closed": True, "attempt": attempt}


async def run_publish_wrapper(printify_product_id: str, attempt: int = 1) -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_printify_publish(session, printify_product_id, attempt)
            await session.commit()
            return report
        except Exception as exc:
            await ops_service.record_failure(
                session,
                "sync.printify_publish",
                printify_product_id,
                f"{type(exc).__name__}: {exc}",
                {"printify_product_id": printify_product_id},
            )
            await session.commit()
            raise


printify_publish = broker.task(task_name="sync.printify_publish")(run_publish_wrapper)


async def run_reconcile_payments(
    db: AsyncSession, limit: int = payments_service.RECONCILE_BATCH
) -> dict:
    """Payment and refund sweep: the webhook-miss backstop (also backfills recent
    missing invoices). One function behind both runners: the taskiq cron task
    (worker mode) and POST /internal/sync/reconcile-payments (route mode).
    Flushes only; the caller owns the commit."""
    return await payments_service.reconcile(db, limit=limit)


async def run_payments_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_reconcile_payments(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.reconcile_payments", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


reconcile_payments = broker.task(task_name="sync.reconcile_payments")(run_payments_wrapper)


SHIPPING_BATCH = 5  # pairs per run: Printify catalog calls are limited to 60 a minute


async def run_printify_shipping_sync(db: AsyncSession, limit: int = SHIPPING_BATCH) -> dict:
    """Refresh saved Printify shipping rates (the fallback for live quotes): the least
    recently synced (blueprint, print provider) pairs first. Flushes only; the caller owns
    the commit. Same function behind the daily cron and POST /internal/sync/printify-shipping."""
    from datetime import UTC, datetime

    from domains.fulfillment import shipping

    if not await _has_printify_maps(db):
        return {"synced": 0, "failed": 0, "pending": 0}
    return await shipping.sync_profiles(db, registry.get("printify"), datetime.now(UTC), limit)


async def _has_printify_maps(db: AsyncSession) -> bool:
    from domains.fulfillment import repository as fulfillment_repo

    return bool(await fulfillment_repo.printify_pairs(db))


async def run_shipping_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_printify_shipping_sync(session)
            await session.commit()
            return report
        except Exception as exc:
            await ops_service.record_failure(
                session, "sync.printify_shipping", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


printify_shipping = broker.task(task_name="sync.printify_shipping")(run_shipping_wrapper)


async def _run_order_task(
    task_name: str,
    fn: Callable[..., Awaitable[str]],
    order_id: str,
    **extra: int,
) -> dict:
    """Run one per-order task in its own session: commit on success; on failure roll back,
    record a dead letter under `task_name` and re-raise so the outbox retries. `extra` is a
    task's own counters (a reminder's `attempt`): passed to `fn` and kept in the dead letter."""
    async with async_session_factory() as session:
        try:
            outcome = await fn(session, UUID(order_id), **extra)
            await session.commit()
            return {"order_id": order_id, "outcome": outcome}
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session,
                task_name,
                order_id,
                f"{type(exc).__name__}: {exc}",
                {"order_id": order_id, **extra},
            )
            await session.commit()
            raise


async def run_release_order(order_id: str) -> dict:
    """Release one held order to print if it is due (own session). The primary path: the
    outbox row written when the payment was confirmed runs this at the release time."""
    return await _run_order_task(
        "fulfillment.release_order", fulfillment_service.release_order, order_id
    )


release_order = broker.task(task_name="fulfillment.release_order")(run_release_order)


async def run_gift_reminder(order_id: str, attempt: int = 1) -> dict:
    """Remind the owners that one gift order is still waiting for them (own session). While it
    still waits, the service queues the next reminder; `attempt` says which one this is."""
    return await _run_order_task(
        "gift.remind_owner",
        fulfillment_service.remind_owner_of_gift,
        order_id,
        attempt=attempt,
    )


gift_reminder = broker.task(task_name="gift.remind_owner")(run_gift_reminder)


async def run_gift_check_in(order_id: str) -> dict:
    """Send a gift recipient their one email and drop their address (own session)."""
    return await _run_order_task(
        "gift.recipient_check_in", fulfillment_service.send_gift_check_in, order_id
    )


gift_check_in = broker.task(task_name="gift.recipient_check_in")(run_gift_check_in)


async def run_forget_gift_email(order_id: str) -> dict:
    """Drop a gift recipient's address that was never used (own session)."""
    return await _run_order_task(
        "gift.forget_recipient_email", fulfillment_service.forget_gift_email, order_id
    )


forget_gift_email = broker.task(task_name="gift.forget_recipient_email")(run_forget_gift_email)


async def run_release_held_orders(db: AsyncSession) -> dict:
    """Backstop sweep behind the per-order release. Flushes only; the caller owns the commit."""
    return await fulfillment_service.release_due(db)


async def run_release_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_release_held_orders(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.release_held_orders", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


release_held_orders = broker.task(task_name="sync.release_held_orders")(run_release_wrapper)


OUTBOX_RETENTION = timedelta(days=14)


async def run_purge_outbox(db: AsyncSession) -> dict:
    """The daily clean-up of data that should not be kept: finished outbox rows past retention
    (they hold rendered emails), search term counts past theirs, sync warnings read long ago and
    gift recipient audit records past GIFT_AUDIT_DAYS. Flushes only."""
    from core.config import search_log_retention_days, sync_warning_retention_days
    from domains.catalog import search_repository
    from domains.orders import repository as orders_repository

    return {
        "purged": await ops_service.purge_finished(db, OUTBOX_RETENTION),
        "search_terms_purged": await search_repository.purge_terms(db, search_log_retention_days()),
        "sync_warnings_purged": await ops_service.purge_read_warnings(
            db, datetime.now(UTC) - timedelta(days=sync_warning_retention_days())
        ),
        "gift_records_purged": await orders_repository.purge_gift_records(db, datetime.now(UTC)),
    }


async def run_purge_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_purge_outbox(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.purge_outbox", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


purge_outbox = broker.task(task_name="sync.purge_outbox")(run_purge_wrapper)


async def run_abandon_carts(db: AsyncSession) -> dict:
    """Mark active carts with items that nobody has touched for `CART_ABANDON_DAYS` as
    abandoned. Its items are kept and it returns when the customer next asks for one; its gift
    details are dropped. An idle empty cart is left as it is, but loses its gift details too.
    Flushes only; the caller owns the commit."""
    from core.config import cart_abandon_days
    from domains.orders import repository as orders_repository

    cutoff = datetime.now(UTC) - timedelta(days=cart_abandon_days())
    return {"abandoned": await orders_repository.mark_carts_abandoned(db, cutoff)}


async def run_abandon_carts_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_abandon_carts(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.abandon_carts", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


abandon_carts = broker.task(task_name="sync.abandon_carts")(run_abandon_carts_wrapper)


async def run_retire_event_products(db: AsyncSession) -> dict:
    """Delete the event products of admin-created orders that were fulfilled or cancelled at
    least `BULK_RETIRE_AFTER_DAYS` ago, here and at the print provider, and clear the design file
    addresses stored for those orders. Bounded, idempotent, flushes only; the caller owns the
    commit."""
    from domains.orders import bulk_retention

    return await bulk_retention.retire_event_products(db)


async def run_retire_event_products_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_retire_event_products(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session,
                "sync.retire_event_products",
                "sweep",
                f"{type(exc).__name__}: {exc}",
                {},
            )
            await session.commit()
            raise


retire_event_products = broker.task(task_name="sync.retire_event_products")(
    run_retire_event_products_wrapper
)


async def run_bulk_payment_reminders(db: AsyncSession) -> dict:
    """Queue the one reminder for each admin-created order its buyer has not paid for
    `BULK_PAYMENT_REMINDER_DAYS`. Bounded, idempotent, flushes only; the caller owns the commit."""
    from domains.orders import bulk_reminders

    return await bulk_reminders.run(db, datetime.now(UTC))


async def run_bulk_payment_reminders_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_bulk_payment_reminders(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.bulk_payment_reminders", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


bulk_payment_reminders = broker.task(task_name="sync.bulk_payment_reminders")(
    run_bulk_payment_reminders_wrapper
)


async def run_cart_reminders(db: AsyncSession) -> dict:
    """Queue the one reminder for each cart left alone for `CART_REMINDER_HOURS`. Bounded,
    idempotent, flushes only; the caller owns the commit."""
    from domains.orders import reminders

    return await reminders.run(db, datetime.now(UTC))


async def run_cart_reminders_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_cart_reminders(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.cart_reminders", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


cart_reminders = broker.task(task_name="sync.cart_reminders")(run_cart_reminders_wrapper)


async def run_review_requests(db: AsyncSession) -> dict:
    """Queue the review request and reminder emails that are due. Bounded, idempotent, flushes
    only; the caller owns the commit."""
    from domains.reviews import sweeps

    return await sweeps.run_requests(db, datetime.now(UTC))


async def run_review_requests_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_review_requests(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.review_requests", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


review_requests = broker.task(task_name="sync.review_requests")(run_review_requests_wrapper)


async def run_review_aggregates(db: AsyncSession) -> dict:
    """Check every product's rating counters against its approved reviews and repair drift."""
    from domains.reviews import sweeps

    return await sweeps.run_reconcile(db)


async def run_review_aggregates_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_review_aggregates(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.review_aggregates", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


review_aggregates = broker.task(task_name="sync.review_aggregates")(run_review_aggregates_wrapper)


async def run_prune_visits(db: AsyncSession) -> dict:
    """Delete anonymous visit tallies older than the 26 month retention window."""
    from domains.analytics import service as analytics_service

    return await analytics_service.prune_visits(db)


async def run_prune_visits_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_prune_visits(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.prune_visits", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


prune_visits = broker.task(task_name="sync.prune_visits")(run_prune_visits_wrapper)


async def run_wishlist_digest(db: AsyncSession) -> dict:
    """Queue this hour's "back in stock" emails for saved items. Does nothing outside Saturday
    10:00 to 15:59 UTC, so an hourly caller can run it every hour of the week. Bounded,
    idempotent, flushes only; the caller owns the commit."""
    from domains.wishlist import digest

    return await digest.run(db, datetime.now(UTC))


async def run_wishlist_digest_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_wishlist_digest(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.wishlist_digest", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


wishlist_digest = broker.task(task_name="sync.wishlist_digest")(run_wishlist_digest_wrapper)


async def run_expire_promotions(db: AsyncSession) -> dict:
    """Mark ended promotions and unused coupons past their expiry `expired`. Status only:
    nothing is deleted, and customers already see these as archived without waiting for it.
    Flushes only; the caller owns the commit."""
    from domains.promotions import service as promotions_service

    return await promotions_service.expire_due(db)


async def run_expire_promotions_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_expire_promotions(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.expire_promotions", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


expire_promotions = broker.task(task_name="sync.expire_promotions")(run_expire_promotions_wrapper)


async def run_promotion_rewards(db: AsyncSession) -> dict:
    """One pass of everything that finds customers for promotions: announcements, loyalty
    coupons, hidden finds and reminders. Bounded, idempotent, flushes only."""
    from domains.promotions import rewards

    return await rewards.run(db)


async def run_promotion_rewards_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_promotion_rewards(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.promotion_rewards", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


promotion_rewards = broker.task(task_name="sync.promotion_rewards")(run_promotion_rewards_wrapper)


async def run_notify_health(db: AsyncSession) -> dict:
    """Raise an error-level alert when emails keep failing. Failures are individually
    dead-lettered; this is what notices when they pile up (a revoked key, no credits left).
    Reads only; the caller owns the commit."""
    from core.config import notify_alert_threshold
    from core.logging import get_logger

    since = datetime.now(UTC) - timedelta(hours=1)
    failing = await ops_service.count_recent_failures(db, "notify.send_email", since)
    threshold = notify_alert_threshold()
    alert = failing >= threshold
    if alert:
        get_logger("paintacles.notify").error(
            "notify.failure_spike failing=%d threshold=%d window=1h", failing, threshold
        )
    return {"failing": failing, "threshold": threshold, "alert": alert}


async def run_notify_health_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_notify_health(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "sync.notify_health", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


notify_health = broker.task(task_name="sync.notify_health")(run_notify_health_wrapper)


async def run_image_renditions(db: AsyncSession) -> dict:
    """Resize pending product images (one batch; chains itself while work remains)."""
    from domains.catalog import image_service

    return await image_service.process_pending(db)


async def run_image_renditions_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_image_renditions(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session, "catalog.image_renditions", "sweep", f"{type(exc).__name__}: {exc}", {}
            )
            await session.commit()
            raise


image_renditions = broker.task(task_name="catalog.image_renditions")(run_image_renditions_wrapper)


async def run_image_cleanup(
    db: AsyncSession,
    image_id: str = "",
    keys: list[str] | None = None,
    attempt: int = 0,
) -> dict:
    """Delete the R2 objects a changed or removed image row no longer uses.

    The row guards a rebuild in flight: while it is pending, its new renditions may still
    be written, so wait (bounded) before checking references. Only exact keys the image
    pipeline owns are deleted, and only when no picture row still points at them. A
    storage failure is retried and then dead-lettered: leaving a file behind is safer
    than deleting one that is still used.
    """
    from domains.catalog import image_service
    from domains.catalog.models import ProductImage
    from shared.storage import r2
    from shared.storage.errors import StorageError

    keys = sorted(set(keys or []))
    if not keys:
        return {"deleted": 0, "kept": 0, "deferred": 0}

    row = None
    if image_id:
        try:
            row = await db.get(ProductImage, UUID(image_id))
        except ValueError:
            row = None
    if (
        row is not None
        and row.rendition_status == "pending"
        and row.rendition_attempts < image_service.MAX_ATTEMPTS
        and attempt < 10
    ):
        await ops_service.enqueue(
            db,
            image_service.CLEANUP_TASK,
            {"image_id": image_id, "keys": keys, "attempt": attempt + 1},
            dedupe_key=f"image-cleanup:{image_id}:wait:{attempt + 1}",
            run_at=datetime.now(UTC) + timedelta(seconds=image_service.CLEANUP_GRACE_SECONDS),
        )
        return {"deleted": 0, "kept": 0, "deferred": 1}

    deleted = kept = 0
    try:
        for key in keys:
            if await image_service.key_is_referenced(db, key):
                kept += 1
                continue
            await r2.adelete_object(key)
            deleted += 1
    except StorageError as exc:
        if attempt < 4:
            await ops_service.enqueue(
                db,
                image_service.CLEANUP_TASK,
                {"image_id": image_id, "keys": keys, "attempt": attempt + 1},
                dedupe_key=f"image-cleanup:{image_id}:retry:{attempt + 1}",
                run_at=datetime.now(UTC) + timedelta(seconds=60 * 2**attempt),
            )
            return {"deleted": deleted, "kept": kept, "deferred": 1, "error": str(exc)}
        raise
    return {"deleted": deleted, "kept": kept, "deferred": 0}


async def run_image_cleanup_wrapper(
    image_id: str = "", keys: list[str] | None = None, attempt: int = 0
) -> dict:
    from domains.catalog import image_service

    async with async_session_factory() as session:
        try:
            report = await run_image_cleanup(session, image_id, keys, attempt)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session,
                image_service.CLEANUP_TASK,
                image_id or "unknown",
                f"{type(exc).__name__}: {exc}",
                {"image_id": image_id, "keys": keys or [], "attempt": attempt},
            )
            await session.commit()
            raise


image_cleanup = broker.task(task_name="catalog.image_cleanup")(run_image_cleanup_wrapper)


async def run_recommendations_refresh(db: AsyncSession) -> dict:
    """Count newly paid orders, fold in views, rebuild trending, refresh stale similar lists.
    Bounded per run; each step fails alone (see domains/catalog/recommendation_jobs)."""
    from domains.catalog import recommendation_jobs

    return await recommendation_jobs.run_refresh(db)


async def run_recommendations_wrapper() -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_recommendations_refresh(session)
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session,
                "catalog.recommendations_refresh",
                "sweep",
                f"{type(exc).__name__}: {exc}",
                {},
            )
            await session.commit()
            raise


recommendations_refresh = broker.task(task_name="catalog.recommendations_refresh")(
    run_recommendations_wrapper
)


async def run_indexnow_submit(
    db: AsyncSession,
    product_id: str | None = None,
    url: str | None = None,
    urls: list[str] | None = None,
    **extra: object,
) -> dict:
    """Submit updated product URLs to the IndexNow protocol.

    Resolves the live product handle if product_id is given (verifying product is ACTIVE),
    combines with any explicit URLs, and posts to IndexNow. If a product was deactivated
    or archived while waiting in the outbox queue, it safely skips submission.
    """
    from uuid import UUID

    from domains.catalog import service as catalog_service
    from domains.catalog.models import ProductStatus
    from shared import indexnow

    target_urls: list[str] = list(urls or [])

    if product_id:
        try:
            product = await catalog_service.get_by_id(db, UUID(str(product_id)))
            if product.status == ProductStatus.ACTIVE:
                target_urls.append(catalog_service.product_public_url(product))
            else:
                log.info(
                    "Skipping IndexNow submission for product %s: status is %s",
                    product_id,
                    product.status,
                )
        except catalog_service.ProductNotFoundError, ValueError:
            log.warning("Product %s not found for IndexNow submission", product_id)
    elif url:
        target_urls.append(url)

    if not target_urls:
        return {"submitted": 0, "status": "skipped"}

    count = await indexnow.submit_urls(target_urls)
    return {"submitted": count, "urls": target_urls}


async def run_indexnow_submit_wrapper(
    product_id: str | None = None,
    url: str | None = None,
    urls: list[str] | None = None,
    **extra: object,
) -> dict:
    async with async_session_factory() as session:
        try:
            report = await run_indexnow_submit(
                session, product_id=product_id, url=url, urls=urls, **extra
            )
            await session.commit()
            return report
        except Exception as exc:
            await session.rollback()
            await ops_service.record_failure(
                session,
                "catalog.indexnow_submit",
                str(product_id or url or "batch"),
                f"{type(exc).__name__}: {exc}",
                {},
            )
            await session.commit()
            raise


indexnow_submit = broker.task(task_name="catalog.indexnow_submit")(run_indexnow_submit_wrapper)
