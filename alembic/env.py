"""Alembic environment: async engine, single Base, ordered model registration.

Principles applied:
- Normalization: one metadata (core.base.Base) — every domain registers here.
- Invariant preservation: DATABASE_URL is resolved in exactly one place
  (core/config.py). env.py loads `.env` through core/env_file.py first, the
  same loader the app uses, so a bare `alembic` command sees the same values.
- Fail fast: real import errors in domain models raise; only genuinely
  absent (not-yet-built) slices are skipped.
"""

import asyncio
import importlib
import importlib.util
import os
import sys
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.env_file import load_env_file

# The app's env comes from the shell or the deployment, and `.env` fills the gaps (never
# overriding either). Loading it explicitly keeps this file honest: alembic reads settings
# below, and a fresh terminal must not silently fall back to the localhost URL in alembic.ini.
load_env_file()

from core.base import Base
from core.config import DATABASE_URL, DB_CONNECT_ARGS

# Explicit registration order. Preserved as slices land; autogenerate
# diffs depend on every built slice being imported here exactly once.
MODELS_MODULES: tuple[str, ...] = (
    "domains.admin.models",
    "domains.catalog.models",
    "domains.catalog.artwork_models",
    "domains.catalog.recommendation_models",
    "domains.customers.models",
    "domains.inventory.models",
    "domains.notify.models",
    "domains.ops.models",
    "domains.orders.models",
    "domains.promotions.models",  # after orders: grants and redemptions FK orders
    "domains.payments.models",
    "domains.billing.models",  # after payments: credit_notes FK payment_transactions
    "domains.fulfillment.models",
    "domains.webhooks.models",
    "domains.reviews.models",  # after orders and catalog: it references both
    "domains.wishlist.models",  # after catalog and customers: it references both
    "domains.quotes.models",  # after catalog and customers: it references both
    "domains.analytics.models",  # references nothing
)


def _register_models() -> None:
    for module in MODELS_MODULES:
        if importlib.util.find_spec(module) is None:
            continue  # slice not built yet
        importlib.import_module(module)


config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# DATABASE_URL is resolved in exactly one place (core/config.py): the plain-and-libpq
# spelling providers hand out becomes the asyncpg scheme here, and libpq keywords
# (sslmode, channel_binding) are translated into connect args for the driver.
config.set_main_option("sqlalchemy.url", DATABASE_URL)

_register_models()
target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    """Product search's generated columns and indexes exist only in PostgreSQL and are not on
    the ORM model (domains/catalog/search_index.py); without this autogenerate would try to
    drop them."""
    from domains.catalog import search_index

    generated_column = type_ == "column" and name in search_index.GENERATED_COLUMNS
    generated_index = type_ == "index" and name in search_index.GENERATED_INDEXES
    return not (reflected and (generated_column or generated_index))


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=DB_CONNECT_ARGS,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
