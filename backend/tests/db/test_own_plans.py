"""Own plans and structural edits on PostgreSQL (DB-17; FR-P11, FR-P12, FR-P16; D28;
algorithms.md 13.1-13.3).

The stores directly, as the B-30 services will call them: own drafts replace drafts of
either source, edits keep the ids of the rows they keep, references are visible to the
owner only (D26), and the derived values (`num_training_days`, `session_order`,
`estimated_duration`) follow the rows. Skipped without PostgreSQL.
"""

import functools
from dataclasses import dataclass
from datetime import time, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.repositories.diet_plans import SqlDietPlanUnitOfWork
from app.db.repositories.training_plans import SqlTrainingPlanUnitOfWork, estimated_minutes
from app.db.seed import load
from app.db.session import database_url
from app.domain.constants import DietType, DifficultyLevel, Equipment, Goal, MealType
from app.domain.training import GeneratedPlan, PlanExercise, PlanSession
from app.services.diet_plans import (
    CustomDietPlanIn,
    DietPlanView,
    MealItemIn,
    PlannedMealIn,
)
from app.services.training_plans import (
    CustomPlanIn,
    CustomSessionIn,
    PlannedExerciseIn,
    PlanRequest,
    PlanView,
    PlanWriteError,
    Rejected,
)
from tests.clock import today
from tests.db.conftest import delete_users
from tests.db.test_repositories import TEST_DB, migrated_db  # noqa: F401  (fixture)

pytestmark = pytest.mark.anyio

TODAY = today()
MON, WED, FRI = 1, 3, 5


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@functools.cache
def _sync_engine():
    return create_engine(database_url().set(database=TEST_DB), pool_pre_ping=True)


@pytest.fixture(scope="module", autouse=True)
def _close_sync_engine():
    yield
    if _sync_engine.cache_info().currsize:
        _sync_engine().dispose()
        _sync_engine.cache_clear()


@pytest.fixture(scope="module")
def seeded(migrated_db):  # noqa: F811
    with _sync_engine().begin() as db:
        delete_users(db)
        db.execute(
            text(
                "TRUNCATE muscle_group, exercise, exercise_muscle_group, injury_type, allergen,"
                " food_category, food_item RESTART IDENTITY CASCADE"
            )
        )
        load(db)


@dataclass
class Stores:
    training: SqlTrainingPlanUnitOfWork
    diet: SqlDietPlanUnitOfWork


@pytest.fixture
async def stores(seeded):
    """Every test starts without users, so without plans; the seed stays."""
    with _sync_engine().begin() as db:
        delete_users(db)
    engine = create_async_engine(database_url().set(database=TEST_DB))
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    yield Stores(SqlTrainingPlanUnitOfWork(sessions), SqlDietPlanUnitOfWork(sessions))
    await engine.dispose()


# ---------------------------------------------------------------- helpers


def _sql(sql: str, **params):
    with _sync_engine().begin() as db:
        return db.execute(text(sql), params)


def _user(email: str = "ann@example.com") -> int:
    return _sql(
        "INSERT INTO app_user (email, password_hash, name, surname)"
        " VALUES (:e, 'x', 'A', 'B') RETURNING id",
        e=email,
    ).scalar_one()


def _exercise(name: str) -> int:
    return _sql("SELECT id FROM exercise WHERE name = :n AND user_id IS NULL", n=name).scalar_one()


BENCH = "Barbell bench press"  # chest, compound
RAISE = "Cable lateral raise"  # shoulders
SQUAT = "Barbell back squat"
CURL = "Dumbbell curl"


def _own_exercise(user_id: int, name: str, primary: str = "chest") -> int:
    exercise_id = _sql(
        "INSERT INTO exercise (name, description, instruction, difficulty_level, equipment,"
        " is_compound, user_id) VALUES (:n, 'Own.', 'Own.', 'beginner', 'none', true, :u)"
        " RETURNING id",
        n=name,
        u=user_id,
    ).scalar_one()
    _sql(
        "INSERT INTO exercise_muscle_group (exercise_id, muscle_group_id, is_primary)"
        " SELECT :e, id, true FROM muscle_group WHERE group_name = :g",
        e=exercise_id,
        g=primary,
    )
    return exercise_id


def _entry(exercise_id: int, sets=3, reps=10, rest=60, weight=None, id=None):
    return PlannedExerciseIn(exercise_id, sets, reps, rest, weight, id)


def _custom(*sessions: CustomSessionIn, name="Custom, 2 days per week") -> CustomPlanIn:
    return CustomPlanIn(
        name, Goal.MUSCLE_GAIN, DifficultyLevel.BEGINNER, Equipment.GYM, tuple(sessions)
    )


def _day(day_of_week: int, *entries: PlannedExerciseIn, name: str | None = None):
    return CustomSessionIn(day_of_week, name or f"Day {day_of_week}", tuple(entries))


async def _create(stores: Stores, user_id: int, plan: CustomPlanIn) -> int:
    async with stores.training() as store:
        await store.lock_user(user_id)
        plan_id = await store.create_custom_draft(user_id, plan)
    assert isinstance(plan_id, int), plan_id
    return plan_id


async def _write(stores: Stores, user_id: int, method: str, *args):
    """One store write in its own transaction, as a service call."""
    async with stores.training() as store:
        await store.lock_user(user_id)
        return await getattr(store, method)(user_id, *args)


async def _view(stores: Stores, user_id: int, plan_id: int) -> PlanView:
    async with stores.training() as store:
        return await store.get_plan(user_id, plan_id)


async def _generated_draft(stores: Stores, user_id: int) -> int:
    planned = PlanExercise(_exercise(BENCH), 1, 3, 10, 60)
    plan = GeneratedPlan(
        "Strength, 1 day per week", (PlanSession(1, "Full Body", 3, 25, (planned,)),), ()
    )
    request = PlanRequest(Goal.STRENGTH, 1, DifficultyLevel.BEGINNER, Equipment.GYM)
    async with stores.training() as store:
        await store.lock_user(user_id)
        return await store.replace_draft(user_id, request, plan)


def _status(plan_id: int) -> str | None:
    return _sql(
        "SELECT status::text FROM training_plan WHERE id = :p", p=plan_id
    ).scalar_one_or_none()


def _activate(plan_id: int, status: str = "active") -> None:
    _sql(
        "UPDATE training_plan SET status = CAST(:s AS plan_status), start_date = :d,"
        " end_date = :e WHERE id = :p",
        s=status,
        d=TODAY,
        e=TODAY + timedelta(56),
        p=plan_id,
    )


# ---------------------------------------------------------------- 13.1 own plan


async def test_an_own_plan_round_trips_with_a_library_and_an_own_exercise(stores):
    ann = _user()
    own = _own_exercise(ann, "Towel row", primary="back")
    plan_id = await _create(
        stores,
        ann,
        _custom(
            _day(FRI, _entry(own, 3, 12, 60, Decimal("20.00")), name="Pull"),
            _day(MON, _entry(_exercise(BENCH), 4, 8, 120), _entry(_exercise(RAISE), 3, 12, 75)),
        ),
    )

    plan = await _view(stores, ann, plan_id)

    assert (plan.source, plan.status, plan.num_training_days) == ("custom", "draft", 2)
    assert (plan.goal, plan.experience_level, plan.equipment) == ("muscle_gain", "beginner", "gym")
    assert plan.skipped_muscle_groups == ()
    monday, friday = plan.sessions  # session_order follows the weekday, not the list
    assert [(s.session_order, s.day_of_week, s.session_name) for s in plan.sessions] == [
        (1, MON, "Day 1"),
        (2, FRI, "Pull"),
    ]
    assert [(e.exercise_id, e.sort_order) for e in monday.exercises] == [
        (_exercise(BENCH), 1),
        (_exercise(RAISE), 2),
    ]
    assert monday.estimated_duration == 30  # the 13.1 vector: 1620 s, rounded up
    row = friday.exercises[0]
    assert (row.exercise_id, row.planned_sets, row.planned_reps, row.rest_seconds) == (
        own,
        3,
        12,
        60,
    )
    assert row.planned_weight == Decimal("20.00")
    assert monday.exercises[0].planned_weight is None  # not given: the baseline sets it (6)


def test_the_duration_vector_of_13_1():
    assert estimated_minutes(4 * (45 + 120) + 3 * (45 + 75)) == 30  # 1620 s
    assert estimated_minutes(0) == 10  # an empty session: 600 s
    assert estimated_minutes(1) == 15  # any second over a step rounds up


async def test_another_users_own_exercise_is_unknown_and_nothing_is_written(stores):
    ann, bob = _user(), _user("bob@example.com")
    first = await _create(stores, ann, _custom(_day(MON, _entry(_exercise(BENCH)))))
    bobs = _own_exercise(bob, "Bob's press")

    rejected = await _write(
        stores,
        ann,
        "create_custom_draft",
        _custom(_day(MON, _entry(_exercise(BENCH))), _day(WED, _entry(bobs))),
    )

    assert rejected == Rejected(
        PlanWriteError.UNKNOWN_EXERCISE, ("sessions", 1, "exercises", 0, "exercise_id")
    )
    assert _status(first) == "draft"  # the previous draft is still there


@pytest.mark.parametrize(
    ("sessions", "at"),
    [
        ((_day(MON), _day(MON)), ("sessions", 1, "day_of_week")),
        (("bench twice",), ("sessions", 0, "exercises", 1, "exercise_id")),
    ],
)
async def test_a_repeated_weekday_or_exercise_is_a_duplicate(stores, sessions, at):
    ann = _user()
    if sessions == ("bench twice",):
        bench = _exercise(BENCH)
        sessions = (_day(MON, _entry(bench), _entry(bench, sets=5)),)

    rejected = await _write(stores, ann, "create_custom_draft", _custom(*sessions))

    assert rejected == Rejected(PlanWriteError.DUPLICATE, at)


async def test_an_own_draft_and_a_generated_draft_replace_each_other(stores):
    ann = _user()
    generated = await _generated_draft(stores, ann)

    own = await _create(stores, ann, _custom(_day(MON, _entry(_exercise(BENCH)))))
    assert _status(generated) is None

    generated_again = await _generated_draft(stores, ann)
    assert _status(own) is None
    assert (await _view(stores, ann, generated_again)).source == "generated"


async def test_accepting_an_own_plan_archives_the_active_one(stores):
    ann = _user()
    active = await _generated_draft(stores, ann)
    _activate(active)
    own = await _create(stores, ann, _custom(_day(MON, _entry(_exercise(BENCH)))))

    async with stores.training() as store:
        await store.lock_user(ann)
        await store.activate(ann, own, TODAY, TODAY + timedelta(56))

    assert (_status(active), _status(own)) == ("archived", "active")


async def test_injury_warning_marks_the_exercises_an_active_injury_excludes(stores):
    ann = _user()
    _sql(
        "INSERT INTO injury (user_id, injury_type_id, affected_muscle_group_id, severity,"
        " start_date) SELECT :u, (SELECT min(id) FROM injury_type), id, 'mild', :d"
        " FROM muscle_group WHERE group_name = 'chest'",
        u=ann,
        d=TODAY,
    )
    plan_id = await _create(
        stores, ann, _custom(_day(MON, _entry(_exercise(BENCH)), _entry(_exercise(SQUAT))))
    )

    session = (await _view(stores, ann, plan_id)).sessions[0]

    # rule 2: the bench press's primary group is the injured one; the squat trains legs
    assert [(e.exercise_id, e.injury_warning) for e in session.exercises] == [
        (_exercise(BENCH), True),
        (_exercise(SQUAT), False),
    ]
    _sql("UPDATE injury SET is_active = false WHERE user_id = :u", u=ann)
    session = (await _view(stores, ann, plan_id)).sessions[0]
    assert not any(e.injury_warning for e in session.exercises)


# ---------------------------------------------------------------- 13.3 sessions


async def test_sessions_are_added_and_deleted_and_the_order_follows_the_weekday(stores):
    ann = _user()
    plan_id = await _create(
        stores,
        ann,
        _custom(_day(MON, _entry(_exercise(BENCH))), _day(FRI, _entry(_exercise(SQUAT)))),
    )

    wednesday = await _write(stores, ann, "add_session", plan_id, WED, "Arms")
    assert isinstance(wednesday, int)
    plan = await _view(stores, ann, plan_id)
    assert [(s.session_order, s.day_of_week) for s in plan.sessions] == [
        (1, MON),
        (2, WED),
        (3, FRI),
    ]
    assert (plan.num_training_days, plan.sessions[1].exercises) == (3, ())
    assert plan.sessions[1].estimated_duration == 10  # empty: 600 s

    monday = plan.sessions[0].id
    assert await _write(stores, ann, "delete_session", monday) is None
    plan = await _view(stores, ann, plan_id)
    assert [(s.session_order, s.day_of_week) for s in plan.sessions] == [(1, WED), (2, FRI)]
    assert plan.num_training_days == 2


async def test_a_taken_weekday_and_the_last_session_are_refused(stores):
    ann = _user()
    plan_id = await _create(stores, ann, _custom(_day(MON, _entry(_exercise(BENCH)))))
    only = (await _view(stores, ann, plan_id)).sessions[0].id

    assert await _write(stores, ann, "add_session", plan_id, MON, "Again") == Rejected(
        PlanWriteError.WEEKDAY_TAKEN, ("day_of_week",)
    )
    assert await _write(stores, ann, "delete_session", only) == Rejected(
        PlanWriteError.LAST_SESSION
    )
    assert len((await _view(stores, ann, plan_id)).sessions) == 1


async def test_rename_session_and_plan_fields(stores):
    ann = _user()
    plan_id = await _create(stores, ann, _custom(_day(MON, _entry(_exercise(BENCH)))))
    session_id = (await _view(stores, ann, plan_id)).sessions[0].id

    assert await _write(stores, ann, "rename_session", session_id, "Push") is None
    assert await _write(stores, ann, "set_plan_fields", plan_id, "Mine", Goal.STRENGTH) is None

    plan = await _view(stores, ann, plan_id)
    assert (plan.plan_name, plan.goal, plan.sessions[0].session_name) == (
        "Mine",
        "strength",
        "Push",
    )
    assert plan.source == "custom"  # never changes (13.3)


async def test_a_move_then_renumber_puts_the_sessions_in_weekday_order(stores):
    ann = _user()
    plan_id = await _create(
        stores,
        ann,
        _custom(_day(MON, _entry(_exercise(BENCH))), _day(WED, _entry(_exercise(SQUAT)))),
    )
    monday = (await _view(stores, ann, plan_id)).sessions[0].id

    async with stores.training() as store:
        await store.set_weekday(monday, FRI)
        await store.renumber_sessions(plan_id)

    plan = await _view(stores, ann, plan_id)
    assert [(s.id, s.session_order, s.day_of_week) for s in plan.sessions] == [
        (plan.sessions[0].id, 1, WED),
        (monday, 2, FRI),
    ]


# ---------------------------------------------------------------- 13.3 merge by id


def _adjust(session_exercise_id: int, workout_id: int) -> None:
    _sql(
        "INSERT INTO plan_adjustment (session_exercise_id, workout_log_id, reason, old_sets,"
        " new_sets, old_reps, new_reps) VALUES (:s, :w, 'progression', 3, 3, 10, 11)",
        s=session_exercise_id,
        w=workout_id,
    )


def _workout(user_id: int, session_id: int, links: list[tuple[int, int]]) -> int:
    """A workout of the session with one logged exercise per (exercise, session exercise)."""
    workout_id = _sql(
        "INSERT INTO workout_log (user_id, training_session_id, log_date, rpe_rating)"
        " VALUES (:u, :s, :d, 7) RETURNING id",
        u=user_id,
        s=session_id,
        d=TODAY,
    ).scalar_one()
    for k, (exercise_id, session_exercise_id) in enumerate(links, start=1):
        _sql(
            "INSERT INTO workout_log_exercise (workout_log_id, exercise_id,"
            " session_exercise_id, sort_order) VALUES (:w, :e, :s, :k)",
            w=workout_id,
            e=exercise_id,
            s=session_exercise_id,
            k=k,
        )
    return workout_id


def _links(workout_id: int) -> list[int | None]:
    return list(
        _sql(
            "SELECT session_exercise_id FROM workout_log_exercise WHERE workout_log_id = :w"
            " ORDER BY sort_order",
            w=workout_id,
        ).scalars()
    )


def _adjusted(session_exercise_ids: list[int]) -> dict[int, int]:
    rows = _sql(
        "SELECT session_exercise_id, count(*) FROM plan_adjustment"
        " WHERE session_exercise_id = ANY(:ids) GROUP BY 1",
        ids=session_exercise_ids,
    )
    return dict(rows.all())


async def test_a_merge_keeps_ids_adjustments_and_workout_links_of_the_rows_it_keeps(stores):
    ann = _user()
    bench, squat, curl, raise_ = (_exercise(n) for n in (BENCH, SQUAT, CURL, RAISE))
    plan_id = await _create(
        stores, ann, _custom(_day(MON, _entry(bench), _entry(squat), _entry(curl)))
    )
    session = (await _view(stores, ann, plan_id)).sessions[0]
    a, b, c = (e.id for e in session.exercises)
    _sql("UPDATE session_exercise SET original_exercise_id = :e WHERE id = :a", e=raise_, a=a)
    workout = _workout(ann, session.id, [(bench, a), (squat, b), (curl, c)])
    for row in (a, b):
        _adjust(row, workout)

    # c first and unchanged, a now holds the lateral raise, b is dropped, a new bench row
    rejected = await _write(
        stores,
        ann,
        "replace_session_exercises",
        session.id,
        [
            _entry(curl, id=c),
            _entry(raise_, 4, 8, 90, Decimal("12.50"), id=a),
            _entry(bench, 5, 5, 180),
        ],
    )

    assert rejected is None
    session = (await _view(stores, ann, plan_id)).sessions[0]
    rows = [(e.id, e.exercise_id, e.sort_order, e.original_exercise_id) for e in session.exercises]
    new = rows[2][0]
    assert rows == [(c, curl, 1, None), (a, raise_, 2, None), (new, bench, 3, None)]
    assert new not in (a, b, c)
    assert session.exercises[1].planned_weight == Decimal("12.50")
    assert _adjusted([a, b, c, new]) == {a: 1}  # b's adjustment went with b
    assert _links(workout) == [a, None, c]  # b's workout link is NULL, the others stay
    expected = estimated_minutes(3 * (45 + 60) + 4 * (45 + 90) + 5 * (45 + 180))
    assert session.estimated_duration == expected


async def test_an_unchanged_exercise_keeps_its_original_exercise(stores):
    ann = _user()
    bench, raise_ = _exercise(BENCH), _exercise(RAISE)
    plan_id = await _create(stores, ann, _custom(_day(MON, _entry(bench))))
    session = (await _view(stores, ann, plan_id)).sessions[0]
    row = session.exercises[0].id
    _sql("UPDATE session_exercise SET original_exercise_id = :e WHERE id = :r", e=raise_, r=row)

    await _write(stores, ann, "replace_session_exercises", session.id, [_entry(bench, 5, id=row)])

    kept = (await _view(stores, ann, plan_id)).sessions[0].exercises[0]
    assert (kept.id, kept.planned_sets, kept.original_exercise_id) == (row, 5, raise_)


async def test_reversing_a_list_rewrites_every_sort_order(stores):
    ann = _user()
    ids = [_exercise(n) for n in (BENCH, SQUAT, CURL)]
    plan_id = await _create(stores, ann, _custom(_day(MON, *(_entry(e) for e in ids))))
    session = (await _view(stores, ann, plan_id)).sessions[0]
    rows = [e.id for e in session.exercises]

    reversed_list = [_entry(e, id=r) for e, r in reversed(list(zip(ids, rows, strict=True)))]
    assert await _write(stores, ann, "replace_session_exercises", session.id, reversed_list) is None

    session = (await _view(stores, ann, plan_id)).sessions[0]
    assert [(e.id, e.sort_order) for e in session.exercises] == [
        (rows[2], 1),
        (rows[1], 2),
        (rows[0], 3),
    ]


async def test_merge_rejections_write_nothing(stores):
    ann, bob = _user(), _user("bob@example.com")
    bench, squat = _exercise(BENCH), _exercise(SQUAT)
    plan_id = await _create(
        stores, ann, _custom(_day(MON, _entry(bench)), _day(WED, _entry(squat)))
    )
    monday, wednesday = (await _view(stores, ann, plan_id)).sessions
    other_row = wednesday.exercises[0].id
    bobs = _own_exercise(bob, "Bob's press")
    cases = [
        (
            [_entry(squat, id=other_row)],
            Rejected(PlanWriteError.UNKNOWN_ID, ("exercises", 0, "id")),
        ),
        (
            [_entry(bench), _entry(bobs)],
            Rejected(PlanWriteError.UNKNOWN_EXERCISE, ("exercises", 1, "exercise_id")),
        ),
        (
            [_entry(bench), _entry(bench)],
            Rejected(PlanWriteError.DUPLICATE, ("exercises", 1, "exercise_id")),
        ),
        (
            [_entry(bench, id=monday.exercises[0].id), _entry(squat, id=monday.exercises[0].id)],
            Rejected(PlanWriteError.DUPLICATE, ("exercises", 1, "id")),
        ),
    ]
    before = await _view(stores, ann, plan_id)

    for entries, expected in cases:
        assert await _write(stores, ann, "replace_session_exercises", monday.id, entries) == (
            expected
        )

    assert await _view(stores, ann, plan_id) == before


async def test_a_draft_session_may_become_empty_an_active_one_may_not(stores):
    ann = _user()
    plan_id = await _create(stores, ann, _custom(_day(MON, _entry(_exercise(BENCH)))))
    session_id = (await _view(stores, ann, plan_id)).sessions[0].id

    assert await _write(stores, ann, "replace_session_exercises", session_id, []) is None
    assert (await _view(stores, ann, plan_id)).sessions[0].estimated_duration == 10

    await _write(stores, ann, "replace_session_exercises", session_id, [_entry(_exercise(BENCH))])
    _activate(plan_id)
    assert await _write(stores, ann, "replace_session_exercises", session_id, []) == Rejected(
        PlanWriteError.EMPTY_PLAN, ("exercises",)
    )


# ---------------------------------------------------------------- owner and status


async def test_another_users_plan_or_session_is_not_found(stores):
    ann, bob = _user(), _user("bob@example.com")
    plan_id = await _create(
        stores,
        ann,
        _custom(_day(MON, _entry(_exercise(BENCH))), _day(WED, _entry(_exercise(SQUAT)))),
    )
    session_id = (await _view(stores, ann, plan_id)).sessions[0].id
    before = await _view(stores, ann, plan_id)
    not_found = Rejected(PlanWriteError.NOT_FOUND)

    assert await _write(stores, bob, "add_session", plan_id, FRI, "Mine") == not_found
    assert await _write(stores, bob, "delete_session", session_id) == not_found
    assert await _write(stores, bob, "rename_session", session_id, "Mine") == not_found
    assert await _write(stores, bob, "set_plan_fields", plan_id, "Mine", Goal.STRENGTH) == not_found
    assert (await _write(stores, bob, "replace_session_exercises", session_id, [])) == not_found
    assert await _view(stores, ann, plan_id) == before


async def test_an_archived_plan_cannot_change(stores):
    ann = _user()
    plan_id = await _create(
        stores,
        ann,
        _custom(_day(MON, _entry(_exercise(BENCH))), _day(WED, _entry(_exercise(SQUAT)))),
    )
    session_id = (await _view(stores, ann, plan_id)).sessions[0].id
    _activate(plan_id, "archived")
    before = await _view(stores, ann, plan_id)
    archived = Rejected(PlanWriteError.ARCHIVED)

    assert await _write(stores, ann, "add_session", plan_id, FRI, "More") == archived
    assert await _write(stores, ann, "delete_session", session_id) == archived
    assert await _write(stores, ann, "rename_session", session_id, "Other") == archived
    assert await _write(stores, ann, "set_plan_fields", plan_id, "Other", Goal.STRENGTH) == archived
    assert await _write(stores, ann, "replace_session_exercises", session_id, []) == archived
    assert await _view(stores, ann, plan_id) == before


# ---------------------------------------------------------------- 13.2 own diet plan

BANANA = "Banana"  # no allergen
MILK = "Milk, whole"  # Milk;Lactose


def _food(name: str) -> int:
    return _sql("SELECT id FROM food_item WHERE name = :n", n=name).scalar_one()


def _priced(name: str, grams: str) -> tuple[Decimal, ...]:
    """The test's own pricing of one item: grams half up to 0.1, values half up to 0.01."""
    per_100g = _sql(
        "SELECT cals_per_100g, protein_per_100g, fat_per_100g, carbs_per_100g"
        " FROM food_item WHERE name = :n",
        n=name,
    ).one()
    quantised = Decimal(grams).quantize(Decimal("0.1"), ROUND_HALF_UP)
    return tuple(
        (quantised * value / 100).quantize(Decimal("0.01"), ROUND_HALF_UP) for value in per_100g
    )


def _meal(meal_type: MealType, at: str, *items: tuple[str, str], day: int = 1, id=None):
    return PlannedMealIn(
        day,
        meal_type,
        time.fromisoformat(at),
        tuple(MealItemIn(_food(name), Decimal(grams)) for name, grams in items),
        id,
    )


def _diet(*meals: PlannedMealIn, name: str = "Custom diet, 2200 kcal") -> CustomDietPlanIn:
    return CustomDietPlanIn(
        name,
        Goal.MAINTENANCE,
        DietType.OMNIVORE,
        3,
        2200,
        Decimal("150.0"),
        Decimal("70.0"),
        Decimal("240.0"),
        tuple(meals),
    )


async def _create_diet(stores: Stores, user_id: int, plan: CustomDietPlanIn) -> int:
    async with stores.diet() as store:
        await store.lock_user(user_id)
        plan_id = await store.create_custom_draft(user_id, plan)
    assert isinstance(plan_id, int), plan_id
    return plan_id


async def _diet_write(stores: Stores, user_id: int, method: str, *args):
    async with stores.diet() as store:
        await store.lock_user(user_id)
        return await getattr(store, method)(user_id, *args)


async def _diet_view(stores: Stores, user_id: int, plan_id: int) -> DietPlanView:
    async with stores.diet() as store:
        return await store.get_plan(user_id, plan_id)


def _diet_status(plan_id: int) -> str | None:
    return _sql("SELECT status::text FROM diet_plan WHERE id = :p", p=plan_id).scalar_one_or_none()


def _generated_diet_draft(user_id: int) -> int:
    return _sql(
        "INSERT INTO diet_plan (user_id, name, goal, meals_per_day, daily_cal_goal,"
        " protein_goal, fat_goal, carbs_goal) VALUES (:u, 'Diet', 'maintenance', 3, 2000,"
        " 120, 60, 240) RETURNING id",
        u=user_id,
    ).scalar_one()


async def test_own_targets_without_meals_are_a_valid_plan_replacing_the_draft(stores):
    ann = _user()
    generated = _generated_diet_draft(ann)

    plan_id = await _create_diet(stores, ann, _diet())

    plan = await _diet_view(stores, ann, plan_id)
    assert (plan.source, plan.status, plan.meals) == ("custom", "draft", ())
    assert (plan.daily_cal_goal, plan.protein_goal, plan.fat_goal, plan.carbs_goal) == (
        2200,
        Decimal("150.00"),
        Decimal("70.00"),
        Decimal("240.00"),
    )
    assert (plan.goal, plan.diet_type, plan.meals_per_day) == ("maintenance", "omnivore", 3)
    assert _diet_status(generated) is None  # replaced, as by generate (4.8)


async def test_meal_values_are_the_sum_of_the_items_rounded_as_logs(stores):
    ann = _user()
    plan_id = await _create_diet(
        stores, ann, _diet(_meal(MealType.BREAKFAST, "08:00", (BANANA, "118.25"), (MILK, "250")))
    )

    meal = (await _diet_view(stores, ann, plan_id)).meals[0]

    banana, milk = _priced(BANANA, "118.25"), _priced(MILK, "250")
    assert banana[0] == Decimal("105.29")  # 118.3 g x 89 kcal / 100, half up
    totals = [a + b for a, b in zip(banana, milk, strict=True)]
    assert meal.planned_cals == int(totals[0].quantize(Decimal(1), ROUND_HALF_UP))
    assert (meal.planned_protein, meal.planned_fat, meal.planned_carbs) == tuple(totals[1:])
    assert sorted((i.food_item_id, i.grams) for i in meal.items) == sorted(
        [(_food(BANANA), Decimal("118.3")), (_food(MILK), Decimal("250.0"))]
    )


async def test_meal_order_follows_the_list_within_each_day(stores):
    ann = _user()
    plan_id = await _create_diet(
        stores,
        ann,
        _diet(
            _meal(MealType.DINNER, "19:00", (BANANA, "100")),
            _meal(MealType.BREAKFAST, "08:00", (MILK, "200"), day=2),
            _meal(MealType.BREAKFAST, "08:00", (MILK, "200")),
        ),
    )

    meals = (await _diet_view(stores, ann, plan_id)).meals

    assert [(m.day_index, m.meal_order, m.meal_type) for m in meals] == [
        (1, 1, "dinner"),
        (1, 2, "breakfast"),
        (2, 1, "breakfast"),
    ]


async def test_allergy_warning_marks_the_items_with_an_allergen_of_the_user(stores):
    ann = _user()
    _sql(
        "INSERT INTO user_allergen (user_id, allergen_id)"
        " SELECT :u, id FROM allergen WHERE name = 'Milk'",
        u=ann,
    )
    plan_id = await _create_diet(
        stores, ann, _diet(_meal(MealType.BREAKFAST, "08:00", (BANANA, "100"), (MILK, "200")))
    )

    items = (await _diet_view(stores, ann, plan_id)).meals[0].items

    assert {i.food_item_id: i.allergy_warning for i in items} == {
        _food(BANANA): False,
        _food(MILK): True,
    }


async def test_unknown_inactive_or_repeated_foods_and_huge_meals_write_nothing(stores):
    ann = _user()
    first = await _create_diet(stores, ann, _diet())
    inactive = _food("Banana chips")
    _sql("UPDATE food_item SET is_active = false WHERE id = :f", f=inactive)
    strongest = list(
        _sql(
            "SELECT name FROM food_item WHERE is_active ORDER BY protein_per_100g DESC LIMIT 7"
        ).scalars()
    )
    breakfast = (BANANA, "100")
    cases = [
        (
            _meal(MealType.BREAKFAST, "08:00", breakfast, ("Banana chips", "50")),
            Rejected(PlanWriteError.UNKNOWN_FOOD, ("meals", 0, "items", 1, "food_item_id")),
        ),
        (
            _meal(MealType.BREAKFAST, "08:00", breakfast, (BANANA, "50")),
            Rejected(PlanWriteError.DUPLICATE, ("meals", 0, "items", 1, "food_item_id")),
        ),
        (  # 7 x 2000 g of the most protein-dense foods: above NUMERIC(6, 2)
            _meal(MealType.BREAKFAST, "08:00", *((n, "2000") for n in strongest)),
            Rejected(PlanWriteError.TOO_LARGE, ("meals", 0, "items")),
        ),
    ]
    try:
        for meal, expected in cases:
            assert await _diet_write(stores, ann, "create_custom_draft", _diet(meal)) == expected
        unknown = PlannedMealIn(1, MealType.SNACK, time(16), (MealItemIn(10**6, Decimal(1)),))
        assert await _diet_write(stores, ann, "create_custom_draft", _diet(unknown)) == Rejected(
            PlanWriteError.UNKNOWN_FOOD, ("meals", 0, "items", 0, "food_item_id")
        )
    finally:
        _sql("UPDATE food_item SET is_active = true WHERE id = :f", f=inactive)

    assert _diet_status(first) == "draft"  # the previous draft is still there


# ---------------------------------------------------------------- 13.3 diet edits


def _nutrition_log(user_id: int, meal_id: int) -> int:
    return _sql(
        "INSERT INTO nutrition_log (user_id, log_date, meal_type, planned_meal_id, actual_cals,"
        " actual_protein, actual_fat, actual_carbs) VALUES (:u, :d, 'breakfast', :m, 0, 0, 0, 0)"
        " RETURNING id",
        u=user_id,
        d=TODAY,
        m=meal_id,
    ).scalar_one()


def _planned_meal(log_id: int) -> int | None:
    return _sql("SELECT planned_meal_id FROM nutrition_log WHERE id = :l", l=log_id).scalar_one()


async def test_replacing_a_day_merges_its_meals_by_id(stores):
    ann = _user()
    plan_id = await _create_diet(
        stores,
        ann,
        _diet(
            _meal(MealType.BREAKFAST, "08:00", (MILK, "200")),
            _meal(MealType.LUNCH, "13:00", (BANANA, "100")),
            _meal(MealType.BREAKFAST, "08:00", (MILK, "300"), day=2),
        ),
    )
    breakfast, lunch, other_day = (await _diet_view(stores, ann, plan_id)).meals
    to_breakfast, to_lunch = _nutrition_log(ann, breakfast.id), _nutrition_log(ann, lunch.id)

    # lunch first with new items, a new snack; breakfast is dropped
    rejected = await _diet_write(
        stores,
        ann,
        "replace_day_meals",
        plan_id,
        1,
        [
            _meal(MealType.LUNCH, "12:30", (MILK, "100"), (BANANA, "150"), id=lunch.id),
            _meal(MealType.SNACK, "16:00", (BANANA, "120")),
        ],
    )

    assert rejected is None
    meals = (await _diet_view(stores, ann, plan_id)).meals
    assert [(m.id, m.day_index, m.meal_order, m.meal_type) for m in meals[:2]] == [
        (lunch.id, 1, 1, "lunch"),
        (meals[1].id, 1, 2, "snack"),
    ]
    assert meals[1].id not in (breakfast.id, lunch.id)
    assert meals[0].planned_time == time(12, 30)
    expected = [a + b for a, b in zip(_priced(MILK, "100"), _priced(BANANA, "150"), strict=True)]
    assert (meals[0].planned_protein, meals[0].planned_fat) == (expected[1], expected[2])
    assert {i.food_item_id for i in meals[0].items} == {_food(MILK), _food(BANANA)}
    assert meals[2] == other_day  # another day is untouched
    assert (_planned_meal(to_breakfast), _planned_meal(to_lunch)) == (None, lunch.id)


async def test_day_merge_rejections_write_nothing(stores):
    ann = _user()
    plan_id = await _create_diet(
        stores,
        ann,
        _diet(
            _meal(MealType.BREAKFAST, "08:00", (MILK, "200")),
            _meal(MealType.BREAKFAST, "08:00", (MILK, "300"), day=2),
        ),
    )
    monday, tuesday = (await _diet_view(stores, ann, plan_id)).meals
    before = await _diet_view(stores, ann, plan_id)
    cases = [
        (
            [_meal(MealType.BREAKFAST, "08:00", (MILK, "100"), id=tuesday.id)],
            Rejected(PlanWriteError.UNKNOWN_ID, ("meals", 0, "id")),
        ),
        (
            [
                _meal(MealType.BREAKFAST, "08:00", (MILK, "100"), id=monday.id),
                _meal(MealType.LUNCH, "13:00", (MILK, "100"), id=monday.id),
            ],
            Rejected(PlanWriteError.DUPLICATE, ("meals", 1, "id")),
        ),
        (
            [_meal(MealType.BREAKFAST, "08:00", (MILK, "100"), (MILK, "50"), id=monday.id)],
            Rejected(PlanWriteError.DUPLICATE, ("meals", 0, "items", 1, "food_item_id")),
        ),
    ]

    for meals, expected in cases:
        assert await _diet_write(stores, ann, "replace_day_meals", plan_id, 1, meals) == expected

    assert await _diet_view(stores, ann, plan_id) == before


async def test_diet_plan_fields_change_and_other_users_or_archived_plans_are_refused(stores):
    ann, bob = _user(), _user("bob@example.com")
    plan_id = await _create_diet(
        stores, ann, _diet(_meal(MealType.LUNCH, "13:00", (BANANA, "100")))
    )
    fields = ("Mine", Goal.WEIGHT_LOSS, 1800, Decimal("140"), Decimal("55"), Decimal("185"))

    assert await _diet_write(stores, bob, "set_plan_fields", plan_id, *fields) == Rejected(
        PlanWriteError.NOT_FOUND
    )
    assert await _diet_write(stores, bob, "replace_day_meals", plan_id, 1, []) == Rejected(
        PlanWriteError.NOT_FOUND
    )
    assert await _diet_write(stores, ann, "set_plan_fields", plan_id, *fields) is None
    plan = await _diet_view(stores, ann, plan_id)
    assert (plan.name, plan.goal, plan.daily_cal_goal, plan.carbs_goal) == (
        "Mine",
        "weight_loss",
        1800,
        Decimal("185.00"),
    )
    assert plan.source == "custom"

    _sql(
        "UPDATE diet_plan SET status = 'archived', start_date = :d, end_date = :d WHERE id = :p",
        d=TODAY,
        p=plan_id,
    )
    archived = Rejected(PlanWriteError.ARCHIVED)
    assert await _diet_write(stores, ann, "set_plan_fields", plan_id, *fields) == archived
    assert await _diet_write(stores, ann, "replace_day_meals", plan_id, 1, []) == archived
    assert len((await _diet_view(stores, ann, plan_id)).meals) == 1
