"""Engines and sessions (D17: psycopg 3, async in the API, sync in Alembic and scripts)."""

from functools import lru_cache

from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings


def database_url(settings: Settings | None = None) -> URL:
    """SQLAlchemy URL built from the same settings as the rest of the backend.

    URL.create escapes the password, so special characters in .env are safe.
    """
    settings = settings or get_settings()
    return URL.create(
        "postgresql+psycopg",
        username=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_db,
    )


def create_sync_engine(url: URL | str | None = None) -> Engine:
    """Engine for Alembic, seed loaders and scripts."""
    return create_engine(url or database_url(), pool_pre_ping=True)


def create_api_engine(settings: Settings | None = None) -> AsyncEngine:
    """Async engine with the pool of DB_POOL_SIZE, DB_MAX_OVERFLOW and DB_POOL_TIMEOUT.

    Each worker process has its own pool, so a deployment must keep
    workers x (DB_POOL_SIZE + DB_MAX_OVERFLOW) <= Postgres max_connections (default 100)
    minus about 10 reserved for the scheduler, migrations and psql (docs/load_test.md).
    """
    settings = settings or get_settings()
    return create_async_engine(
        database_url(settings),
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout,
    )


@lru_cache
def get_async_engine() -> AsyncEngine:
    """Process-wide engine for the API and the scheduler."""
    return create_api_engine()


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_async_engine(), expire_on_commit=False)
