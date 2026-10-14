"""Pytest harness: file SQLite, per-test savepoint rollback, ASGI client.

Each test gets a session inside an outer transaction that always rolls
back — tests never see each other's rows. get_db is overridden wholesale
(no commit smuggled in from main's dependency).
"""

import os

os.makedirs("/tmp/opencode", exist_ok=True)
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:////tmp/opencode/paint_pytest.db"
os.environ["SECRET_KEY"] = "pytest-only-secret-padded-to-32-bytes"

import pytest_asyncio

_TEST_URL = "sqlite+aiosqlite:////tmp/opencode/paint_pytest.db"


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _schema():
    from sqlalchemy.ext.asyncio import create_async_engine

    # Import every model module first: metadata only knows what is imported
    # (same rule as alembic/env.py MODELS_MODULES).
    import domains.billing.models
    import domains.catalog.artwork_models
    import domains.catalog.models
    import domains.customers.models
    import domains.fulfillment.models
    import domains.inventory.models
    import domains.notify.models
    import domains.ops.models
    import domains.orders.models
    import domains.payments.models
    import domains.webhooks.models  # noqa: F401
    from core.base import Base

    try:
        os.remove("/tmp/opencode/paint_pytest.db")
    except FileNotFoundError:
        pass
    engine = create_async_engine(_TEST_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest_asyncio.fixture
async def db():
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    engine = create_async_engine(_TEST_URL)
    async with engine.connect() as conn:
        txn = await conn.begin()
        session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
        yield session
        await session.close()
        await txn.rollback()
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db):
    import httpx2

    from core.db import get_db
    from main import app

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def customer_headers(client):
    import uuid

    email = f"t-{uuid.uuid4().hex[:8]}@example.com"
    r = await client.post(
        "/api/v1/customers/register",
        json={"email": email, "password": "correct-horse-12"},
    )
    assert r.status_code == 201, r.text[:200]
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest_asyncio.fixture
async def admin_headers():
    from core.security import Role, issue_token

    return {"Authorization": f"Bearer {issue_token('pytest-admin', Role.ADMIN)}"}


def pytest_configure(config):
    _ = config
    import logging

    logging.disable(logging.CRITICAL)
