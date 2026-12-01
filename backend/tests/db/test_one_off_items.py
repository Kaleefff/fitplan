"""One-off items in nutrition logs on PostgreSQL (DB-18, FR-P14, D29, algorithms.md 13.5).

A one-off item is stored with its log as entered (values half up to 2 places, grams to
0.1); totals are the rounded food items plus the one-off items; a log has at least one
item and at most 20 one-off items; the 9999.99 limit is on the sum. A repeated
client_uuid returns them unchanged; PATCH replaces each kind only when it is sent and
never reprices the kind it keeps. The daily summary and analytics read the totals, so
they count one-off kcal. The sync feed is tests/db/test_sync_store.py. Skipped without
PostgreSQL.
"""

import functools
import uuid
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.repositories.analytics import SqlAnalyticsUnitOfWork
from app.db.repositories.nutrition_logs import (
    MAX_CUSTOM_ITEMS,
    CustomItemIn,
    CustomItemZeroGramsError,
    EmptyLogError,
    ItemIn,
    LogTooLargeError,
    NutritionLogIn,
    NutritionLogView,
    SqlNutritionLogUnitOfWork,
    TooManyCustomItemsError,
)
from app.db.seed import load
from app.db.session import database_url
from app.domain.constants import MealType
from tests.clock import today
from tests.db.conftest import delete_users
from tests.db.test_repositories import TEST_DB, migrated_db  # noqa: F401  (fixture)

pytestmark = pytest.mark.anyio

TODAY = today()
D = Decimal
CHICKEN = "Chicken breast, roasted"  # 165 kcal, P 31.00, F 3.57, C 0 per 100 g
BAR = CustomItemIn("Chocolate bar", None, D("244"), D("4.3"), D("12.0"), D("30.5"))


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


@pytest.fixture
async def sessions(seeded):
    with _sync_engine().begin() as db:
        delete_users(db)
    engine = create_async_engine(database_url().set(database=TEST_DB))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def logs(sessions) -> SqlNutritionLogUnitOfWork:
    return SqlNutritionLogUnitOfWork(sessions)


# ---------------------------------------------------------------- helpers


def _sql(sql: str, **params):
    with _sync_engine().begin() as db:
        return db.execute(text(sql), params)


def _user() -> int:
    return _sql(
        "INSERT INTO app_user (email, password_hash, name, surname)"
        " VALUES (:e, 'x', 'A', 'B') RETURNING id",
        e=f"{uuid.uuid4().hex}@example.com",
    ).scalar_one()


def _food(name: str = CHICKEN) -> int:
    return _sql("SELECT id FROM food_item WHERE name = :n AND user_id IS NULL", n=name).scalar_one()


def _log(items=(), custom=(), client_uuid=None, day=TODAY) -> NutritionLogIn:
    return NutritionLogIn(
        client_uuid=client_uuid,
        log_date=day,
        meal_type=MealType.SNACK,
        planned_meal_id=None,
        hunger_level_before=None,
        hunger_level_after=None,
        items=tuple(items),
        custom_items=tuple(custom),
    )


def _totals(log: NutritionLogView) -> tuple:
    return (log.actual_cals, log.actual_protein, log.actual_fat, log.actual_carbs)


def _stored(user_id: int) -> tuple[int, int]:
    """(logs, one-off items) of the user."""
    row = _sql(
        "SELECT count(DISTINCT l.id), count(c.id) FROM nutrition_log l"
        " LEFT JOIN nutrition_log_custom_item c ON c.nutrition_log_id = l.id"
        " WHERE l.user_id = :u",
        u=user_id,
    ).one()
    return tuple(row)


async def _create(logs, user_id: int, log: NutritionLogIn) -> NutritionLogView:
    async with logs() as store:
        return await store.create(user_id, log)


async def _update(logs, user_id: int, log_id: int, items=None, custom=None) -> NutritionLogView:
    async with logs() as store:
        return await store.update(user_id, log_id, {}, items, custom)


# ---------------------------------------------------------------- create


async def test_the_13_5_vector(logs):
    """100 g of chicken + a one-off chocolate bar: 409 kcal, P 35.3, F 15.6, C 30.5,
    stored to 2 places (TODO(questions.md [DB-18] vector-precision))."""
    owner = _user()

    log = await _create(logs, owner, _log([ItemIn(_food(), D(100))], [BAR]))

    assert _totals(log) == (D("409.00"), D("35.30"), D("15.57"), D("30.50"))
    assert [(c.name, c.grams, c.kcal, c.protein, c.fat, c.carbs) for c in log.custom_items] == [
        ("Chocolate bar", None, D("244.00"), D("4.30"), D("12.00"), D("30.50"))
    ]


async def test_a_log_of_one_off_items_only_keeps_them_in_order(logs):
    owner = _user()
    items = [replace(BAR, name=f"Bar {i}") for i in range(3)]

    log = await _create(logs, owner, _log(custom=items))

    assert log.items == ()
    assert [c.name for c in log.custom_items] == ["Bar 0", "Bar 1", "Bar 2"]  # by id
    assert [c.id for c in log.custom_items] == sorted(c.id for c in log.custom_items)
    assert _totals(log) == (D("732.00"), D("12.90"), D("36.00"), D("91.50"))


async def test_values_round_half_up_to_2_places_and_grams_to_0_1(logs):
    item = CustomItemIn("Shake", D("12.35"), D("100.005"), D("1.115"), D("0.004"), D("2.5"))

    log = await _create(logs, _user(), _log(custom=[item]))

    stored = log.custom_items[0]
    assert (stored.grams, stored.kcal, stored.protein, stored.fat, stored.carbs) == (
        D("12.4"),
        D("100.01"),
        D("1.12"),
        D("0.00"),
        D("2.50"),
    )
    assert _totals(log) == (D("100.01"), D("1.12"), D("0.00"), D("2.50"))


async def test_a_log_without_any_item_is_rejected(logs):
    owner = _user()
    with pytest.raises(EmptyLogError):
        await _create(logs, owner, _log())
    assert _stored(owner) == (0, 0)


async def test_grams_that_round_to_zero_name_the_item(logs):
    owner = _user()
    items = [BAR, replace(BAR, grams=D("0.04"))]

    with pytest.raises(CustomItemZeroGramsError) as error:
        await _create(logs, owner, _log(custom=items))

    assert error.value.index == 1
    assert _stored(owner) == (0, 0)


async def test_at_most_20_one_off_items(logs):
    owner = _user()
    twenty = [replace(BAR, kcal=D(1)) for _ in range(MAX_CUSTOM_ITEMS)]

    assert len((await _create(logs, owner, _log(custom=twenty))).custom_items) == 20
    with pytest.raises(TooManyCustomItemsError):
        await _create(logs, owner, _log(custom=[*twenty, BAR]))
    assert _stored(owner) == (1, 20)


async def test_the_9999_99_limit_is_on_the_sum_of_both_kinds(logs):
    owner = _user()
    food = [ItemIn(_food(), D(1000))]  # 1650 kcal alone
    big = replace(BAR, kcal=D("8349.99"))  # alone under the limit too

    exactly = await _create(logs, owner, _log(food, [big]))
    assert exactly.actual_cals == D("9999.99")
    with pytest.raises(LogTooLargeError):
        await _create(logs, owner, _log(food, [replace(big, kcal=D("8350.00"))]))
    assert _stored(owner) == (1, 1)


async def test_a_repeated_client_uuid_returns_the_first_one_off_items(logs):
    owner = _user()
    key = uuid.uuid4()
    first = await _create(logs, owner, _log(custom=[BAR], client_uuid=key))

    again = await _create(
        logs, owner, _log(custom=[replace(BAR, name="Other", kcal=D(1))], client_uuid=key)
    )

    assert again == first
    assert _stored(owner) == (1, 1)


# ---------------------------------------------------------------- PATCH


async def test_patch_of_one_off_items_alone_keeps_the_stored_food_part_unpriced(logs):
    """13.4: the food part is not repriced, even after the food's values changed."""
    owner = _user()
    log = await _create(logs, owner, _log([ItemIn(_food(), D(100))], [BAR]))
    _sql("UPDATE food_item SET cals_per_100g = 999 WHERE id = :f", f=_food())
    try:
        updated = await _update(logs, owner, log.id, custom=[replace(BAR, kcal=D(100))])
    finally:
        _sql("UPDATE food_item SET cals_per_100g = 165 WHERE id = :f", f=_food())

    assert updated.items == log.items
    assert [(c.name, c.kcal) for c in updated.custom_items] == [("Chocolate bar", D("100.00"))]
    assert _totals(updated) == (D("265.00"), D("35.30"), D("15.57"), D("30.50"))


async def test_patch_of_food_items_alone_keeps_the_one_off_items(logs):
    owner = _user()
    log = await _create(logs, owner, _log([ItemIn(_food(), D(100))], [BAR]))

    updated = await _update(logs, owner, log.id, items=[ItemIn(_food(), D(200))])

    assert updated.custom_items == log.custom_items
    assert _totals(updated) == (D("574.00"), D("66.30"), D("19.14"), D("30.50"))


async def test_patch_may_leave_one_kind_empty_but_not_both(logs):
    owner = _user()
    log = await _create(logs, owner, _log([ItemIn(_food(), D(100))], [BAR]))

    only_custom = await _update(logs, owner, log.id, items=[])
    assert (only_custom.items, _totals(only_custom)[0]) == ((), D("244.00"))

    with pytest.raises(EmptyLogError):
        await _update(logs, owner, log.id, custom=[])
    with pytest.raises(EmptyLogError):
        await _update(logs, owner, log.id, items=[], custom=[])
    async with logs() as store:
        assert await store.get(owner, log.id) == only_custom  # rolled back

    only_food = await _update(logs, owner, log.id, items=[ItemIn(_food(), D(100))], custom=[])
    assert (only_food.custom_items, _totals(only_food)[0]) == ((), D("165.00"))


async def test_a_rejected_patch_changes_nothing(logs):
    owner = _user()
    log = await _create(logs, owner, _log([ItemIn(_food(), D(100))], [BAR]))

    with pytest.raises(LogTooLargeError):
        await _update(logs, owner, log.id, custom=[replace(BAR, kcal=D("9900"))])
    with pytest.raises(TooManyCustomItemsError):
        await _update(logs, owner, log.id, custom=[BAR] * 21)

    async with logs() as store:
        assert await store.get(owner, log.id) == log


# ---------------------------------------------------------------- readers of the totals


async def test_daily_summary_and_analytics_count_one_off_kcal(logs, sessions):
    owner = _user()
    await _create(logs, owner, _log([ItemIn(_food(), D(100))], [BAR]))
    await _create(logs, owner, _log(custom=[replace(BAR, kcal=D(91))]))

    async with logs() as store:
        summary = await store.daily_summary(owner, TODAY)
    async with SqlAnalyticsUnitOfWork(sessions)() as store:
        data = await store.data(owner, TODAY - timedelta(days=6), TODAY)

    assert summary.totals.kcal == D("500.00")  # 409 + 91
    assert [len(log.custom_items) for log in summary.logs] == [1, 1]
    assert data.daily_kcal == {TODAY: D("500.00")}
