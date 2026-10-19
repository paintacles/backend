"""Dev-only notifications check (scratch SQLite). Template rendering,
dedupe ledger (send once, replay skipped), task entrypoint with TestNotifier.
Run with venv python.
"""

import asyncio
import os
import sys

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_notify_check.db"
os.environ["NOTIFY_PROVIDER"] = "test"
try:
    os.remove("/tmp/opencode/paint_notify_check.db")
except FileNotFoundError:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import domains.ops.models  # noqa: F401  (the send task clears resolved dead letters)
from core.base import Base
from core.db import async_session_factory, engine
from domains.notify import service as notify_service
from domains.notify.rendering import render
from shared.notify import TestNotifier, notifier_from_env

failures = []


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


async def main() -> None:
    subject, html, text = render(
        "order_confirmation", {"order_number": "P-1", "name": "<Ama>", "total": "7250"}
    )
    check(
        "template renders + escapes",
        subject == "Payment received for order P-1" and "&lt;Ama&gt;" in html,
        subject,
    )
    try:
        render("nope", {})
        check("unknown template rejected", False)
    except ValueError:
        check("unknown template rejected", True)

    port = notifier_from_env()
    check("test provider default", isinstance(port, TestNotifier))

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with async_session_factory() as session:
        ref1 = await notify_service.send_email(
            session,
            port,
            dedupe_key="order:P-1:confirmation",
            to_email="a@example.com",
            to_name="A",
            subject=subject,
            html=html,
            text=text,
        )
        await session.commit()
        ref2 = await notify_service.send_email(
            session,
            port,
            dedupe_key="order:P-1:confirmation",
            to_email="a@example.com",
            to_name="A",
            subject=subject,
            html=html,
            text=text,
        )
        await session.commit()
    check("first send returns ref", ref1 == "test_1", ref1)
    check("replay skipped", ref2 is None)
    check("vendor hit once", len(port.sent) == 1, len(port.sent))

    # Task entrypoint (plain function under the taskiq wrapper): new key
    # sends through the worker session path, same key skips.
    from workers.tasks.notify import run_send_email

    out1 = await run_send_email("order:P-1:shipped", "a@example.com", "A", "s", "<p>x</p>", "x")
    check("task sends new key", out1.get("sent") is True, out1)
    out2 = await run_send_email("order:P-1:shipped", "a@example.com", "A", "s", "<p>x</p>", "x")
    check("task skips replay", out2.get("sent") is False, out2)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL NOTIFY CHECKS PASSED")
