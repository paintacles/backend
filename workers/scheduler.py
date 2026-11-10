"""Scheduler entrypoint (worker mode): taskiq worker + TaskiqScheduler.

Run: `.venv/bin/python -m workers.scheduler` (needs Redis + DATABASE_URL).
Schedules are code (cron strings below), not dashboard state — reviewable,
diffable, and identical in every environment.
"""

import asyncio

from taskiq import TaskiqScheduler
from taskiq_redis import ListRedisScheduleSource

from workers.taskiq_app import BROKER_URL, broker
from workers.tasks import notify, relay, sync

_ = (notify, relay, sync)

source = ListRedisScheduleSource(url=BROKER_URL)
scheduler = TaskiqScheduler(broker=broker, sources=[source])


async def main() -> None:
    await broker.startup()
    await scheduler.startup()
    # Webhook-miss backstop: reconcile non-terminal fulfillments hourly.
    await sync.reconcile_fulfillments.schedule_by_cron(source, "0 * * * *")
    # Printify availability sweep: flags + inventory levels every 15 min.
    # Serverless mirror: POST /internal/sync/printify-availability.
    await sync.printify_availability.schedule_by_cron(source, "*/15 * * * *")
    # Printify shipping rates (fallback for live quotes): refreshed daily, a few pairs a run.
    # Serverless mirror: POST /internal/sync/printify-shipping.
    await sync.printify_shipping.schedule_by_cron(source, "0 3 * * *")
    # Backstop for the per-order release task (primary path: the outbox row written when
    # payment is confirmed). Serverless mirror: POST /internal/sync/release-held-orders.
    await sync.release_held_orders.schedule_by_cron(source, "*/15 * * * *")
    # Resize any product image still waiting (primary path: kicked when images are added).
    # Serverless mirror: POST /internal/sync/image-renditions.
    await sync.image_renditions.schedule_by_cron(source, "*/10 * * * *")
    # Finished outbox rows (rendered emails) are deleted after two weeks.
    # Serverless mirror: POST /internal/sync/purge-outbox.
    await sync.purge_outbox.schedule_by_cron(source, "0 4 * * *")
    # Event products of admin-created orders are deleted (here and at the print provider) with
    # their design file addresses BULK_RETIRE_AFTER_DAYS after the order is fulfilled or
    # cancelled. Daily is enough for a delay counted in days.
    # Serverless mirror: POST /internal/sync/retire-event-products.
    await sync.retire_event_products.schedule_by_cron(source, "20 5 * * *")
    # Buyers of unpaid admin-created orders get one reminder after BULK_PAYMENT_REMINDER_DAYS.
    # Daily, in the buyer's daytime. Serverless mirror: POST /internal/sync/bulk-payment-reminders.
    await sync.bulk_payment_reminders.schedule_by_cron(source, "40 17 * * *")
    # Carts nobody has touched for CART_ABANDON_DAYS are marked abandoned (items kept, gift dropped).
    # Serverless mirror: POST /internal/sync/abandon-carts.
    await sync.abandon_carts.schedule_by_cron(source, "30 4 * * *")
    # Ended promotions and unused coupons past their expiry are marked expired (status only).
    # Serverless mirror: POST /internal/sync/expire-promotions.
    await sync.expire_promotions.schedule_by_cron(source, "45 4 * * *")
    # One reminder email for each cart left alone for CART_REMINDER_HOURS (promotional opt-in
    # only, no offer). Serverless mirror: POST /internal/sync/cart-reminders.
    await sync.cart_reminders.schedule_by_cron(source, "10,40 * * * *")
    # Review request emails (a week after delivery) and the one reminder. Daily is enough: the
    # window is 60 days. Serverless mirror: POST /internal/sync/review-requests.
    await sync.review_requests.schedule_by_cron(source, "30 9 * * *")
    # Rating counters are checked against the approved reviews and repaired if they drifted.
    # Serverless mirror: POST /internal/sync/review-aggregates.
    await sync.review_aggregates.schedule_by_cron(source, "15 4 * * *")
    # Anonymous visit tallies older than 26 months are deleted.
    # Serverless mirror: POST /internal/sync/prune-visits.
    await sync.prune_visits.schedule_by_cron(source, "40 4 * * *")
    # Weekly "back in stock" email for wishlists: hourly through Saturday morning and early
    # afternoon UTC, a bounded batch each hour, so a large audience is spread over six hours.
    # Serverless mirror: POST /internal/sync/wishlist-digest (call it hourly; it is a no-op
    # outside the window).
    await sync.wishlist_digest.schedule_by_cron(source, "20 10-15 * * 6")
    # Loyalty coupons, hidden finds, promotion announcements and reminders. Bounded batches, so
    # a large audience is reached over several runs. Serverless mirror:
    # POST /internal/sync/promotion-rewards.
    await sync.promotion_rewards.schedule_by_cron(source, "3,18,33,48 * * * *")
    # Recommendations: count newly paid orders, fold in views, rebuild trending, refresh stale
    # similar lists. Bounded per run; minutes chosen to miss the :00/:15 sweeps above.
    # Serverless mirror: POST /internal/sync/recommendations.
    await sync.recommendations_refresh.schedule_by_cron(source, "7,37 * * * *")
    # Email failure check: alert when failed sends pile up (revoked key, no credits).
    # Serverless mirror: POST /internal/sync/notify-health.
    await sync.notify_health.schedule_by_cron(source, "5 * * * *")
    # Payment/refund reconcile: webhook-miss backstop every 10 min.
    # Serverless mirror: POST /internal/sync/reconcile-payments.
    await sync.reconcile_payments.schedule_by_cron(source, "*/10 * * * *")
    # Outbox pump: relay due rows to Redis every minute (worker mode).
    await relay.relay_outbox.schedule_by_cron(source, "* * * * *")
    try:
        await asyncio.Event().wait()
    finally:
        await scheduler.shutdown()
        await broker.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
