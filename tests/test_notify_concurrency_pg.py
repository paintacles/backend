"""Simultaneous senders and feedback events (real Postgres only: SQLite cannot race)."""

import asyncio
import os
import uuid

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.notify import service
from domains.notify.models import EmailSuppression, NotificationLog, SuppressionReason

URL = os.environ.get("PAINT_TEST_DB_URL", "")

pytestmark = pytest.mark.skipif(not URL.startswith("postgresql"), reason="needs Postgres")


async def test_six_senders_of_one_key_produce_exactly_one_winner():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    key = f"race-{uuid.uuid4().hex}"

    async def attempt() -> bool:
        async with factory() as session:
            won = await service.should_send(session, "email", key)
            await asyncio.sleep(0.05)  # hold the claim open so the others really collide
            await session.commit()
            return won

    try:
        results = await asyncio.gather(*[attempt() for _ in range(6)])
        assert sorted(results) == [False] * 5 + [True]
        async with factory() as s:
            assert (
                await s.scalar(
                    select(func.count())
                    .select_from(NotificationLog)
                    .where(NotificationLog.dedupe_key == key)
                )
                == 1
            )
    finally:
        async with factory() as s:
            await s.execute(delete(NotificationLog).where(NotificationLog.dedupe_key == key))
            await s.commit()
        await engine.dispose()


async def test_six_bounce_events_for_one_address_leave_one_suppression():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    email = f"race-{uuid.uuid4().hex[:8]}@example.com"

    async def attempt() -> bool:
        async with factory() as session:
            created = await service.suppress(session, email, SuppressionReason.HARD_BOUNCE, None)
            await session.commit()
            return created

    try:
        results = await asyncio.gather(*[attempt() for _ in range(6)])
        assert results.count(True) == 1
        async with factory() as s:
            assert (
                await s.scalar(
                    select(func.count())
                    .select_from(EmailSuppression)
                    .where(EmailSuppression.email == email)
                )
                == 1
            )
    finally:
        async with factory() as s:
            await s.execute(delete(EmailSuppression).where(EmailSuppression.email == email))
            await s.commit()
        await engine.dispose()
