"""DB-01: the baseline migrates both ways; deleting a user removes every row it owns (FR-U5);
updated_at moves on every update, soft deletes included.

These tests need the PostgreSQL from docker compose. They create a throwaway database
(fitplan_test) on it, drop it afterwards, and are skipped when PostgreSQL is not reachable.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, delete, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.enums import (
    AdjustmentReason,
    BodyRegion,
    DietRole,
    DifficultyLevel,
    EquipmentType,
    GoalType,
    InjurySeverity,
    MealType,
    NotificationType,
    ReportType,
    SexType,
)
from app.db.models import (
    Allergen,
    AppUser,
    BodyMetrics,
    DevicePushToken,
    DietPlan,
    Exercise,
    ExerciseMuscleGroup,
    FoodCategory,
    FoodItem,
    FoodItemAllergen,
    Injury,
    InjuryType,
    Meal,
    MealFoodItem,
    MuscleGroup,
    Notification,
    NutritionLog,
    NutritionLogCustomItem,
    NutritionLogFoodItem,
    OauthIdentity,
    PasswordResetToken,
    PersonalRecord,
    PlanAdjustment,
    ProgressReport,
    RefreshToken,
    Reminder,
    SessionExercise,
    TrainingPlan,
    TrainingSession,
    UserAllergen,
    UserExcludedFood,
    UserProfile,
    WorkoutLog,
    WorkoutLogExercise,
    WorkoutSet,
)
from app.db.session import database_url
from tests.db.conftest import PROBE_CONNECT_ARGS

BACKEND_DIR = Path(__file__).resolve().parents[2]
TEST_DB = "fitplan_test"
ENUM_COUNT = 14
TABLES_WITH_UPDATED_AT = ("workout_log", "nutrition_log", "body_metrics")

# Shared library data: not owned by a user, must survive a user's deletion. exercise also
# holds custom exercises (D26) and food_item own foods with their category and allergen
# links (D29); test_deleting_a_user_leaves_no_owned_row checks those.
REFERENCE_TABLES = frozenset(
    {
        "allergen",
        "food_category",
        "food_item",
        "food_item_category",
        "food_item_allergen",
        "muscle_group",
        "exercise",
        "exercise_muscle_group",
        "injury_type",
        "injury_type_excluded_exercise",
    }
)
USER_OWNED_TABLES = sorted(set(Base.metadata.tables) - REFERENCE_TABLES)


def run_alembic(engine: Engine, action: str, revision: str) -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        config.attributes["configure_logger"] = False
        getattr(command, action)(config, revision)


@pytest.fixture(scope="module")
def admin_engine() -> Iterator[Engine]:
    engine = create_engine(
        database_url().set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args=PROBE_CONNECT_ARGS,
    )
    try:
        with engine.connect():
            pass
    except OperationalError:
        engine.dispose()
        pytest.skip("PostgreSQL is not reachable: run docker compose up -d")
    yield engine
    engine.dispose()


@pytest.fixture
def empty_db(admin_engine: Engine) -> Iterator[Engine]:
    def recreate(create: bool) -> None:
        with admin_engine.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
            if create:
                connection.execute(text(f"CREATE DATABASE {TEST_DB}"))

    recreate(create=True)
    engine = create_engine(database_url().set(database=TEST_DB))
    yield engine
    engine.dispose()
    recreate(create=False)


@pytest.fixture
def migrated_db(empty_db: Engine) -> Engine:
    run_alembic(empty_db, "upgrade", "head")
    return empty_db


def test_baseline_upgrades_and_downgrades(empty_db: Engine) -> None:
    run_alembic(empty_db, "upgrade", "head")
    with empty_db.connect() as connection:
        inspector = inspect(connection)
        assert set(inspector.get_table_names()) == set(Base.metadata.tables) | {"alembic_version"}
        assert inspector.get_view_names() == ["workout_log_summary"]
        assert len(inspector.get_enums()) == ENUM_COUNT

    run_alembic(empty_db, "downgrade", "base")
    with empty_db.connect() as connection:
        inspector = inspect(connection)
        assert inspector.get_table_names() == ["alembic_version"]
        assert inspector.get_view_names() == []
        assert inspector.get_enums() == []
        functions = connection.execute(
            text("SELECT count(*) FROM pg_proc WHERE proname = 'set_updated_at'")
        ).scalar_one()
        assert functions == 0

    # A full downgrade leaves nothing behind that blocks the next upgrade.
    run_alembic(empty_db, "upgrade", "head")


def diet_roles(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(
            connection.execute(text("SELECT unnest(enum_range(NULL::diet_role))::text")).scalars()
        )


def add_food_with_role(engine: Engine, role: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO food_item (name, cals_per_100g, protein_per_100g, fat_per_100g,"
                " carbs_per_100g, diet_role, suitable_meal_types, default_portion_g,"
                " min_portion_g, max_portion_g, portion_step_g)"
                " VALUES (:name, 42, 0, 0, 10.6, CAST(:role AS diet_role), '{snack}',"
                " 330, 100, 500, 10)"
            ),
            {"name": f"{role} food", "role": role},
        )


def test_0002_adds_the_other_role_and_its_downgrade_keeps_the_rest(empty_db: Engine) -> None:
    roles = [role.value for role in DietRole]
    run_alembic(empty_db, "upgrade", "0001")
    assert diet_roles(empty_db) == roles[:-1]
    add_food_with_role(empty_db, "dish")

    run_alembic(empty_db, "upgrade", "head")
    assert diet_roles(empty_db) == roles
    assert roles[-1] == "other"

    run_alembic(empty_db, "downgrade", "0001")
    assert diet_roles(empty_db) == roles[:-1]
    with empty_db.connect() as connection:
        kept = connection.execute(text("SELECT diet_role::text FROM food_item")).scalar_one()
    assert kept == "dish"


def test_0002_downgrade_refuses_while_a_food_uses_other(empty_db: Engine) -> None:
    run_alembic(empty_db, "upgrade", "head")
    add_food_with_role(empty_db, "other")
    with pytest.raises(Exception, match="diet_role 'other'"):
        run_alembic(empty_db, "downgrade", "0001")
    assert diet_roles(empty_db)[-1] == "other"


ADD_MEASUREMENT = text(
    "INSERT INTO body_metrics (user_id, measured_on, weight, client_uuid)"
    " VALUES (:u, current_date - :days, 80, :c)"
)


def test_0003_makes_client_uuid_unique_per_user_and_its_downgrade_refuses_shared_ones(
    empty_db: Engine,
) -> None:
    run_alembic(empty_db, "upgrade", "head")
    shared = uuid.uuid4()
    with empty_db.begin() as connection:
        users = (
            connection.execute(
                text(
                    "INSERT INTO app_user (email, password_hash, name, surname) VALUES"
                    " ('a@example.com', 'x', 'A', 'A'), ('b@example.com', 'x', 'B', 'B')"
                    " RETURNING id"
                )
            )
            .scalars()
            .all()
        )
        for user_id in users:
            connection.execute(ADD_MEASUREMENT, {"u": user_id, "days": 0, "c": shared})
    with pytest.raises(IntegrityError), empty_db.begin() as connection:
        connection.execute(ADD_MEASUREMENT, {"u": users[0], "days": 1, "c": shared})

    with pytest.raises(Exception, match="share a client_uuid"):
        run_alembic(empty_db, "downgrade", "0002")
    with empty_db.begin() as connection:
        connection.execute(text("DELETE FROM body_metrics WHERE user_id = :u"), {"u": users[1]})
    run_alembic(empty_db, "downgrade", "0002")
    with pytest.raises(IntegrityError), empty_db.begin() as connection:
        connection.execute(ADD_MEASUREMENT, {"u": users[1], "days": 0, "c": shared})


def test_0003_links_existing_records_to_their_workout_and_downgrades(empty_db: Engine) -> None:
    run_alembic(empty_db, "upgrade", "0002")
    with empty_db.begin() as connection:

        def insert(sql: str, **params) -> int:
            return connection.execute(text(sql + " RETURNING id"), params).scalar_one()

        user_id = insert(
            "INSERT INTO app_user (email, password_hash, name, surname)"
            " VALUES ('a@example.com', 'x', 'A', 'A')"
        )
        exercise_ids = [
            insert(
                "INSERT INTO exercise (name, difficulty_level, equipment, is_bodyweight,"
                " description, instruction) VALUES (:n, 'beginner', 'gym', false, '', '')",
                n=name,
            )
            for name in ("Bench press", "Back squat")
        ]
        workout_id = insert(
            "INSERT INTO workout_log (user_id, log_date, rpe_rating) VALUES (:u, current_date, 8)",
            u=user_id,
        )
        add_record = (
            "INSERT INTO personal_record (user_id, exercise_id, max_weight, max_reps, e1rm,"
            " achieved_date) VALUES (:u, :e, 60, 10, 80, current_date)"
        )
        named = insert(add_record, u=user_id, e=exercise_ids[0])
        unnamed = insert(add_record, u=user_id, e=exercise_ids[1])
        connection.execute(
            text(
                "INSERT INTO notification (user_id, message_type, scheduled_at, message, data)"
                " VALUES (:u, 'achievement', now(), 'New personal record', CAST(:d AS jsonb))"
            ),
            {
                "u": user_id,
                "d": f'{{"workout_log_id": {workout_id}, "personal_record_id": {named}}}',
            },
        )

    run_alembic(empty_db, "upgrade", "head")
    with empty_db.connect() as connection:
        linked = dict(
            connection.execute(text("SELECT id, workout_log_id FROM personal_record")).all()
        )
    assert linked == {named: workout_id, unnamed: None}

    run_alembic(empty_db, "downgrade", "0002")
    with empty_db.connect() as connection:
        columns = [c["name"] for c in inspect(connection).get_columns("personal_record")]
    assert "workout_log_id" not in columns


EXERCISE_REFERENCES = {
    "session_exercise_exercise_id_fkey",
    "session_exercise_original_exercise_id_fkey",
    "workout_log_exercise_exercise_id_fkey",
    "personal_record_exercise_id_fkey",
}


def exercise_schema(engine: Engine) -> dict:
    with engine.connect() as connection:
        inspector = inspect(connection)
        deferred = connection.execute(
            text(
                "SELECT conname FROM pg_constraint WHERE confrelid = 'exercise'::regclass"
                " AND condeferrable AND condeferred"
            )
        ).scalars()
        return {
            "columns": {c["name"]: c["nullable"] for c in inspector.get_columns("exercise")},
            "uniques": {u["name"] for u in inspector.get_unique_constraints("exercise")},
            "indexes": {i["name"] for i in inspector.get_indexes("exercise")},
            "foreign_keys": {
                fk["name"]: fk["options"].get("ondelete")
                for fk in inspector.get_foreign_keys("exercise")
            },
            "deferred": set(deferred),
        }


def add_custom_exercise(engine: Engine) -> None:
    with engine.begin() as connection:
        user_id = connection.execute(
            text(
                "INSERT INTO app_user (email, password_hash, name, surname)"
                " VALUES ('owner@example.com', 'x', 'A', 'B') RETURNING id"
            )
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO exercise (user_id, name, difficulty_level, equipment, description,"
                " instruction) VALUES (:u, 'Mine', 'beginner', 'none', '', '')"
            ),
            {"u": user_id},
        )


def test_0004_adds_the_exercise_owner_and_its_downgrade_refuses_custom_rows(
    empty_db: Engine,
) -> None:
    run_alembic(empty_db, "upgrade", "head")
    schema = exercise_schema(empty_db)
    assert schema["columns"]["user_id"] is True  # nullable: NULL is a library exercise (D26)
    assert schema["foreign_keys"] == {"exercise_user_id_fkey": "CASCADE"}
    assert schema["uniques"] == set()
    assert schema["indexes"] == {"ux_exercise_library_name", "ux_exercise_custom_name"}
    assert schema["deferred"] == EXERCISE_REFERENCES

    add_custom_exercise(empty_db)
    with pytest.raises(DBAPIError, match="custom exercises exist"):
        run_alembic(empty_db, "downgrade", "0003")
    assert "user_id" in exercise_schema(empty_db)["columns"]  # nothing changed

    with empty_db.begin() as connection:
        connection.execute(text("DELETE FROM exercise WHERE user_id IS NOT NULL"))
    run_alembic(empty_db, "downgrade", "0003")
    schema = exercise_schema(empty_db)
    assert "user_id" not in schema["columns"]
    assert schema["uniques"] == {"exercise_name_key"}
    assert schema["deferred"] == set()

    run_alembic(empty_db, "upgrade", "head")
    assert exercise_schema(empty_db)["deferred"] == EXERCISE_REFERENCES


def add_food(engine: Engine, name: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO food_item (name, cals_per_100g, protein_per_100g, fat_per_100g,"
                " carbs_per_100g, diet_role, suitable_meal_types, default_portion_g,"
                " min_portion_g, max_portion_g, portion_step_g)"
                " VALUES (:name, 42, 0, 0, 10.6, 'carb', '{snack}', 330, 100, 500, 10)"
            ),
            {"name": name},
        )


def recognition_labels(engine: Engine) -> dict[str, str | None]:
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT name, recognition_label FROM food_item"))
        return {name: label for name, label in rows}


def alembic_revision(engine: Engine) -> str:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def test_0005_labels_every_food_and_its_downgrade_keeps_hand_set_labels(
    empty_db: Engine,
) -> None:
    run_alembic(empty_db, "upgrade", "0004")
    add_food(empty_db, "Basmati Rice, cooked")
    add_food(empty_db, "Żurek")
    assert recognition_labels(empty_db) == {"Basmati Rice, cooked": None, "Żurek": None}

    run_alembic(empty_db, "upgrade", "0005")
    assert recognition_labels(empty_db) == {
        "Basmati Rice, cooked": "basmati rice, cooked",
        "Żurek": "żurek",
    }

    with empty_db.begin() as connection:
        connection.execute(
            text("UPDATE food_item SET recognition_label = 'sour rye soup' WHERE name = 'Żurek'")
        )
    run_alembic(empty_db, "downgrade", "0004")
    assert recognition_labels(empty_db) == {
        "Basmati Rice, cooked": None,
        "Żurek": "sour rye soup",
    }


@pytest.mark.parametrize(
    ("names", "message"),
    [
        (["x" * 101], "longer than 100 characters"),
        (["Rice", "rice"], "names equal after lower"),
    ],
)
def test_0005_stops_and_changes_nothing_when_a_name_cannot_be_a_label(
    empty_db: Engine, names: list[str], message: str
) -> None:
    run_alembic(empty_db, "upgrade", "0004")
    for name in names:
        add_food(empty_db, name)

    with pytest.raises(DBAPIError, match=message):
        run_alembic(empty_db, "upgrade", "0005")

    assert alembic_revision(empty_db) == "0004"
    assert set(recognition_labels(empty_db).values()) == {None}


def test_0005_accepts_a_name_of_exactly_100_characters(empty_db: Engine) -> None:
    run_alembic(empty_db, "upgrade", "0004")
    add_food(empty_db, "Y" * 100)

    run_alembic(empty_db, "upgrade", "0005")

    assert recognition_labels(empty_db) == {"Y" * 100: "y" * 100}


def add_users(engine: Engine, *emails: str) -> None:
    with engine.begin() as connection:
        for email in emails:
            connection.execute(
                text(
                    "INSERT INTO app_user (email, password_hash, name, surname)"
                    " VALUES (:e, 'x', 'A', 'A')"
                ),
                {"e": email},
            )


def user_emails(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT email FROM app_user")).scalars())


def has_email_lower_index(engine: Engine) -> bool:
    with engine.connect() as connection:
        return "ux_app_user_email_lower" in {
            index["name"] for index in inspect(connection).get_indexes("app_user")
        }


def test_0006_stops_and_changes_nothing_on_emails_equal_after_lower(empty_db: Engine) -> None:
    run_alembic(empty_db, "upgrade", "0005")
    add_users(empty_db, "Ann@example.com", "ann@example.com")

    with pytest.raises(DBAPIError, match="after lower"):
        run_alembic(empty_db, "upgrade", "0006")

    assert alembic_revision(empty_db) == "0005"
    assert not has_email_lower_index(empty_db)
    assert user_emails(empty_db) == {"Ann@example.com", "ann@example.com"}


def test_0006_rejects_a_second_account_differing_only_in_case(empty_db: Engine) -> None:
    run_alembic(empty_db, "upgrade", "0005")
    add_users(empty_db, "Ann@example.com", "bob@example.com")

    run_alembic(empty_db, "upgrade", "0006")
    assert has_email_lower_index(empty_db)
    with pytest.raises(IntegrityError, match="ux_app_user_email_lower"):
        add_users(empty_db, "ANN@EXAMPLE.COM")

    run_alembic(empty_db, "downgrade", "0005")
    assert not has_email_lower_index(empty_db)
    add_users(empty_db, "ANN@EXAMPLE.COM")  # allowed again without the index


def test_0010_lowercases_every_stored_email(empty_db: Engine) -> None:
    run_alembic(empty_db, "upgrade", "0009")
    add_users(empty_db, "Ann.Smith@Example.COM", "bob@example.com")

    run_alembic(empty_db, "upgrade", "0010")

    assert user_emails(empty_db) == {"ann.smith@example.com", "bob@example.com"}


def test_0010_stops_naming_the_ids_when_emails_differ_only_in_case(empty_db: Engine) -> None:
    run_alembic(empty_db, "upgrade", "0009")
    with empty_db.begin() as connection:  # only possible without the 0006 index
        connection.execute(text("DROP INDEX ux_app_user_email_lower"))
    add_users(empty_db, "Ann@example.com", "ann@example.com")

    with pytest.raises(DBAPIError, match=r"accounts \{1,2\}") as error:
        run_alembic(empty_db, "upgrade", "0010")

    assert "ann@" not in str(error.value.orig).lower()
    assert alembic_revision(empty_db) == "0009"
    assert user_emails(empty_db) == {"Ann@example.com", "ann@example.com"}


def add_measurement(engine: Engine, fat_percentage: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO body_metrics (user_id, measured_on, weight, fat_percentage)"
                " VALUES (1, '2026-12-05', 75, :fat)"
            ),
            {"fat": Decimal(fat_percentage)},
        )


def test_0011_stores_a_fat_percentage_of_100_and_its_downgrade_refuses_it(
    empty_db: Engine,
) -> None:
    run_alembic(empty_db, "upgrade", "0011")
    add_users(empty_db, "ann@example.com")
    add_measurement(empty_db, "100")

    with pytest.raises(DBAPIError, match="fat_percentage of 100"):
        run_alembic(empty_db, "downgrade", "0010")
    assert alembic_revision(empty_db) == "0011"

    with empty_db.begin() as connection:
        connection.execute(text("UPDATE body_metrics SET fat_percentage = 99.99"))
    run_alembic(empty_db, "downgrade", "0010")
    assert alembic_revision(empty_db) == "0010"


SYNC_INDEX_COLUMNS = ("user_id", "updated_at", "id")


def sync_indexes(engine: Engine) -> dict[str, tuple]:
    """name -> (table, columns, partial predicate) of the *_user_updated indexes."""
    with engine.connect() as connection:
        inspector = inspect(connection)
        return {
            index["name"]: (
                table,
                tuple(index["column_names"]),
                index.get("dialect_options", {}).get("postgresql_where"),
            )
            for table in TABLES_WITH_UPDATED_AT
            for index in inspector.get_indexes(table)
            if index["name"].endswith("_user_updated")
        }


def test_0007_adds_the_sync_indexes_on_every_row_and_downgrades(empty_db: Engine) -> None:
    """DB-13: (user_id, updated_at, id) on the three synced tables, not partial (tombstones
    are pulled too); the models declare the same indexes."""
    expected = {
        f"ix_{table}_user_updated": (table, SYNC_INDEX_COLUMNS, None)
        for table in TABLES_WITH_UPDATED_AT
    }
    declared = {
        index.name: (
            table,
            tuple(c.name for c in index.columns),
            index.dialect_options["postgresql"]["where"],
        )
        for table in TABLES_WITH_UPDATED_AT
        for index in Base.metadata.tables[table].indexes
        if index.name.endswith("_user_updated")
    }
    assert declared == expected

    run_alembic(empty_db, "upgrade", "0006")
    assert sync_indexes(empty_db) == {}

    run_alembic(empty_db, "upgrade", "0007")
    assert sync_indexes(empty_db) == expected

    run_alembic(empty_db, "downgrade", "0006")
    assert sync_indexes(empty_db) == {}

    run_alembic(empty_db, "upgrade", "0007")  # the downgrade leaves nothing in the way
    assert sync_indexes(empty_db) == expected


PLAN_TABLES = ("training_plan", "diet_plan")


def plan_sources(engine: Engine) -> dict[str, list[str]]:
    """table -> `source` of its rows; a table without the column is left out."""
    with engine.connect() as connection:
        inspector = inspect(connection)
        return {
            table: list(
                connection.execute(text(f"SELECT source::text FROM {table} ORDER BY id")).scalars()
            )
            for table in PLAN_TABLES
            if "source" in {c["name"] for c in inspector.get_columns(table)}
        }


def plan_source_type(engine: Engine) -> list[str] | None:
    with engine.connect() as connection:
        enums = {e["name"]: e["labels"] for e in inspect(connection).get_enums()}
    return enums.get("plan_source")


def add_plans(engine: Engine) -> None:
    """One training plan and one diet plan of a new user, as the generator stores them."""
    add_users(engine, "plans@example.com")
    with engine.begin() as connection:
        user_id = connection.execute(
            text("SELECT id FROM app_user WHERE email = 'plans@example.com'")
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO training_plan (user_id, plan_name, goal, num_training_days,"
                " experience_level, equipment)"
                " VALUES (:u, 'Strength, 3 days per week', 'strength', 3, 'beginner', 'gym')"
            ),
            {"u": user_id},
        )
        connection.execute(
            text(
                "INSERT INTO diet_plan (user_id, name, goal, meals_per_day, daily_cal_goal,"
                " protein_goal, fat_goal, carbs_goal)"
                " VALUES (:u, 'Diet', 'maintenance', 3, 2200, 150, 70, 240)"
            ),
            {"u": user_id},
        )


def test_0008_marks_existing_plans_generated_and_downgrades(empty_db: Engine) -> None:
    """DB-17, D28: plans stored before 0008 become 'generated'; the downgrade drops both
    columns and the type, and leaves nothing in the way of the next upgrade."""
    run_alembic(empty_db, "upgrade", "0007")
    add_plans(empty_db)
    assert plan_sources(empty_db) == {}
    assert plan_source_type(empty_db) is None

    run_alembic(empty_db, "upgrade", "0008")
    assert plan_source_type(empty_db) == ["generated", "custom"]
    assert plan_sources(empty_db) == {"training_plan": ["generated"], "diet_plan": ["generated"]}
    for table, column in ((t, Base.metadata.tables[t].c.source) for t in PLAN_TABLES):
        assert column.server_default.arg.text == "'generated'", table
        assert not column.nullable, table

    run_alembic(empty_db, "downgrade", "0007")
    assert plan_sources(empty_db) == {}
    assert plan_source_type(empty_db) is None

    run_alembic(empty_db, "upgrade", "0008")
    assert plan_sources(empty_db) == {"training_plan": ["generated"], "diet_plan": ["generated"]}


def test_0008_stores_a_custom_plan_and_rejects_another_source(migrated_db: Engine) -> None:
    add_plans(migrated_db)
    with migrated_db.begin() as connection:
        connection.execute(text("UPDATE training_plan SET source = 'custom'"))
    assert plan_sources(migrated_db)["training_plan"] == ["custom"]
    with pytest.raises(DBAPIError, match="plan_source"), migrated_db.begin() as connection:
        connection.execute(text("UPDATE diet_plan SET source = 'imported'"))


FOOD_REFERENCES = {
    "meal_food_item_food_item_id_fkey",
    "nutrition_log_food_item_food_item_id_fkey",
}
FOOD_INDEXES = {"ux_food_item_library_name", "ux_food_item_custom_name", "ix_food_item_user_id"}


def food_schema(engine: Engine) -> dict:
    with engine.connect() as connection:
        inspector = inspect(connection)
        deferred = connection.execute(
            text(
                "SELECT conname FROM pg_constraint WHERE confrelid = 'food_item'::regclass"
                " AND condeferrable AND condeferred"
            )
        ).scalars()
        return {
            "columns": {c["name"]: c["nullable"] for c in inspector.get_columns("food_item")},
            "uniques": {u["name"] for u in inspector.get_unique_constraints("food_item")},
            "indexes": {i["name"] for i in inspector.get_indexes("food_item")},
            "checks": {c["name"] for c in inspector.get_check_constraints("food_item")},
            "foreign_keys": {
                fk["name"]: fk["options"].get("ondelete")
                for fk in inspector.get_foreign_keys("food_item")
            },
            "deferred": set(deferred),
            "tables": set(inspector.get_table_names()),
        }


def add_owner(connection, email: str = "owner@example.com") -> int:
    return connection.execute(
        text(
            "INSERT INTO app_user (email, password_hash, name, surname)"
            " VALUES (:e, 'x', 'A', 'B') RETURNING id"
        ),
        {"e": email},
    ).scalar_one()


def insert_food(connection, name: str, user_id: int | None = None, label: str | None = None) -> int:
    return connection.execute(
        text(
            "INSERT INTO food_item (user_id, name, cals_per_100g, protein_per_100g,"
            " fat_per_100g, carbs_per_100g, diet_role, suitable_meal_types,"
            " default_portion_g, min_portion_g, max_portion_g, portion_step_g,"
            " recognition_label)"
            " VALUES (:user_id, :name, 100, 10, 5, 10, 'other', '{snack}', 100, 1, 2000, 1,"
            " :label) RETURNING id"
        ),
        {"name": name, "user_id": user_id, "label": label},
    ).scalar_one()


def add_one_off_item(connection, user_id: int) -> int:
    log_id = connection.execute(
        text(
            "INSERT INTO nutrition_log (user_id, log_date, meal_type, actual_cals,"
            " actual_protein, actual_fat, actual_carbs)"
            " VALUES (:u, current_date, 'snack', 244, 4.3, 12, 30.5) RETURNING id"
        ),
        {"u": user_id},
    ).scalar_one()
    connection.execute(
        text(
            "INSERT INTO nutrition_log_custom_item (nutrition_log_id, name, kcal, protein,"
            " fat, carbs) VALUES (:l, 'Chocolate bar', 244, 4.3, 12, 30.5)"
        ),
        {"l": log_id},
    )
    return log_id


def test_0009_adds_the_food_owner_and_one_off_items_and_its_downgrade_refuses_own_data(
    empty_db: Engine,
) -> None:
    run_alembic(empty_db, "upgrade", "head")
    schema = food_schema(empty_db)
    assert schema["columns"]["user_id"] is True  # nullable: NULL is a database food (D29)
    assert schema["foreign_keys"] == {"food_item_user_id_fkey": "CASCADE"}
    assert schema["uniques"] == {"food_item_recognition_label_key"}
    assert schema["indexes"] == FOOD_INDEXES | {"food_item_recognition_label_key"}
    assert "food_item_custom_no_label_check" in schema["checks"]
    assert schema["deferred"] == FOOD_REFERENCES
    assert "nutrition_log_custom_item" in schema["tables"]

    with empty_db.begin() as connection:
        owner = add_owner(connection)
        insert_food(connection, "Mine", owner)
    with pytest.raises(DBAPIError, match="own foods exist"):
        run_alembic(empty_db, "downgrade", "0008")
    assert "user_id" in food_schema(empty_db)["columns"]  # nothing changed

    with empty_db.begin() as connection:
        connection.execute(text("DELETE FROM food_item WHERE user_id IS NOT NULL"))
        add_one_off_item(connection, owner)
    with pytest.raises(DBAPIError, match="one-off items exist"):
        run_alembic(empty_db, "downgrade", "0008")
    assert "nutrition_log_custom_item" in food_schema(empty_db)["tables"]

    with empty_db.begin() as connection:
        connection.execute(text("DELETE FROM nutrition_log_custom_item"))
    run_alembic(empty_db, "downgrade", "0008")
    schema = food_schema(empty_db)
    assert "user_id" not in schema["columns"]
    assert schema["uniques"] == {"food_item_name_key", "food_item_recognition_label_key"}
    assert schema["indexes"] == {"food_item_name_key", "food_item_recognition_label_key"}
    assert "food_item_custom_no_label_check" not in schema["checks"]
    assert schema["deferred"] == set()
    assert "nutrition_log_custom_item" not in schema["tables"]

    run_alembic(empty_db, "upgrade", "head")
    assert food_schema(empty_db)["deferred"] == FOOD_REFERENCES


def test_0009_own_names_are_unique_per_user_among_active_foods(migrated_db: Engine) -> None:
    """D29: a database name, another user's name and a deactivated food's name are free."""
    with migrated_db.begin() as connection:
        ann = add_owner(connection, "ann@example.com")
        bob = add_owner(connection, "bob@example.com")
        insert_food(connection, "Oats")
        insert_food(connection, "oats", ann)  # equal to a database name
        insert_food(connection, "OATS", bob)  # equal to another user's name
        connection.execute(
            text("UPDATE food_item SET is_active = false WHERE user_id = :u"), {"u": ann}
        )
        insert_food(connection, "Oats", ann)  # the deactivated one frees its name

    with (
        pytest.raises(IntegrityError, match="ux_food_item_custom_name"),
        migrated_db.begin() as connection,
    ):
        insert_food(connection, "oATs", ann)
    with (
        pytest.raises(IntegrityError, match="ux_food_item_library_name"),
        migrated_db.begin() as connection,
    ):
        insert_food(connection, "Oats")


def test_0009_an_own_food_has_no_recognition_label(migrated_db: Engine) -> None:
    with migrated_db.begin() as connection:
        insert_food(connection, "Oats", label="oats")  # a database food may have one
        owner = add_owner(connection)
    with (
        pytest.raises(IntegrityError, match="food_item_custom_no_label_check"),
        migrated_db.begin() as connection,
    ):
        insert_food(connection, "Mine", owner, label="mine")


@pytest.mark.parametrize(
    ("column", "value"),
    [("grams", 0), ("kcal", -1), ("protein", -0.01), ("fat", -1), ("carbs", -1)],
)
def test_0009_one_off_item_values_are_checked(migrated_db: Engine, column, value) -> None:
    with migrated_db.begin() as connection:
        log_id = add_one_off_item(connection, add_owner(connection))
    values = {"grams": 10, "kcal": 0, "protein": 0, "fat": 0, "carbs": 0} | {column: value}
    with (
        pytest.raises(IntegrityError, match=f"nutrition_log_custom_item_{column}_check"),
        migrated_db.begin() as connection,
    ):
        connection.execute(
            text(
                "INSERT INTO nutrition_log_custom_item (nutrition_log_id, name, grams,"
                " kcal, protein, fat, carbs)"
                " VALUES (:l, 'x', :grams, :kcal, :protein, :fat, :carbs)"
            ),
            {"l": log_id} | values,
        )


def test_0009_one_off_items_go_with_their_log(migrated_db: Engine) -> None:
    with migrated_db.begin() as connection:
        log_id = add_one_off_item(connection, add_owner(connection))
        connection.execute(text("DELETE FROM nutrition_log WHERE id = :l"), {"l": log_id})
    assert row_counts(migrated_db, ["nutrition_log_custom_item"]) == {
        "nutrition_log_custom_item": 0
    }


def test_user_id_index_serves_the_cascade_from_app_user_to_own_foods(
    migrated_db: Engine,
) -> None:
    with migrated_db.begin() as connection:
        connection.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(
            connection.execute(text("EXPLAIN DELETE FROM food_item WHERE user_id = 1")).scalars()
        )
    assert "ix_food_item_user_id" in plan


def test_custom_name_index_serves_the_cascade_from_app_user(migrated_db: Engine) -> None:
    """No index on user_id alone: the partial custom-name index covers `user_id = ?`."""
    with migrated_db.begin() as connection:
        connection.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(
            connection.execute(text("EXPLAIN DELETE FROM exercise WHERE user_id = 1")).scalars()
        )
    assert "ux_exercise_custom_name" in plan


def add_user_with_a_row_everywhere(s: Session) -> int:
    """One user with at least one row in every user-owned table, plus the library rows it needs."""
    today = date.today()
    now = datetime.now(UTC)

    allergen = Allergen(name="gluten", description="Cereals containing gluten")
    category = FoodCategory(category_name="grains", description="Grains and cereals")
    food = FoodItem(
        name="oats",
        cals_per_100g=Decimal("389"),
        protein_per_100g=Decimal("16.9"),
        fat_per_100g=Decimal("6.9"),
        carbs_per_100g=Decimal("66.3"),
        diet_role=DietRole.CARB,
        suitable_meal_types=[MealType.BREAKFAST],
        is_vegetarian=True,
        is_vegan=True,
        default_portion_g=Decimal("60"),
        min_portion_g=Decimal("30"),
        max_portion_g=Decimal("120"),
        portion_step_g=Decimal("10"),
    )
    group = MuscleGroup(group_name="chest", region=BodyRegion.UPPER, description="Chest")
    exercise = Exercise(
        name="push-up",
        difficulty_level=DifficultyLevel.BEGINNER,
        equipment=EquipmentType.NONE,
        is_bodyweight=True,
        description="Push-up",
        instruction="Lower the chest, push back up",
    )
    injury_type = InjuryType(
        type_name="shoulder strain", description="Strained shoulder", avg_healing_time_days=21
    )
    user = AppUser(email="user@example.com", password_hash="x", name="Test", surname="User")
    s.add_all([allergen, category, food, group, exercise, injury_type, user])
    s.flush()
    # the user's custom exercise (D26), referenced below by the user's own plan
    custom = Exercise(
        user_id=user.id,
        name="my push-up",
        difficulty_level=DifficultyLevel.BEGINNER,
        equipment=EquipmentType.NONE,
        description="",
        instruction="",
    )
    s.add(custom)
    # the user's own food (D29) with an allergen, logged and planned below by the user
    own_food = FoodItem(
        user_id=user.id,
        name="my oats",
        cals_per_100g=Decimal("380"),
        protein_per_100g=Decimal("13"),
        fat_per_100g=Decimal("7"),
        carbs_per_100g=Decimal("60"),
        diet_role=DietRole.OTHER,
        suitable_meal_types=list(MealType),
        default_portion_g=Decimal("100"),
        min_portion_g=Decimal("1"),
        max_portion_g=Decimal("2000"),
        portion_step_g=Decimal("1"),
    )
    s.add(own_food)
    s.flush()
    s.add(FoodItemAllergen(food_item_id=own_food.id, allergen_id=allergen.id))
    s.add(ExerciseMuscleGroup(exercise_id=custom.id, muscle_group_id=group.id, is_primary=True))

    diet_plan = DietPlan(
        user_id=user.id,
        name="Diet",
        goal=GoalType.MUSCLE_GAIN,
        meals_per_day=3,
        daily_cal_goal=2800,
        protein_goal=Decimal("160"),
        fat_goal=Decimal("80"),
        carbs_goal=Decimal("350"),
    )
    training_plan = TrainingPlan(
        user_id=user.id,
        plan_name="Training",
        goal=GoalType.MUSCLE_GAIN,
        num_training_days=3,
        experience_level=DifficultyLevel.BEGINNER,
        equipment=EquipmentType.GYM,
    )
    s.add_all(
        [
            diet_plan,
            training_plan,
            UserProfile(
                user_id=user.id,
                age=30,
                sex=SexType.MALE,
                current_weight=Decimal("80"),
                height=180,
                activity_level_pal=Decimal("1.55"),
                goal=GoalType.MUSCLE_GAIN,
                experience_level=DifficultyLevel.BEGINNER,
                equipment=EquipmentType.GYM,
                tdee=2800,
            ),
            RefreshToken(
                user_id=user.id,
                family_id=uuid.uuid4(),
                token_hash="a" * 64,
                expires_at=now + timedelta(days=30),
            ),
            PasswordResetToken(
                user_id=user.id, token_hash="b" * 64, expires_at=now + timedelta(hours=1)
            ),
            OauthIdentity(user_id=user.id, provider="google", subject="subject-1"),
            Notification(
                user_id=user.id,
                message_type=NotificationType.MOTIVATIONAL,
                scheduled_at=now,
                message="Keep going",
            ),
            Reminder(
                user_id=user.id,
                message_type=NotificationType.MEAL_REMINDER,
                time_of_day=time(8, 0),
                message="Breakfast",
            ),
            DevicePushToken(user_id=user.id, token="push-token", platform="android"),
            UserAllergen(user_id=user.id, allergen_id=allergen.id),
            UserExcludedFood(user_id=user.id, food_item_id=food.id),
            Injury(
                user_id=user.id,
                injury_type_id=injury_type.id,
                affected_muscle_group_id=group.id,
                severity=InjurySeverity.MILD,
                start_date=today,
            ),
            PersonalRecord(
                user_id=user.id,
                exercise_id=exercise.id,
                max_weight=Decimal("0"),
                max_reps=20,
                e1rm=Decimal("0"),
                achieved_date=today,
            ),
            BodyMetrics(user_id=user.id, measured_on=today, weight=Decimal("80")),
            ProgressReport(
                user_id=user.id,
                report_type=ReportType.WEEKLY,
                report_period_start=today - timedelta(days=6),
                report_period_end=today,
                training_volume=Decimal("0"),
                training_sessions_completed=0,
                training_sessions_planned=0,
            ),
        ]
    )
    s.flush()

    meal = Meal(
        diet_plan_id=diet_plan.id,
        day_index=1,
        meal_type=MealType.BREAKFAST,
        meal_order=1,
        planned_time=time(8, 0),
        planned_cals=700,
        planned_protein=Decimal("40"),
        planned_fat=Decimal("20"),
        planned_carbs=Decimal("90"),
    )
    training_session = TrainingSession(
        training_plan_id=training_plan.id,
        session_order=1,
        session_name="Push",
        day_of_week=1,
        estimated_duration=60,
    )
    s.add_all([meal, training_session])
    s.flush()

    session_exercise = SessionExercise(
        training_session_id=training_session.id,
        exercise_id=exercise.id,
        original_exercise_id=custom.id,
        sort_order=1,
        planned_sets=3,
        planned_reps=10,
        rest_seconds=90,
    )
    nutrition_log = NutritionLog(
        user_id=user.id,
        log_date=today,
        meal_type=MealType.BREAKFAST,
        planned_meal_id=meal.id,
        actual_cals=Decimal("234"),
        actual_protein=Decimal("10.1"),
        actual_fat=Decimal("4.1"),
        actual_carbs=Decimal("39.8"),
    )
    workout_log = WorkoutLog(
        user_id=user.id, training_session_id=training_session.id, log_date=today, rpe_rating=7
    )
    s.add_all([session_exercise, nutrition_log, workout_log])
    s.flush()

    log_exercise = WorkoutLogExercise(
        workout_log_id=workout_log.id,
        exercise_id=exercise.id,
        session_exercise_id=session_exercise.id,
        sort_order=1,
    )
    s.add_all(
        [
            log_exercise,
            MealFoodItem(meal_id=meal.id, food_item_id=food.id, grams=Decimal("60")),
            MealFoodItem(meal_id=meal.id, food_item_id=own_food.id, grams=Decimal("40")),
            NutritionLogFoodItem(
                nutrition_log_id=nutrition_log.id, food_item_id=food.id, grams=Decimal("60")
            ),
            NutritionLogFoodItem(
                nutrition_log_id=nutrition_log.id, food_item_id=own_food.id, grams=Decimal("40")
            ),
            NutritionLogCustomItem(
                nutrition_log_id=nutrition_log.id,
                name="Chocolate bar",
                grams=Decimal("50"),
                kcal=Decimal("244"),
                protein=Decimal("4.3"),
                fat=Decimal("12"),
                carbs=Decimal("30.5"),
            ),
            PlanAdjustment(
                session_exercise_id=session_exercise.id,
                workout_log_id=workout_log.id,
                reason=AdjustmentReason.PROGRESSION,
                old_sets=3,
                new_sets=3,
                old_reps=10,
                new_reps=12,
            ),
        ]
    )
    s.flush()
    s.add(WorkoutSet(workout_log_exercise_id=log_exercise.id, set_number=1, reps=10))
    s.flush()
    return user.id


def custom_exercises(engine: Engine) -> int:
    with engine.connect() as connection:
        return connection.execute(
            text("SELECT count(*) FROM exercise WHERE user_id IS NOT NULL")
        ).scalar_one()


def own_foods(engine: Engine) -> int:
    with engine.connect() as connection:
        return connection.execute(
            text("SELECT count(*) FROM food_item WHERE user_id IS NOT NULL")
        ).scalar_one()


def row_counts(engine: Engine, tables: list[str]) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table: connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
            for table in tables
        }


def test_deleting_a_user_leaves_no_owned_row(migrated_db: Engine) -> None:
    with Session(migrated_db) as s:
        user_id = add_user_with_a_row_everywhere(s)
        s.commit()

    before = row_counts(migrated_db, USER_OWNED_TABLES)
    empty = sorted(table for table, n in before.items() if n == 0)
    assert empty == [], f"seed a row for these tables or mark them as reference: {empty}"

    assert custom_exercises(migrated_db) == 1
    assert own_foods(migrated_db) == 1
    with migrated_db.begin() as connection:
        connection.execute(delete(AppUser).where(AppUser.id == user_id))

    assert row_counts(migrated_db, USER_OWNED_TABLES) == dict.fromkeys(USER_OWNED_TABLES, 0)
    # exercise and food_item mix shared and own rows (D26, D29): the user's are gone, and
    # with the own food its allergen link
    assert custom_exercises(migrated_db) == 0
    assert own_foods(migrated_db) == 0
    assert row_counts(migrated_db, ["food_item_allergen"]) == {"food_item_allergen": 0}
    # The shared library is untouched.
    assert all(
        n > 0 for n in row_counts(migrated_db, ["allergen", "food_item", "exercise"]).values()
    )


def test_updated_at_moves_on_update(migrated_db: Engine) -> None:
    with Session(migrated_db) as s:
        user_id = add_user_with_a_row_everywhere(s)
        s.commit()

    def read_updated_at() -> dict[str, datetime]:
        with migrated_db.connect() as connection:
            return {
                table: connection.execute(
                    text(f"SELECT updated_at FROM {table} WHERE user_id = :user_id"),
                    {"user_id": user_id},
                ).scalar_one()
                for table in TABLES_WITH_UPDATED_AT
            }

    before = read_updated_at()
    with migrated_db.begin() as connection:
        for table in TABLES_WITH_UPDATED_AT:  # a soft delete is an update; sync must see it
            connection.execute(
                text(f"UPDATE {table} SET deleted_at = now() WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
    after = read_updated_at()

    assert all(after[table] > before[table] for table in TABLES_WITH_UPDATED_AT)
