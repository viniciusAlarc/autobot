from collections.abc import AsyncGenerator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings


@lru_cache
def get_engine() -> AsyncEngine:
    """Cria o engine assíncrono do PostgreSQL usando psycopg3."""
    settings = get_settings()
    return create_async_engine(
        settings.sqlalchemy_database_url,
        pool_pre_ping=True,
    )


@lru_cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=get_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
    )


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependência FastAPI que abre e fecha uma sessão assíncrona por requisição."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        yield session
