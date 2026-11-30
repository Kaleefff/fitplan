"""The API engine takes its pool from DB_POOL_SIZE, DB_MAX_OVERFLOW and DB_POOL_TIMEOUT (T-04).

No database is needed: creating an engine opens no connection.
"""

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.db.session import create_api_engine

POOL_VARIABLES = ("DB_POOL_SIZE", "DB_MAX_OVERFLOW", "DB_POOL_TIMEOUT")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in POOL_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, postgres_password=SecretStr("x"), **overrides)


@pytest.mark.anyio
async def test_engine_uses_the_configured_pool(clean_env: pytest.MonkeyPatch) -> None:
    engine = create_api_engine(_settings(db_pool_size=7, db_max_overflow=3, db_pool_timeout=2.5))
    try:
        pool = engine.pool
        assert pool.size() == 7
        assert pool._max_overflow == 3  # QueuePool has no public getter for the maximum
        assert pool.timeout() == 2.5
        assert pool._pre_ping is True
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_defaults_are_10_10_10(clean_env: pytest.MonkeyPatch) -> None:
    settings = _settings()
    assert (settings.db_pool_size, settings.db_max_overflow, settings.db_pool_timeout) == (
        10,
        10,
        10.0,
    )
    engine = create_api_engine(settings)
    try:
        assert engine.pool.size() == 10
        assert engine.pool._max_overflow == 10
    finally:
        await engine.dispose()


def test_pool_settings_come_from_the_environment(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("DB_POOL_SIZE", "4")
    clean_env.setenv("DB_MAX_OVERFLOW", "0")
    clean_env.setenv("DB_POOL_TIMEOUT", "2")
    settings = _settings()
    assert (settings.db_pool_size, settings.db_max_overflow, settings.db_pool_timeout) == (
        4,
        0,
        2.0,
    )
