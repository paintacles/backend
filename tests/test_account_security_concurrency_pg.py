"""One refresh token, two simultaneous refreshes: exactly one wins (real Postgres only)."""

import asyncio
import os
import uuid

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.customers import account_service
from domains.customers.errors import InvalidRefreshTokenError
from domains.customers.models import Customer

URL = os.environ.get("PAINT_TEST_DB_URL", "")

pytestmark = pytest.mark.skipif(not URL.startswith("postgresql"), reason="needs Postgres")


async def test_concurrent_refresh_has_a_single_winner():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        customer = Customer(
            email=f"rot-{uuid.uuid4().hex[:8]}@example.com", password_hash="x", phone="+14155550100"
        )
        s.add(customer)
        await s.flush()
        tokens = await account_service.start_session(s, customer.id)
        await s.commit()
        customer_id = customer.id

    async def attempt() -> str:
        async with factory() as session:
            try:
                await account_service.refresh_session(session, tokens.refresh_token)
                await session.commit()
                return "won"
            except InvalidRefreshTokenError:
                await session.rollback()
                return "refused"

    try:
        results = await asyncio.gather(*[attempt() for _ in range(6)])
        assert sorted(results) == ["refused"] * 5 + ["won"]
    finally:
        async with factory() as s:
            await s.execute(delete(Customer).where(Customer.id == customer_id))
            await s.commit()
        await engine.dispose()
