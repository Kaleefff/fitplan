"""Database errors through the real driver (api-rules.md "Conventions"): a value
PostgreSQL refuses is 422, an exhausted pool is 503 with Retry-After.

Uses the throwaway database of test_repositories; skipped without PostgreSQL.
"""

from collections.abc import Iterator

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import literal, select
from sqlalchemy.ext.asyncio import create_async_engine

from app.db.session import database_url
from app.main import create_app
from tests.conftest import FakeHealthChecker, make_settings
from tests.db.test_repositories import TEST_DB, migrated_db  # noqa: F401  (fixture)
from tests.fakes import fake_repositories


@pytest.fixture
def api(migrated_db) -> Iterator[TestClient]:  # noqa: F811
    url = database_url().set(database=TEST_DB)
    router = APIRouter()

    @router.get("/_test/nul")
    async def nul() -> dict:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection:
                await connection.execute(select(literal("a\x00b")))
        finally:
            await engine.dispose()
        return {}

    @router.get("/_test/pool")
    async def pool() -> dict:
        engine = create_async_engine(url, pool_size=1, max_overflow=0, pool_timeout=0.2)
        try:
            async with engine.connect(), engine.connect():
                pass
        finally:
            await engine.dispose()
        return {}

    app = create_app(
        settings=make_settings(),
        health_checker=FakeHealthChecker(),
        repositories=fake_repositories(),
    )
    app.include_router(router, prefix="/api/v1")
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_a_nul_refused_by_the_driver_is_422(api):
    response = api.get("/api/v1/_test/nul")

    assert response.status_code == 422
    assert response.json()["details"][0]["code"] == "invalid_value"


def test_an_exhausted_pool_is_503_with_retry_after(api):
    response = api.get("/api/v1/_test/pool")

    assert response.status_code == 503
    assert response.json()["code"] == "service_unavailable"
    assert response.headers["Retry-After"] == "1"
