"""Taskiq broker. Retries come from SmartRetryMiddleware (bounded count,
delay with jitter and exponential backoff) — tasks themselves just raise
on transient failure and record permanent failure in the DB.
"""

import os

from taskiq.middlewares.smart_retry_middleware import SmartRetryMiddleware
from taskiq_redis import RedisAsyncResultBackend, RedisStreamBroker

broker = RedisStreamBroker(
    url=os.getenv("TASK_BROKER_URL", "redis://localhost:6379/0")
).with_result_backend(
    RedisAsyncResultBackend(redis_url=os.getenv("TASK_BROKER_URL", "redis://localhost:6379/0"))
)
broker.with_middlewares(
    SmartRetryMiddleware(
        default_retry_count=5,
        default_delay=30,
        use_jitter=True,
        use_delay_exponent=True,
        max_delay_exponent=600,
    )
)

# Task registration side effects: importing the worker only needs the
# broker, but the worker PROCESS needs every task registered on it.
# Importing here (after broker creation) keeps one registration path.
from workers.tasks import notify, relay, sync  # noqa: F401
