"""Engines hide bound parameters in error text, so a failed query never logs an email (T-08).

No database is needed: the sync engine is checked on SQLite, the API engine by its flag.
"""

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.db.session import create_api_engine, create_sync_engine

EMAIL = "ann.smith@example.com"


def test_a_failed_statement_does_not_carry_its_parameters():
    engine = create_sync_engine("sqlite://")
    try:
        with engine.connect() as db, pytest.raises(OperationalError) as raised:
            db.execute(text("SELECT id FROM no_such_table WHERE email = :email"), {"email": EMAIL})
    finally:
        engine.dispose()

    message = str(raised.value)
    assert EMAIL not in message
    assert "SQL parameters hidden" in message


@pytest.mark.anyio
async def test_the_api_engine_hides_parameters_too():
    engine = create_api_engine(Settings(_env_file=None, postgres_password=SecretStr("x")))
    try:
        assert engine.sync_engine.hide_parameters is True
    finally:
        await engine.dispose()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
