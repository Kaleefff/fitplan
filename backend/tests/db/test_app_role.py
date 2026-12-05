"""The application role of the backend and the scheduler (M1; setup.md "Database roles").

It logs in to the migrated database (POSTGRES_DB) as POSTGRES_APP_USER, which
database/postgres-init/01_app_role.sh created (CI runs it before the migrations). Skipped
when PostgreSQL is not reachable or the APP variables are not set; it fails when the owner
can log in but the application role cannot, so a missing role is not hidden by a skip.
Every write is rolled back.
"""

from collections.abc import Iterator

import pytest
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.core.config import REPO_ROOT
from app.db.session import database_url
from tests.db.conftest import PROBE_CONNECT_ARGS

INSUFFICIENT_PRIVILEGE = "42501"


class AppRoleSettings(BaseSettings):
    """Only the tests read these; the backend gets them as POSTGRES_USER (docker-compose)."""

    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    postgres_app_user: str = ""
    postgres_app_password: SecretStr = SecretStr("")


@pytest.fixture(scope="module")
def app_db() -> Iterator[Connection]:
    owner = create_engine(database_url(), connect_args=PROBE_CONNECT_ARGS)
    try:
        with owner.connect():
            pass
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable: run docker compose up -d")
    finally:
        owner.dispose()

    role = AppRoleSettings()
    if not role.postgres_app_user or not role.postgres_app_password.get_secret_value():
        pytest.skip("POSTGRES_APP_USER and POSTGRES_APP_PASSWORD are not set (.env.example)")

    url = database_url().set(
        username=role.postgres_app_user, password=role.postgres_app_password.get_secret_value()
    )
    engine = create_engine(url, connect_args=PROBE_CONNECT_ARGS)
    try:
        with engine.connect() as connection:
            yield connection
    except OperationalError as exc:
        pytest.fail(
            f"the owner logs in but {role.postgres_app_user} cannot ({type(exc.orig).__name__}):"
            " run scripts/db_app_roles.sh (setup.md 'Database roles')"
        )
    finally:
        engine.dispose()


def _sqlstate(raised: pytest.ExceptionInfo[ProgrammingError]) -> str | None:
    return getattr(raised.value.orig, "sqlstate", None)


def test_the_app_role_has_no_admin_attributes(app_db):
    row = app_db.execute(
        text(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls"
            " FROM pg_roles WHERE rolname = current_user"
        )
    ).one()
    app_db.rollback()

    assert tuple(row) == (False, False, False, False, False)


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE app_role_probe (id int)",
        "TRUNCATE app_user",
        "ALTER TABLE app_user ADD COLUMN app_role_probe int",
        "DROP TABLE app_user",
    ],
)
def test_the_app_role_cannot_change_the_schema(app_db, statement):
    with pytest.raises(ProgrammingError) as raised:
        app_db.execute(text(statement))
    app_db.rollback()

    assert _sqlstate(raised) == INSUFFICIENT_PRIVILEGE


def test_the_app_role_can_insert_read_update_and_delete_app_user(app_db):
    try:
        user_id = app_db.execute(
            text(
                "INSERT INTO app_user (email, password_hash, name, surname)"
                " VALUES ('app-role-probe@example.com', NULL, 'App', 'Role') RETURNING id"
            )
        ).scalar_one()
        app_db.execute(text("UPDATE app_user SET name = 'Probe' WHERE id = :id"), {"id": user_id})
        name = app_db.execute(
            text("SELECT name FROM app_user WHERE id = :id"), {"id": user_id}
        ).scalar_one()
        deleted = app_db.execute(text("DELETE FROM app_user WHERE id = :id"), {"id": user_id})

        assert name == "Probe"
        assert deleted.rowcount == 1
    finally:
        app_db.rollback()
