"""Scheduler entrypoint (worker mode): taskiq worker + TaskiqScheduler.

Run: `.venv/bin/python -m workers.scheduler` (needs Redis + DATABASE_URL).
Schedules are code (cron strings below), not dashboard state — reviewable,
diffable, and identical in every environment.
"""

import asyncio
import os

from taskiq import TaskiqScheduler
from taskiq_redis import ListRedisScheduleSource

from workers.taskiq_app import broker
from workers.tasks import notify, sync

_ = (notify, sync)

source = ListRedisScheduleSource(url=os.getenv("TASK_BROKER_URL", "redis://localhost:6379/0"))
scheduler = TaskiqScheduler(broker=broker, sources=[source])


async def main() -> None:
    await broker.startup()
    await scheduler.startup()
    # Webhook-miss backstop: reconcile non-terminal fulfillments hourly.
    await sync.reconcile_fulfillments.schedule_by_cron(source, "0 * * * *")
    try:
        await asyncio.Event().wait()
    finally:
        await scheduler.shutdown()
        await broker.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
