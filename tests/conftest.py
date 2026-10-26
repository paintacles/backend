"""Pytest harness: file SQLite (default) or Postgres, per-test savepoint rollback, ASGI client.

Set PAINT_TEST_DB_URL=postgresql+asyncpg://... to run the whole suite against Postgres
(row locks, native enums, CHECK constraints, JSONB): CI-grade validation of what SQLite
cannot prove. The default stays zero-setup SQLite.

Each test gets a session inside an outer transaction that always rolls
back — tests never see each other's rows. get_db is overridden wholesale
(no commit smuggled in from main's dependency).
"""

import os

os.makedirs("/tmp/opencode", exist_ok=True)
# Hermetic: never inherit a developer's `.env` (it carries live provider credentials and a real
# database URL). core/env_file.py reads it by default; the suite starts from a clean slate.
os.environ["PAINT_DOTENV"] = "0"
_TEST_URL = os.environ.get("PAINT_TEST_DB_URL", "sqlite+aiosqlite:////tmp/opencode/paint_pytest.db")
_IS_SQLITE = _TEST_URL.startswith("sqlite")
os.environ["DATABASE_URL"] = _TEST_URL
os.environ["SECRET_KEY"] = "pytest-only-secret-padded-to-32-bytes"
# The suite must not depend on the shell it runs in. With the real Printify credentials exported,
# the webhook gate demands a signature the tests never send (401), and a test that forgets to
# stub the adapter would call the live API with a real token. Tests that need them set them.
for _name in ("PRINTIFY_API_TOKEN", "PRINTIFY_WEBHOOK_SECRET", "PRINTIFY_SHOP_ID"):
    os.environ.pop(_name, None)

import pytest_asyncio

pytest_plugins = ("tests.image_support",)


def _engine():
    """Test engine using SQLAlchemy's documented pysqlite SAVEPOINT recipe.

    Without it pysqlite autocommits around SAVEPOINT/RELEASE, so a service-level
    session.commit() (payments commits its durable intent before calling the PSP)
    would really commit and leak rows between tests.
    """
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(_TEST_URL)
    if not _IS_SQLITE:
        return engine

    @event.listens_for(engine.sync_engine, "connect")
    def _no_autobegin(dbapi_connection, _record):
        dbapi_connection.isolation_level = None

    @event.listens_for(engine.sync_engine, "begin")
    def _explicit_begin(conn):
        conn.exec_driver_sql("BEGIN")

    return engine


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _schema():
    from sqlalchemy.ext.asyncio import create_async_engine

    # Import every model module first: metadata only knows what is imported
    # (same rule as alembic/env.py MODELS_MODULES).
    import domains.admin.models
    import domains.analytics.models
    import domains.billing.models
    import domains.catalog.artwork_models
    import domains.catalog.models
    import domains.catalog.recommendation_models
    import domains.catalog.search_index  # the Postgres search columns ride on create_all
    import domains.customers.models
    import domains.fulfillment.models
    import domains.inventory.models
    import domains.notify.models
    import domains.ops.models
    import domains.orders.models
    import domains.payments.models
    import domains.promotions.models
    import domains.quotes.models
    import domains.reviews.models
    import domains.webhooks.models
    import domains.wishlist.models  # noqa: F401
    from core.base import Base

    if _IS_SQLITE:
        try:
            os.remove("/tmp/opencode/paint_pytest.db")
        except FileNotFoundError:
            pass
    engine = create_async_engine(_TEST_URL)
    async with engine.begin() as conn:
        if not _IS_SQLITE:
            await conn.run_sync(Base.metadata.drop_all)  # clean slate incl. native enums
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest_asyncio.fixture
async def db():
    from sqlalchemy.ext.asyncio import AsyncSession

    engine = _engine()
    async with engine.connect() as conn:
        txn = await conn.begin()
        session = AsyncSession(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        )  # expire_on_commit=False mirrors core.db.async_session_factory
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
        json={
            "email": email,
            "password": "correct-horse-12",
            "phone": "+14155550100",
            "first_name": "Ada",
            "last_name": "Lovelace",
        },
    )
    assert r.status_code == 201, r.text[:200]
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest_asyncio.fixture
async def admin_headers(db):
    from tests.support import ADMIN_ID, add_admin

    _, headers = await add_admin(db, email="pytest-admin@example.com", admin_id=ADMIN_ID)
    return headers


def pytest_configure(config):
    _ = config
    import logging

    logging.disable(logging.CRITICAL)


@pytest_asyncio.fixture(autouse=True)
async def _fresh_payment_provider():
    """Every test starts with a clean in-memory TestProvider and leaves none behind."""
    from domains.payments import registry
    from domains.payments.providers import TestProvider

    registry.set_provider(TestProvider())
    yield
    registry.set_provider(None)


@pytest_asyncio.fixture
async def scripted(_fresh_payment_provider):
    from domains.payments import registry
    from tests.support import ScriptedProvider

    provider = ScriptedProvider()
    registry.set_provider(provider)
    return provider


@pytest_asyncio.fixture(autouse=True)
async def _fulfillment_adapters(monkeypatch):
    """No test reaches a real provider: every name resolves to the in-memory TestAdapter
    (tests that need another adapter patch `registry.get` themselves), and the shipping
    quote cache and the adapter's knobs start clean."""
    from domains.fulfillment import shipping
    from domains.fulfillment.adapters import registry
    from domains.fulfillment.adapters.test_adapter import TestAdapter

    monkeypatch.setattr(registry, "get", lambda name: TestAdapter())
    # No production hold by default, so tests that route an order can do so at once; the
    # hold's own tests set ORDER_HOLD_MINUTES themselves.
    monkeypatch.setenv("ORDER_HOLD_MINUTES", "0")
    # Checkout does not ask for a confirmed email unless a test says so (test_account_security).
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "false")
    shipping.clear_cache()
    TestAdapter.reset_shipping()
    yield
    shipping.clear_cache()
    TestAdapter.reset_shipping()


@pytest_asyncio.fixture(autouse=True)
async def _no_artwork_downloads(monkeypatch):
    """No test downloads from Printify: the artwork fetch fails like an unreachable host
    (tests of the artwork sync patch `_fetch_artwork` themselves)."""
    from domains.catalog import printify_sync

    async def unreachable(url, declared_type):
        raise ValueError("artwork downloads are off in tests")

    monkeypatch.setattr(printify_sync, "_fetch_artwork", unreachable)


@pytest_asyncio.fixture(autouse=True)
async def _rate_limits_off():
    """Rate limits are in-process and keyed by IP; tests that fire many requests would
    trip them. Tests of the limits themselves re-enable via the `rate_limits_on` fixture."""
    from core.rate_limit import limiter, shared_limiter

    previous = limiter.enabled, shared_limiter.enabled
    limiter.enabled = shared_limiter.enabled = False
    yield
    limiter.enabled, shared_limiter.enabled = previous


@pytest_asyncio.fixture
async def rate_limits_on():
    from core.rate_limit import limiter, shared_limiter

    limiter.enabled = shared_limiter.enabled = True
    await limiter.reset()
    await shared_limiter.reset()
    yield
    await limiter.reset()
    await shared_limiter.reset()
    limiter.enabled = shared_limiter.enabled = False
