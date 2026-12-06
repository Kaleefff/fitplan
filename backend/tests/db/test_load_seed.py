"""Load-test users seed (app/db/load_seed.py; T-04).

Uses its own throwaway database (fitplan_load_seed_test), migrated and loaded with the
reference seed, created and dropped like test_demo_seed.py; skipped when PostgreSQL is not
reachable. Runs with --users 3 --weeks 1.
"""

from collections import Counter
from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

from app.core.security import verify_password
from app.db import demo_seed, load_seed
from app.db.demo_seed import PERSONAS, PERSONAS_BY_SLUG
from app.db.load_seed import LoadSeedResult, generate_user, seed
from app.db.seed import load
from app.db.session import database_url
from tests.conftest import make_settings
from tests.db.conftest import PROBE_CONNECT_ARGS, delete_users
from tests.db.test_migrations import run_alembic

TEST_DB = "fitplan_load_seed_test"
TODAY = date(2026, 11, 24)
USERS = 3
WEEKS = 1
ROUNDS = 4  # bcrypt cost of the tests

# Rows per table owned by a user; every table load_seed writes
COUNT_SQL = {
    "app_user": "SELECT count(*) FROM app_user WHERE id = :u",
    "user_profile": "SELECT count(*) FROM user_profile WHERE user_id = :u",
    "training_plan": "SELECT count(*) FROM training_plan WHERE user_id = :u",
    "training_session": "SELECT count(*) FROM training_session s"
    " JOIN training_plan p ON p.id = s.training_plan_id WHERE p.user_id = :u",
    "session_exercise": "SELECT count(*) FROM session_exercise e"
    " JOIN training_session s ON s.id = e.training_session_id"
    " JOIN training_plan p ON p.id = s.training_plan_id WHERE p.user_id = :u",
    "diet_plan": "SELECT count(*) FROM diet_plan WHERE user_id = :u",
    "body_metrics": "SELECT count(*) FROM body_metrics WHERE user_id = :u",
    "workout_log": "SELECT count(*) FROM workout_log WHERE user_id = :u",
    "workout_log_exercise": "SELECT count(*) FROM workout_log_exercise e"
    " JOIN workout_log w ON w.id = e.workout_log_id WHERE w.user_id = :u",
    "workout_set": "SELECT count(*) FROM workout_set s"
    " JOIN workout_log_exercise e ON e.id = s.workout_log_exercise_id"
    " JOIN workout_log w ON w.id = e.workout_log_id WHERE w.user_id = :u",
    "nutrition_log": "SELECT count(*) FROM nutrition_log WHERE user_id = :u",
}


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    admin = create_engine(
        database_url().set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args=PROBE_CONNECT_ARGS,
    )
    try:
        with admin.connect():
            pass
    except OperationalError:
        admin.dispose()
        pytest.skip("PostgreSQL is not reachable: run docker compose up -d")

    def recreate(create: bool) -> None:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
            if create:
                connection.execute(text(f"CREATE DATABASE {TEST_DB}"))

    recreate(create=True)
    test_engine = create_engine(database_url().set(database=TEST_DB))
    run_alembic(test_engine, "upgrade", "head")
    with test_engine.begin() as connection:
        load(connection)
    yield test_engine
    test_engine.dispose()
    recreate(create=False)
    admin.dispose()


@pytest.fixture
def db(engine: Engine) -> Engine:
    with engine.begin() as connection:
        delete_users(connection)
    return engine


def run(engine: Engine, users: int = USERS, weeks: int = WEEKS) -> LoadSeedResult:
    with engine.begin() as connection:
        return seed(connection, users, TODAY, weeks, bcrypt_rounds=ROUNDS)


def scalar(engine: Engine, sql: str, **params):
    with engine.connect() as connection:
        return connection.execute(text(sql), params).scalar_one()


def rows(engine: Engine, sql: str, **params) -> list[tuple]:
    with engine.connect() as connection:
        return [tuple(r) for r in connection.execute(text(sql), params)]


def table_counts(engine: Engine, user_id: int) -> Counter[str]:
    return Counter({table: scalar(engine, sql, u=user_id) for table, sql in COUNT_SQL.items()})


def load_emails(engine: Engine) -> list[str]:
    return [
        e
        for (e,) in rows(
            engine, "SELECT email FROM app_user WHERE email LIKE 'load-%' ORDER BY email"
        )
    ]


def _other_users(engine: Engine) -> list[int]:
    """A demo user with history and two users whose emails only look similar; their ids."""
    with engine.begin() as connection:
        demo_seed.seed(connection, [PERSONAS_BY_SLUG["loss"]], TODAY, bcrypt_rounds=ROUNDS)
        connection.execute(
            text(
                "INSERT INTO app_user (email, password_hash, name, surname) VALUES"
                " ('upload-001@example.com', '$2b$04$hash', 'Ann', 'Nowak'),"
                " ('load-001@example.org', '$2b$04$hash', 'Bob', 'Nowak')"
            )
        )
    return [i for (i,) in rows(engine, "SELECT id FROM app_user ORDER BY id")]


def _snapshot(engine: Engine, users: list[int]) -> list[list[tuple]]:
    """Every row the other users own in the tables load_seed writes, plus their counts."""
    return [
        rows(engine, "SELECT * FROM app_user WHERE id = ANY(:u) ORDER BY id", u=users),
        rows(engine, "SELECT * FROM training_plan WHERE user_id = ANY(:u) ORDER BY id", u=users),
        rows(engine, "SELECT * FROM body_metrics WHERE user_id = ANY(:u) ORDER BY id", u=users),
        rows(engine, "SELECT * FROM nutrition_log WHERE user_id = ANY(:u) ORDER BY id", u=users),
        [tuple(sorted(table_counts(engine, u).items())) for u in users],
    ]


# ---------------------------------------------------------------- rows


def test_creates_the_accounts_with_profiles_plans_and_history(db):
    result = run(db)

    assert load_emails(db) == [
        "load-001@example.com",
        "load-002@example.com",
        "load-003@example.com",
    ]
    assert result.deleted == 0 and len(result.user_ids) == USERS
    # round robin over the demo personas: loss, gain, strength
    goals = rows(
        db,
        "SELECT p.goal::text FROM user_profile p JOIN app_user u ON u.id = p.user_id"
        " ORDER BY u.email",
    )
    assert [g for (g,) in goals] == [p.goal.value for p in PERSONAS[:USERS]]

    total: Counter[str] = Counter()
    for user in result.user_ids:
        counts = table_counts(db, user)
        total += counts
        assert counts["user_profile"] == 1
        assert counts["body_metrics"] > 0
        assert counts["workout_log"] > 0
        assert counts["nutrition_log"] > 0
        for table in ("training_plan", "diet_plan"):
            active = scalar(
                db,
                f"SELECT count(*) FROM {table} WHERE user_id = :u AND status = 'active'"
                " AND :d BETWEEN start_date AND end_date",
                u=user,
                d=TODAY,
            )
            assert active == 1, table
    assert total == result.counts


def test_every_account_shares_one_hash_of_the_password(db):
    run(db)

    hashes = rows(db, "SELECT DISTINCT password_hash FROM app_user WHERE email LIKE 'load-%'")
    assert len(hashes) == 1
    assert verify_password(load_seed.DEFAULT_PASSWORD, hashes[0][0])


def _days_left(seed_date: date, weeks: int) -> int:
    """Fewest days from the seed date to the end of an active plan, over every persona."""
    left = []
    for number in range(1, len(PERSONAS) + 1):
        rows = generate_user(number, seed_date, weeks)
        ends = [p.plan["end_date"] for p in rows.training_plans if p.plan["status"] == "active"]
        ends += [p["end_date"] for p in rows.diet_plans if p["status"] == "active"]
        assert len(ends) == 2, number  # one active plan of each kind
        left += [(end - seed_date).days for end in ends]
    return min(left)


@pytest.mark.parametrize("offset", range(7))
def test_default_weeks_keep_every_active_plan_running_a_week_after_the_seed_date(offset):
    # measured from the seed's own date, so the result does not depend on when CI runs
    seed_date = TODAY + timedelta(days=offset)

    assert _days_left(seed_date, load_seed.DEFAULT_WEEKS) >= load_seed.MIN_PLAN_DAYS_LEFT


def test_eight_weeks_would_end_the_plan_the_day_after_the_seed_date():
    # why the default is 7: the 2026-11-30 run got 404 from /sessions/next with 8 weeks
    assert _days_left(TODAY, 8) == 1


def test_accounts_of_the_same_persona_get_rows_of_their_own():
    first, seventh = generate_user(1, TODAY, 4), generate_user(1 + len(PERSONAS), TODAY, 4)

    assert first.persona.goal == seventh.persona.goal
    assert [w["weight"] for w in first.weigh_ins] != [w["weight"] for w in seventh.weigh_ins]


# ---------------------------------------------------------------- replacement


def test_a_rerun_replaces_the_accounts_without_duplicates(db):
    first = run(db)
    second = run(db)

    assert second.deleted == USERS
    assert load_emails(db) == [load_seed.email(n) for n in range(1, USERS + 1)]
    assert second.counts == first.counts
    assert not set(first.user_ids) & set(second.user_ids)
    assert scalar(db, "SELECT count(*) FROM app_user WHERE id = ANY(:u)", u=first.user_ids) == 0
    total = sum((table_counts(db, u) for u in second.user_ids), Counter())
    assert total == second.counts


def test_fewer_users_remove_the_extra_load_accounts(db):
    run(db, users=USERS)
    result = run(db, users=2)

    assert result.deleted == USERS
    assert load_emails(db) == ["load-001@example.com", "load-002@example.com"]


def test_other_users_are_untouched(db):
    others = _other_users(db)
    before = _snapshot(db, others)

    run(db)
    run(db)

    assert _snapshot(db, others) == before
    assert scalar(db, "SELECT count(*) FROM app_user") == len(others) + USERS


def test_a_missing_library_exercise_changes_nothing(db):
    first = run(db)

    with db.connect() as connection:
        transaction = connection.begin()
        connection.execute(
            text(
                "UPDATE exercise SET name = 'Barbell back squat (renamed)'"
                " WHERE name = 'Barbell back squat' AND user_id IS NULL"
            )
        )
        with pytest.raises(demo_seed.DemoSeedError, match="Barbell back squat"):
            seed(connection, USERS, TODAY, WEEKS, bcrypt_rounds=ROUNDS)
        kept = sorted(connection.execute(text("SELECT id FROM app_user")).scalars())
        transaction.rollback()

    assert kept == sorted(first.user_ids)


# ---------------------------------------------------------------- command line


def test_the_command_line_prints_the_counts_per_table(db, monkeypatch, capsys):
    monkeypatch.setattr(load_seed, "create_sync_engine", lambda: create_engine(db.url))
    monkeypatch.setattr(load_seed, "get_settings", lambda: make_settings())

    argv = ["--users", str(USERS), "--weeks", str(WEEKS), "--today", TODAY.isoformat()]
    assert load_seed.main(argv) == 0

    out = capsys.readouterr().out
    assert "3 accounts load-001@example.com .. load-003@example.com (0 replaced)" in out
    assert "password for every account: load12345" in out
    for table in COUNT_SQL:
        assert table in out
    assert len(load_emails(db)) == USERS


@pytest.mark.parametrize("argv", [["--users", "0"], ["--users", "1000"], ["--weeks", "0"]])
def test_the_command_line_rejects_out_of_range_values(argv):
    with pytest.raises(SystemExit):
        load_seed.main(argv)
