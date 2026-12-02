"""Account deletion (B-05, FR-U5): nothing of the user is left in PostgreSQL, in the
MongoDB buffer or in `PHOTO_DIR`. Skipped without PostgreSQL or MongoDB.

T-08 adds a user with rows in every user-owned table, checked before and after with the
deletion audit (app/db/deletion_audit.py), a coverage guard over Base.metadata, and a
check that no log record of the whole flow holds the email.
"""

import functools
import io
import logging
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pymongo import AsyncMongoClient, MongoClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import demo_seed
from app.db.base import Base
from app.db.deletion_audit import REFERENCE_TABLES, Audit, audit_user, format_audit, user_paths
from app.db.repositories.analytics import SqlAnalyticsUnitOfWork
from app.db.repositories.body_metrics import SqlBodyMetricsUnitOfWork
from app.db.repositories.custom_exercises import SqlCustomExerciseRepository
from app.db.repositories.custom_foods import CustomFoodIn, SqlCustomFoodRepository
from app.db.repositories.diet_plans import SqlDietPlanUnitOfWork
from app.db.repositories.library import FoodRow, SqlLibraryRepository
from app.db.repositories.meal_recognitions import COLLECTION, MongoMealRecognitionRepository
from app.db.repositories.nutrition_logs import (
    CustomItemIn,
    ItemIn,
    NutritionLogIn,
    SqlNutritionLogUnitOfWork,
)
from app.db.repositories.password_resets import SqlPasswordResetRepository
from app.db.repositories.profile_data import SqlProfileUnitOfWork
from app.db.repositories.profiles import SqlProfileReader
from app.db.repositories.recognition import Detection
from app.db.repositories.recognition_store import SqlRecognitionStore
from app.db.repositories.refresh_tokens import SqlRefreshTokenRepository
from app.db.repositories.reports import SqlReportStore
from app.db.repositories.schedule import SqlScheduleUnitOfWork
from app.db.repositories.sync import SqlSyncItemUnitOfWork
from app.db.repositories.training_plans import SqlTrainingPlanUnitOfWork
from app.db.repositories.users import SqlUserRepository
from app.db.repositories.workouts import SqlWorkoutUnitOfWork
from app.db.seed import load
from app.db.session import create_api_engine, create_sync_engine, database_url
from app.domain.constants import DietType, DifficultyLevel, Equipment, Goal, MealType
from app.main import create_app
from app.services.ai_client import Prediction
from app.services.diet_plans import CustomDietPlanIn, MealItemIn, PlannedMealIn
from app.services.repositories import Repositories, sql_repositories
from app.services.training_plans import CustomPlanIn, CustomSessionIn, PlannedExerciseIn
from tests.conftest import FakeHealthChecker, make_settings
from tests.db.conftest import MONGO_TEST_DB, delete_users
from tests.db.test_repositories import TEST_DB, migrated_db  # noqa: F401  (fixture)

PASSWORD = "secret123"


@functools.cache
def _sync_engine():
    # the backend's own factory: bound parameters hidden, so the SQL that the T-08 test
    # captures never carries an email
    return create_sync_engine(database_url().set(database=TEST_DB))


@pytest.fixture(scope="module", autouse=True)
def _close_sync_engine():
    yield
    if _sync_engine.cache_info().currsize:
        _sync_engine().dispose()
        _sync_engine.cache_clear()


@pytest.fixture
def buffer(mongo_reachable) -> Iterator:
    """The buffer collection, read and seeded synchronously from the test."""
    client = MongoClient(**get_settings().mongo_client_kwargs(), serverSelectionTimeoutMS=1000)
    collection = client[MONGO_TEST_DB][COLLECTION]
    collection.drop()
    yield collection
    collection.drop()
    client.close()


@pytest.fixture
def api(migrated_db, buffer, tmp_path) -> Iterator[TestClient]:  # noqa: F811
    with _sync_engine().begin() as db:
        delete_users(db)
        db.execute(
            text(
                "TRUNCATE muscle_group, injury_type, allergen, food_category"
                " RESTART IDENTITY CASCADE"
            )
        )
        load(db)
    engine = create_async_engine(database_url().set(database=TEST_DB))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    repositories = Repositories(
        users=SqlUserRepository(factory),
        reports=SqlReportStore(factory),
        refresh_tokens=SqlRefreshTokenRepository(factory),
        profiles=SqlProfileReader(factory),
        recognition=SqlRecognitionStore(factory),
        workouts=SqlWorkoutUnitOfWork(factory),
        training_plans=SqlTrainingPlanUnitOfWork(factory),
        profile_data=SqlProfileUnitOfWork(factory),
        password_resets=SqlPasswordResetRepository(factory),
        body_metrics=SqlBodyMetricsUnitOfWork(factory),
        schedule=SqlScheduleUnitOfWork(factory),
        diet_plans=SqlDietPlanUnitOfWork(factory),
        analytics=SqlAnalyticsUnitOfWork(factory),
        library=SqlLibraryRepository(factory),
        nutrition_logs=SqlNutritionLogUnitOfWork(factory),
        custom_exercises=SqlCustomExerciseRepository(factory),
        custom_foods=SqlCustomFoodRepository(factory),
        sync=SqlSyncItemUnitOfWork(factory),
    )
    # used only on the TestClient's event loop
    mongo = AsyncMongoClient(**get_settings().mongo_client_kwargs(), serverSelectionTimeoutMS=1000)
    app = create_app(
        settings=make_settings(photo_dir=tmp_path),
        health_checker=FakeHealthChecker(),
        repositories=repositories,
        recognitions=MongoMealRecognitionRepository(mongo[MONGO_TEST_DB]),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
        client.portal.call(mongo.close)
        client.portal.call(engine.dispose)


def _buffered(buffer, tmp_path, user_id: int, name: str) -> None:
    """A pending recognition document and its photo (purge_user ignores expiresAt;
    expired documents are covered in test_meal_recognitions)."""
    now = datetime.now(UTC)
    photo_url = f"meals/{user_id}/{name}"
    path = tmp_path / photo_url
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    buffer.insert_one(
        {
            "userId": user_id,
            "status": "pending",
            "mealType": "lunch",
            "photoUrl": photo_url,
            "model": {"name": "food101-vit", "version": "1.0"},
            "overallConfidence": 0.5,
            "recognisedItems": [],
            "createdAt": now,
            "expiresAt": now + timedelta(hours=6),
        }
    )


def _owned_rows(user_id: int) -> dict[str, int]:
    """Rows that point at the user, directly or through a parent, per table."""
    counts = {}
    with _sync_engine().connect() as db:
        for table in Base.metadata.sorted_tables:
            if "user_id" in table.c:
                counts[table.name] = db.execute(
                    text(f"SELECT count(*) FROM {table.name} WHERE user_id = :u"), {"u": user_id}
                ).scalar_one()
    return counts


def test_deleting_the_account_leaves_nothing_of_the_user(api, buffer, tmp_path):
    pair = api.post(
        "/api/v1/auth/register",
        json={"email": "ann@example.com", "password": PASSWORD, "name": "A", "surname": "B"},
    ).json()
    keep = api.post(
        "/api/v1/auth/register",
        json={"email": "bob@example.com", "password": PASSWORD, "name": "B", "surname": "C"},
    ).json()
    headers = {"Authorization": f"Bearer {pair['access_token']}"}
    api.put(
        "/api/v1/users/me/profile",
        json={
            "age": 30,
            "sex": "female",
            "current_weight": 60,
            "height": 165,
            "activity_level_pal": 1.375,
            "goal": "weight_loss",
            "experience_level": "beginner",
            "equipment": "home",
        },
        headers=headers,
    )
    api.post(
        "/api/v1/users/me/injuries",
        json={
            "injury_type_id": 1,
            "affected_muscle_group_id": 1,
            "severity": "mild",
            "start_date": date.today().isoformat(),
        },
        headers=headers,
    )
    api.put("/api/v1/users/me/allergies", json={"allergen_ids": [1, 2]}, headers=headers)
    api.post("/api/v1/auth/password/forgot", json={"email": "ann@example.com"})
    _buffered(buffer, tmp_path, 1, "a.jpg")
    _buffered(buffer, tmp_path, 1, "b.jpg")
    _buffered(buffer, tmp_path, 2, "c.jpg")
    before = _owned_rows(1)
    assert sum(before.values()) >= 5  # tokens, profile, injury, allergens, reset token

    deleted = api.post("/api/v1/users/me/delete", json={"password": PASSWORD}, headers=headers)

    assert deleted.status_code == 204
    assert sum(_owned_rows(1).values()) == 0
    assert buffer.count_documents({"userId": 1}) == 0
    assert not (tmp_path / "meals" / "1").exists()
    assert buffer.count_documents({"userId": 2}) == 1  # the other user's buffer and photo
    assert (tmp_path / "meals" / "2" / "c.jpg").exists()
    with _sync_engine().connect() as db:
        assert db.execute(text("SELECT count(*) FROM app_user WHERE id = 1")).scalar_one() == 0
    assert sum(_owned_rows(2).values()) > 0  # the other user is untouched
    login = {"email": "ann@example.com", "password": PASSWORD}
    assert api.post("/api/v1/auth/login", json=login).status_code == 401
    refresh = api.post("/api/v1/auth/refresh", json={"refresh_token": keep["refresh_token"]})
    assert refresh.status_code == 200


# ---------------------------------------------------------------- T-08: every user-owned table

YOGURT, OIL = "greek yogurt, plain, whole milk", "olive oil"  # recognition labels (A-01)
# User-owned tables that no code of the app writes yet; the test inserts one row each with
# SQL, so the cascade is still proven when the feature arrives.
NOT_WRITTEN_BY_THE_APP = {
    "device_push_token": "push delivery is stretch S-03",
    "oauth_identity": "social sign-in is a stretch (FR-U8)",
    "injury_type_excluded_exercise": "seeded for library exercises only "
    "(questions.md [B-29] custom-exercise-injuries)",
    "food_item_category": "an own food has no category (algorithms.md 13.4)",
}


def test_every_table_is_reachable_from_app_user_or_listed_as_reference():
    """A new table fails here until it is classified: user data (an FK path to app_user,
    so the audit and the cascade cover it) or reference data (REFERENCE_TABLES)."""
    reachable = set(user_paths(Base.metadata))
    tables = set(Base.metadata.tables)

    assert not reachable & REFERENCE_TABLES
    assert tables >= REFERENCE_TABLES, "a reference table no longer exists"
    assert tables - reachable - REFERENCE_TABLES == set(), "classify the new table(s)"


class FakeMail:
    """Keeps the reset mail in memory, so no mail reaches the local Mailpit."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append((to, subject, body))


class FakeProvider:
    async def predict(self, photo, content_type, labels):
        detections = (Detection(YOGURT, 0.8, 150.0, ()), Detection(OIL, 0.6, 10.0, ()))
        return Prediction("gemini-3.1-flash-lite", "gemini-3.1-flash-lite", detections)


@pytest.fixture
def full_api(migrated_db, buffer, tmp_path) -> Iterator[TestClient]:  # noqa: F811
    """The app with the backend's own engine factory (create_api_engine), a fake
    recognition provider and a fake mail sender."""
    with _sync_engine().begin() as db:
        delete_users(db)
        db.execute(
            text(
                "TRUNCATE muscle_group, injury_type, allergen, food_category"
                " RESTART IDENTITY CASCADE"
            )
        )
        load(db)
    engine = create_api_engine(get_settings().model_copy(update={"postgres_db": TEST_DB}))
    mongo = AsyncMongoClient(**get_settings().mongo_client_kwargs(), serverSelectionTimeoutMS=1000)
    app = create_app(
        settings=make_settings(photo_dir=tmp_path),
        health_checker=FakeHealthChecker(),
        repositories=sql_repositories(async_sessionmaker(engine, expire_on_commit=False)),
        mail_sender=FakeMail(),
        recognitions=MongoMealRecognitionRepository(mongo[MONGO_TEST_DB]),
        recognition_provider=FakeProvider(),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
        client.portal.call(mongo.close)
        client.portal.call(engine.dispose)


def _ok(response, status: int = 200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def _demo_login(api, email: str) -> dict[str, str]:
    pair = _ok(
        api.post(
            "/api/v1/auth/login",
            json={"email": email, "password": demo_seed.DEFAULT_PASSWORD},
        )
    )
    return {"Authorization": f"Bearer {pair['access_token']}"}


def _scalar(sql: str, **params):
    with _sync_engine().connect() as db:
        return db.execute(text(sql), params).scalar_one()


def _jpeg(colour: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), colour).save(out, format="JPEG")
    return out.getvalue()


def _photo_meals(api, headers) -> None:
    """One recognition left pending and one confirmed (a nutrition log with its photo)."""
    for colour, confirm in (("orange", False), ("green", True)):
        recognition = _ok(
            api.post(
                "/api/v1/meals/recognitions",
                files={"photo": ("meal.jpg", _jpeg(colour), "image/jpeg")},
                data={"meal_type": "lunch"},
                headers=headers,
            ),
            201,
        )
        if confirm:
            url = f"/api/v1/meals/recognitions/{recognition['id']}/confirm"
            _ok(api.post(url, json={}, headers=headers), 201)


def _fill_every_table(api, headers, today: date) -> int:
    """Through the API, the rows a demo persona does not have; returns the custom
    exercise id."""
    # The custom exercise swapped in below takes its slot's primary muscle group, and a
    # swap to an exercise whose primary group is injured is 422 excluded_by_injury. The
    # next session depends on the weekday, so the slot is the first one not training the
    # injured group (1); if every slot trains group 1, another group is injured.
    session = _ok(api.get("/api/v1/sessions/next", headers=headers))["session"]
    primaries = [
        _scalar(
            "SELECT muscle_group_id FROM exercise_muscle_group"
            " WHERE exercise_id = :e AND is_primary",
            e=e["exercise_id"],
        )
        for e in session["exercises"]
    ]
    injured = 1
    if set(primaries) == {injured}:
        injured = _scalar("SELECT min(id) FROM muscle_group WHERE id <> :g", g=injured)
    slot, primary = next(
        (e, p) for e, p in zip(session["exercises"], primaries, strict=True) if p != injured
    )
    injury = {
        "injury_type_id": 1,
        "affected_muscle_group_id": injured,
        "severity": "mild",
        "start_date": today.isoformat(),
    }
    _ok(api.post("/api/v1/users/me/injuries", json=injury, headers=headers), 201)
    allergen = _scalar("SELECT min(id) FROM allergen")
    _ok(api.put("/api/v1/users/me/allergies", json={"allergen_ids": [allergen]}, headers=headers))
    food = _scalar("SELECT id FROM food_item WHERE lower(name) = 'white rice, cooked'")
    _ok(api.put("/api/v1/users/me/excluded-foods", json={"food_item_ids": [food]}, headers=headers))
    reminder = {
        "message_type": "training_reminder",
        "day_of_week": 3,
        "time_of_day": "18:00:00",
        "message": "Leg day",
    }
    _ok(api.put("/api/v1/reminders", json=[reminder], headers=headers))

    # a diet plan with meals: meal and meal_food_item
    plan = _ok(
        api.post(
            "/api/v1/diet-plans/generate",
            json={"meals_per_day": 3, "diet_type": "omnivore"},
            headers=headers,
        ),
        201,
    )
    _ok(api.post(f"/api/v1/diet-plans/{plan['id']}/accept", headers=headers))

    # a custom exercise swapped into the plan (session_exercise.exercise_id and
    # original_exercise_id, the deferred FKs of D26) and logged in a workout
    custom = _ok(
        api.post(
            "/api/v1/exercises",
            json={
                "name": "Towel row",
                "difficulty_level": "beginner",
                "equipment": "none",
                "primary_muscle_group_id": primary,
                "secondary_muscle_group_ids": [],
            },
            headers=headers,
        ),
        201,
    )
    _ok(
        api.put(
            f"/api/v1/session-exercises/{slot['id']}/swap",
            json={"exercise_id": custom["id"]},
            headers=headers,
        )
    )
    # every set at RPE 9 (FR-A4: plan_adjustment) and heavier than ever (personal_record
    # and its achievement notification)
    exercises = [
        {
            "exercise_id": custom["id"] if e["id"] == slot["id"] else e["exercise_id"],
            "session_exercise_id": e["id"],
            "sort_order": e["sort_order"],
            "sets": [
                {
                    "set_number": n,
                    "reps": e["planned_reps"],
                    "weight": float(e["planned_weight"] or 0) + 200,
                    "completed": True,
                    "rpe": 9,
                }
                for n in range(1, e["planned_sets"] + 1)
            ],
        }
        for e in session["exercises"]
    ]
    workout = {
        "client_uuid": str(uuid.uuid4()),
        "training_session_id": session["id"],
        "log_date": today.isoformat(),
        "rpe_rating": 9,
        "exercises": exercises,
    }
    _ok(api.post("/api/v1/workouts", json=workout, headers=headers), 201)

    period = {
        "period_start": (today - timedelta(days=13)).isoformat(),
        "period_end": today.isoformat(),
    }
    _ok(api.post("/api/v1/reports", json=period, headers=headers), 201)
    _photo_meals(api, headers)
    return custom["id"]


def _insert_rows_no_code_writes(
    user_id: int, email: str, exercise_id: int, own_food_id: int
) -> None:
    """NOT_WRITTEN_BY_THE_APP: one row each, by SQL."""
    with _sync_engine().begin() as db:
        db.execute(
            text(
                "INSERT INTO device_push_token (user_id, token, platform)"
                " VALUES (:u, 'ExponentPushToken[t08]', 'android')"
            ),
            {"u": user_id},
        )
        db.execute(
            text(
                "INSERT INTO oauth_identity (user_id, provider, subject, email)"
                " VALUES (:u, 'google', 't08-subject', :e)"
            ),
            {"u": user_id, "e": email},
        )
        db.execute(
            text(
                "INSERT INTO injury_type_excluded_exercise (injury_type_id, exercise_id)"
                " VALUES (1, :x)"
            ),
            {"x": exercise_id},
        )
        db.execute(
            text(
                "INSERT INTO food_item_category (food_item_id, food_category_id)"
                " SELECT :f, min(id) FROM food_category"
            ),
            {"f": own_food_id},
        )


async def _own_food(user_id: int) -> int:
    """DB-18: an own food with an allergen, logged with a one-off item through the
    stores (their endpoints come with B-31); returns the food id."""
    engine = create_async_engine(database_url().set(database=TEST_DB))
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    milk = _scalar("SELECT id FROM allergen WHERE name = 'Milk'")
    try:
        food = await SqlCustomFoodRepository(sessions).create(
            user_id,
            CustomFoodIn(
                "Homemade protein bar",
                Decimal(500),
                Decimal(20),
                Decimal(18),
                Decimal(60),
                is_vegetarian=True,
                serving_g=Decimal(50),
                allergen_ids=(milk,),
            ),
        )
        assert isinstance(food, FoodRow), food
        async with SqlNutritionLogUnitOfWork(sessions)() as store:
            await store.create(
                user_id,
                NutritionLogIn(
                    client_uuid=uuid.uuid4(),
                    log_date=date.today(),
                    meal_type=MealType.SNACK,
                    planned_meal_id=None,
                    hunger_level_before=None,
                    hunger_level_after=None,
                    items=(ItemIn(food.id, Decimal(75)),),
                    custom_items=(
                        CustomItemIn(
                            "Chocolate bar",
                            None,
                            Decimal(244),
                            Decimal("4.3"),
                            Decimal(12),
                            Decimal("30.5"),
                        ),
                    ),
                ),
            )
        return food.id
    finally:
        await engine.dispose()


async def _own_plans(user_id: int, exercise_id: int, own_food_id: int) -> None:
    """DB-17: an own training draft holding the user's custom exercise and an own diet
    draft with one meal holding the user's own food (DB-18), through the stores."""
    engine = create_async_engine(database_url().set(database=TEST_DB))
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    food = _scalar("SELECT id FROM food_item WHERE lower(name) = 'white rice, cooked'")
    try:
        async with SqlTrainingPlanUnitOfWork(sessions)() as store:
            await store.lock_user(user_id)
            training = await store.create_custom_draft(
                user_id,
                CustomPlanIn(
                    "Custom, 1 day per week",
                    Goal.MUSCLE_GAIN,
                    DifficultyLevel.BEGINNER,
                    Equipment.GYM,
                    (
                        CustomSessionIn(
                            2, "Day 1", (PlannedExerciseIn(exercise_id, 3, 10, 60, None),)
                        ),
                    ),
                ),
            )
        async with SqlDietPlanUnitOfWork(sessions)() as store:
            await store.lock_user(user_id)
            diet = await store.create_custom_draft(
                user_id,
                CustomDietPlanIn(
                    "Custom diet, 2000 kcal",
                    Goal.MAINTENANCE,
                    DietType.OMNIVORE,
                    3,
                    2000,
                    Decimal(120),
                    Decimal(60),
                    Decimal(240),
                    (
                        PlannedMealIn(
                            1,
                            MealType.LUNCH,
                            time(13),
                            (
                                MealItemIn(food, Decimal(200)),
                                MealItemIn(own_food_id, Decimal(50)),
                            ),
                        ),
                    ),
                ),
            )
        assert isinstance(training, int) and isinstance(diet, int), (training, diet)
    finally:
        await engine.dispose()


def _audit(user_id: int, email: str, photo_dir, buffer) -> Audit:
    return audit_user(user_id, email, photo_dir, engine=_sync_engine(), mongo_db=buffer.database)


def _counts(audit: Audit) -> dict[str, int]:
    return {f"{f.store}: {f.place}": f.count for f in audit.findings}


def test_deleting_a_user_with_rows_in_every_table_leaves_nothing(
    full_api, buffer, tmp_path, caplog
):
    # every record of the flow; SQLAlchemy keeps its own loggers at WARN, so the SQL
    # statements (with their parameters hidden) are switched on separately
    caplog.set_level(logging.INFO)
    caplog.set_level(logging.INFO, logger="sqlalchemy.engine")
    today = date.today()
    with _sync_engine().begin() as db:
        ann, bob = demo_seed.seed(
            db,
            [demo_seed.PERSONAS_BY_SLUG["loss"], demo_seed.PERSONAS_BY_SLUG["gain"]],
            today,
            weeks=2,
            bcrypt_rounds=4,
        )
    ann_headers = _demo_login(full_api, ann.email)
    custom = _fill_every_table(full_api, ann_headers, today)
    _ok(full_api.post("/api/v1/auth/password/forgot", json={"email": ann.email}), 202)
    own_food = full_api.portal.call(_own_food, ann.user_id)
    _insert_rows_no_code_writes(ann.user_id, ann.email, custom, own_food)
    full_api.portal.call(_own_plans, ann.user_id, custom, own_food)
    for table in ("training_plan", "diet_plan"):
        own = f"SELECT count(*) FROM {table} WHERE user_id = :u AND source = 'custom'"
        assert _scalar(own, u=ann.user_id) == 1, table
    bob_headers = _demo_login(full_api, bob.email)
    _photo_meals(full_api, bob_headers)

    before = _audit(ann.user_id, ann.email, tmp_path, buffer)
    # the test covers every user-owned table only if each one holds a row of ann
    empty = [
        f.place
        for f in before.findings
        if f.store == "PostgreSQL" and "(FK walk)" in f.place and f.count == 0
    ]
    assert empty == [], f"no row of the user in: {empty}"
    places = _counts(before)
    assert places["PostgreSQL: app_user (by lower(email))"] == 1
    assert places["PostgreSQL: oauth_identity (email in provider, subject, email)"] == 1
    assert places["MongoDB: meal_recognitions"] == 1  # the pending recognition
    assert places["photos: files"] == 2  # the pending and the confirmed meal
    photo_logs = _scalar(
        "SELECT count(*) FROM nutrition_log WHERE user_id = :u AND meal_photo_url IS NOT NULL",
        u=ann.user_id,
    )
    assert photo_logs == 1
    bob_before = _counts(_audit(bob.user_id, bob.email, tmp_path, buffer))

    deleted = full_api.post(
        "/api/v1/users/me/delete",
        json={"password": demo_seed.DEFAULT_PASSWORD},
        headers=ann_headers,
    )

    assert deleted.status_code == 204, deleted.text
    after = _audit(ann.user_id, ann.email, tmp_path, buffer)
    assert after.clean, format_audit(after)
    # bob is untouched: every count, his buffer document and both his photos included
    assert _counts(_audit(bob.user_id, bob.email, tmp_path, buffer)) == bob_before
    assert bob_before["MongoDB: meal_recognitions"] == 1
    assert bob_before["photos: files"] == 2
    # the library is untouched: only custom exercises and own foods go with the account
    assert _scalar("SELECT count(*) FROM exercise WHERE user_id IS NULL") > 0
    assert _scalar("SELECT count(*) FROM food_item WHERE user_id IS NULL") > 0
    assert _scalar("SELECT count(*) FROM food_item WHERE id = :f", f=own_food) == 0

    leaks = [
        f"{r.name}: {r.getMessage()[:120]}"
        for r in caplog.records
        for email in (ann.email, bob.email)
        if email in r.getMessage().lower() or email in (r.exc_text or "").lower()
    ]
    assert leaks == []
    assert any("SELECT" in r.getMessage() for r in caplog.records)  # the SQL was captured
