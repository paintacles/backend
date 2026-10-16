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
