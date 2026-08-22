from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


@lru_cache
def get_engine(database_url: str, debug: bool = False) -> AsyncEngine:
    # echo stays off outside local debugging: query logs leak data.
    return create_async_engine(database_url, echo=debug, pool_pre_ping=True)


@lru_cache
def get_sessionmaker(database_url: str, debug: bool = False) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        get_engine(database_url, debug), expire_on_commit=False, autoflush=False
    )


async def session_scope(settings: Settings) -> AsyncIterator[AsyncSession]:
    """One session per unit of work, always closed. The API wraps this in a
    Depends; the worker calls it directly."""
    factory = get_sessionmaker(settings.database_url, settings.debug)
    async with factory() as session:
        yield session
