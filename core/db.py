"""Async DB session lifecycle.

Owner of engine/session factory only. Transaction boundaries belong to
services; repos use flush(), not commit().
"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from core.config import DATABASE_URL, DB_CONNECT_ARGS

engine = create_async_engine(DATABASE_URL, pool_pre_ping=True, connect_args=DB_CONNECT_ARGS)
async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession]:
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
