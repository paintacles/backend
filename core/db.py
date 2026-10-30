"""Async DB session lifecycle.

Owner of engine/session factory only. Transaction boundaries belong to
services; repos use flush(), not commit().
"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core.config import DATABASE_URL, DB_CONNECT_ARGS

# hide_parameters: a failed statement's error text (which the logs now carry) names the SQL but
# not the values bound to it, so emails and addresses stay out of the log.
# poolclass=NullPool: serverless instances (Vercel) freeze in memory between requests;
# NullPool ensures connections close immediately after each request rather than idling
# and exhausting the database's connection limit across warm instances.
engine = create_async_engine(
    DATABASE_URL, poolclass=NullPool, connect_args=DB_CONNECT_ARGS, hide_parameters=True
)
async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession]:
    """Yield an async database session for the request scope, committing on success or rolling back on error."""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
