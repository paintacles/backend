"""Taskiq broker. Retries come from SmartRetryMiddleware (bounded count,
delay with jitter and exponential backoff) — tasks themselves just raise
on transient failure and record permanent failure in the DB.

A task is retried only if it opts in with `retry_on_error=True` (default_retry_label is off, so
the sweeps, which run again on their own schedule, are not retried on top of it). A task that
should survive a transient failure and forgets the label is never retried and silently loses
its work: see notify.send_email.
"""

from taskiq.middlewares.smart_retry_middleware import SmartRetryMiddleware
from taskiq_redis import RedisAsyncResultBackend, RedisStreamBroker

from core.boot import run_boot_checks
from core.config import broker_url

run_boot_checks()  # the worker is its own process: same refusal to start misconfigured

BROKER_URL = broker_url()  # the one place the queue's Redis URL (and its default) is decided

broker = RedisStreamBroker(url=BROKER_URL).with_result_backend(
    RedisAsyncResultBackend(redis_url=BROKER_URL)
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
