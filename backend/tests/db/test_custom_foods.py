"""Own foods on PostgreSQL: the write side (DB-18, FR-P13, D29, algorithms.md 13.4).

Owner scope: only the owner changes or deletes an own food; database foods, other
users' foods and inactive own foods answer NOT_FOUND. The 13.4 fields are fixed by the
repository; vegan without vegetarian is rejected; names are unique per user among active
own foods; at most 500 active per user. Deleting deactivates a referenced food and
deletes an unreferenced one, and waits for a log that is being written. The read side
(isolation in every food read) is tests/db/test_own_food_reads.py. Skipped without
PostgreSQL.
"""

import asyncio
import functools
import uuid
from dataclasses import dataclass
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.enums import DietRole, MealType
from app.db.repositories.custom_foods import (
    CustomFoodIn,
    FoodDeleted,
    FoodWriteError,
    SqlCustomFoodRepository,
)
from app.db.repositories.library import FoodRow
from app.db.repositories.nutrition_logs import ItemIn, NutritionLogIn, SqlNutritionLogUnitOfWork
from app.db.seed import load
from app.db.session import database_url
from app.domain.constants import OWN_FOOD_ACTIVE_MAX
from app.domain.constants import MealType as DomainMealType
from tests.clock import today
from tests.db.conftest import delete_users
from tests.db.test_repositories import TEST_DB, migrated_db  # noqa: F401  (fixture)

pytestmark = pytest.mark.anyio

TODAY = today()
D = Decimal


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
class Repos:
    sessions: async_sessionmaker
    foods: SqlCustomFoodRepository
    logs: SqlNutritionLogUnitOfWork


@pytest.fixture
async def repos(seeded):
    """Every test starts without users, so without own foods; the database stays."""
    with _sync_engine().begin() as db:
        delete_users(db)
    engine = create_async_engine(database_url().set(database=TEST_DB))
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    yield Repos(sessions, SqlCustomFoodRepository(sessions), SqlNutritionLogUnitOfWork(sessions))
    await engine.dispose()


# ---------------------------------------------------------------- helpers


def _sql(sql: str, **params):
    with _sync_engine().begin() as db:
        return db.execute(text(sql), params)


def _user(email: str | None = None) -> int:
    return _sql(
        "INSERT INTO app_user (email, password_hash, name, surname)"
        " VALUES (:e, 'x', 'A', 'B') RETURNING id",
        e=email or f"{uuid.uuid4().hex}@example.com",
    ).scalar_one()


def _allergen(name: str) -> int:
    return _sql("SELECT id FROM allergen WHERE name = :n", n=name).scalar_one()


def _database_food(name: str = "Chicken breast, roasted") -> int:
    return _sql("SELECT id FROM food_item WHERE name = :n AND user_id IS NULL", n=name).scalar_one()


def _state(food_id: int) -> tuple:
    row = _sql("SELECT * FROM food_item WHERE id = :f", f=food_id).one_or_none()
    allergens = _sql(
        "SELECT allergen_id FROM food_item_allergen WHERE food_item_id = :f ORDER BY 1",
        f=food_id,
    ).scalars()
    return None if row is None else tuple(row), tuple(allergens)


def _log(user_id: int, food_id: int, deleted: bool = False) -> int:
    log_id = _sql(
        "INSERT INTO nutrition_log (user_id, log_date, meal_type, actual_cals, actual_protein,"
        " actual_fat, actual_carbs, deleted_at)"
        " VALUES (:u, :d, 'snack', 1, 0, 0, 0, CASE WHEN :x THEN now() END) RETURNING id",
        u=user_id,
        d=TODAY,
        x=deleted,
    ).scalar_one()
    _sql(
        "INSERT INTO nutrition_log_food_item (nutrition_log_id, food_item_id, grams)"
        " VALUES (:l, :f, 10)",
        l=log_id,
        f=food_id,
    )
    return log_id


def _plan_meal(user_id: int, food_id: int) -> int:
    plan_id = _sql(
        "INSERT INTO diet_plan (user_id, name, goal, diet_type, meals_per_day, status,"
        " daily_cal_goal, protein_goal, fat_goal, carbs_goal)"
        " VALUES (:u, 'Plan', 'maintenance', 'omnivore', 3, 'draft', 2000, 100, 70, 240)"
        " RETURNING id",
        u=user_id,
    ).scalar_one()
    meal_id = _sql(
        "INSERT INTO meal (diet_plan_id, day_index, meal_type, meal_order, planned_time,"
        " planned_cals, planned_protein, planned_fat, planned_carbs)"
        " VALUES (:p, 1, 'snack', 1, '16:00', 50, 5, 2, 3) RETURNING id",
        p=plan_id,
    ).scalar_one()
    _sql(
        "INSERT INTO meal_food_item (meal_id, food_item_id, grams) VALUES (:m, :f, 10)",
        m=meal_id,
        f=food_id,
    )
    return meal_id


def _bar(name: str = "Protein bar, homemade", **changes) -> CustomFoodIn:
    """algorithms.md 13.4 vector: a 50 g bar of 250 kcal, P 10, F 9, C 30, per 100 g."""
    values = {
        "name": name,
        "cals_per_100g": D("500"),
        "protein_per_100g": D("20"),
        "fat_per_100g": D("18"),
        "carbs_per_100g": D("60"),
        "is_vegetarian": True,
        "serving_g": D("50"),
    }
    return CustomFoodIn(**(values | changes))


async def _create(repos: Repos, user_id: int, food: CustomFoodIn | None = None) -> FoodRow:
    created = await repos.foods.create(user_id, food or _bar())
    assert isinstance(created, FoodRow), created
    return created


# ---------------------------------------------------------------- create


async def test_create_stores_the_13_4_fields_and_returns_the_food_marked_custom(repos):
    owner = _user()
    milk, nuts = _allergen("Milk"), _allergen("Tree nuts")

    food = await _create(repos, owner, _bar(allergen_ids=(nuts, milk, nuts)))

    assert food.is_custom
    assert (food.name, food.cals_per_100g, food.protein_per_100g) == (
        "Protein bar, homemade",
        D("500.00"),
        D("20.00"),
    )
    assert food.diet_role == DietRole.OTHER
    assert set(food.suitable_meal_types) == set(MealType)
    assert (food.default_portion_g, food.min_portion_g, food.max_portion_g) == (
        D("50.0"),
        D("1.0"),
        D("2000.0"),
    )
    assert food.portion_step_g == D("1.0")
    assert food.category_ids == ()
    assert food.allergen_ids == tuple(sorted({milk, nuts}))  # an id listed twice counts once
    row = _sql(
        "SELECT user_id, recognition_label, is_active FROM food_item WHERE id = :f", f=food.id
    ).one()
    assert tuple(row) == (owner, None, True)


async def test_without_a_serving_the_default_portion_is_100_g(repos):
    food = await _create(repos, _user(), _bar(serving_g=None))
    assert food.default_portion_g == D("100.0")


async def test_the_13_4_vector_logged_75_g(repos):
    """Stored per 100 g: 500 kcal, P 20, F 18, C 60; 75 g logged: 375, 15.0, 13.5, 45.0."""
    owner = _user()
    food = await _create(repos, owner)
    async with repos.logs() as store:
        log = await store.create(
            owner,
            NutritionLogIn(
                client_uuid=None,
                log_date=TODAY,
                meal_type=DomainMealType.SNACK,
                planned_meal_id=None,
                hunger_level_before=None,
                hunger_level_after=None,
                items=(ItemIn(food.id, D("75")),),
            ),
        )
    assert (log.actual_cals, log.actual_protein, log.actual_fat, log.actual_carbs) == (
        D("375.00"),
        D("15.00"),
        D("13.50"),
        D("45.00"),
    )


async def test_vegan_without_vegetarian_is_rejected_and_nothing_is_stored(repos):
    owner = _user()

    result = await repos.foods.create(owner, _bar(is_vegetarian=False, is_vegan=True))

    assert result == FoodWriteError.VEGAN_NOT_VEGETARIAN
    assert _sql("SELECT count(*) FROM food_item WHERE user_id = :u", u=owner).scalar_one() == 0


async def test_an_unknown_allergen_is_rejected_and_nothing_is_stored(repos):
    owner = _user()

    result = await repos.foods.create(owner, _bar(allergen_ids=(_allergen("Milk"), 999_999)))

    assert result == FoodWriteError.INVALID_ALLERGENS
    assert _sql("SELECT count(*) FROM food_item WHERE user_id = :u", u=owner).scalar_one() == 0


async def test_create_for_a_missing_user_is_not_found(repos):
    assert await repos.foods.create(999_999, _bar()) == FoodWriteError.NOT_FOUND


async def test_names_are_unique_per_user_among_active_own_foods(repos):
    """D29: after lower(); a database name, another user's and a deactivated name are free."""
    ann, bob = _user(), _user()
    await _create(repos, ann, _bar("Chicken breast, roasted"))  # a database name
    first = await _create(repos, ann, _bar("Oat bar"))
    await _create(repos, bob, _bar("OAT BAR"))  # another user's name

    assert await repos.foods.create(ann, _bar("oat BAR")) == FoodWriteError.DUPLICATE_NAME
    second = await _create(repos, ann, _bar("Oat bar 2"))
    assert await repos.foods.update(ann, second.id, {"name": "OAT bar"}) == (
        FoodWriteError.DUPLICATE_NAME
    )

    _log(ann, first.id)
    assert await repos.foods.delete(ann, first.id) == FoodDeleted.DEACTIVATED
    again = await _create(repos, ann, _bar("Oat bar"))  # the deactivated one freed it
    assert again.id != first.id


async def test_at_most_500_active_own_foods_and_inactive_ones_do_not_count(repos):
    owner = _user()
    _sql(
        "INSERT INTO food_item (user_id, name, cals_per_100g, protein_per_100g, fat_per_100g,"
        " carbs_per_100g, diet_role, suitable_meal_types, default_portion_g, min_portion_g,"
        " max_portion_g, portion_step_g)"
        " SELECT :u, 'Food ' || n, 100, 1, 1, 1, 'other', '{snack}', 100, 1, 2000, 1"
        " FROM generate_series(1, :n) AS n",
        u=owner,
        n=OWN_FOOD_ACTIVE_MAX,
    )

    assert await repos.foods.create(owner, _bar()) == FoodWriteError.LIMIT_REACHED
    assert await _create(repos, _user(), _bar())  # another user's count is their own

    _sql("UPDATE food_item SET is_active = false WHERE user_id = :u AND name = 'Food 1'", u=owner)
    assert await _create(repos, owner, _bar())
    assert await repos.foods.create(owner, _bar("Another")) == FoodWriteError.LIMIT_REACHED


async def test_concurrent_creates_never_pass_the_limit(repos):
    owner = _user()
    _sql(
        "INSERT INTO food_item (user_id, name, cals_per_100g, protein_per_100g, fat_per_100g,"
        " carbs_per_100g, diet_role, suitable_meal_types, default_portion_g, min_portion_g,"
        " max_portion_g, portion_step_g)"
        " SELECT :u, 'Food ' || n, 100, 1, 1, 1, 'other', '{snack}', 100, 1, 2000, 1"
        " FROM generate_series(1, :n) AS n",
        u=owner,
        n=OWN_FOOD_ACTIVE_MAX - 1,
    )

    results = await asyncio.gather(*(repos.foods.create(owner, _bar(f"Bar {i}")) for i in range(4)))

    assert sum(isinstance(r, FoodRow) for r in results) == 1
    assert results.count(FoodWriteError.LIMIT_REACHED) == 3
    count = _sql(
        "SELECT count(*) FROM food_item WHERE user_id = :u AND is_active", u=owner
    ).scalar_one()
    assert count == OWN_FOOD_ACTIVE_MAX


# ---------------------------------------------------------------- update


async def test_update_changes_the_given_fields_and_replaces_the_allergens(repos):
    owner = _user()
    food = await _create(repos, owner, _bar(allergen_ids=(_allergen("Milk"),)))

    updated = await repos.foods.update(
        owner,
        food.id,
        {"name": "Bar", "cals_per_100g": D("480"), "serving_g": D("60")},
        allergen_ids=[_allergen("Peanuts")],
    )

    assert isinstance(updated, FoodRow)
    assert (updated.name, updated.cals_per_100g, updated.default_portion_g) == (
        "Bar",
        D("480.00"),
        D("60.0"),
    )
    assert updated.protein_per_100g == D("20.00")  # not given, kept
    assert updated.allergen_ids == (_allergen("Peanuts"),)


async def test_update_without_allergens_keeps_them_and_a_null_serving_is_100_g(repos):
    owner = _user()
    milk = _allergen("Milk")
    food = await _create(repos, owner, _bar(allergen_ids=(milk,)))

    updated = await repos.foods.update(owner, food.id, {"serving_g": None})
    cleared = await repos.foods.update(owner, food.id, {}, allergen_ids=[])

    assert (updated.default_portion_g, updated.allergen_ids) == (D("100.0"), (milk,))
    assert cleared.allergen_ids == ()


async def test_update_rejections_change_nothing(repos):
    owner = _user()
    food = await _create(repos, owner, _bar(is_vegetarian=False))
    before = _state(food.id)

    assert await repos.foods.update(owner, food.id, {"is_vegan": True}) == (
        FoodWriteError.VEGAN_NOT_VEGETARIAN
    )
    assert await repos.foods.update(owner, food.id, {"name": "X"}, allergen_ids=[999_999]) == (
        FoodWriteError.INVALID_ALLERGENS
    )
    assert _state(food.id) == before
    with pytest.raises(ValueError, match="user_id"):
        await repos.foods.update(owner, food.id, {"user_id": _user()})
    with pytest.raises(ValueError, match="recognition_label"):
        await repos.foods.update(owner, food.id, {"recognition_label": "bar"})

    vegan = await repos.foods.update(owner, food.id, {"is_vegetarian": True, "is_vegan": True})
    assert (vegan.is_vegetarian, vegan.is_vegan) == (True, True)


async def test_editing_keeps_stored_log_totals_and_meal_planned_values(repos):
    """13.4: a stored log or meal is not repriced when its own food changes."""
    owner = _user()
    food = await _create(repos, owner)
    log_id = _log(owner, food.id)
    meal_id = _plan_meal(owner, food.id)
    log_before = _sql("SELECT actual_cals FROM nutrition_log WHERE id = :l", l=log_id).one()
    meal_before = _sql("SELECT planned_cals FROM meal WHERE id = :m", m=meal_id).one()

    await repos.foods.update(owner, food.id, {"cals_per_100g": D("100")})

    assert _sql("SELECT actual_cals FROM nutrition_log WHERE id = :l", l=log_id).one() == (
        log_before
    )
    assert _sql("SELECT planned_cals FROM meal WHERE id = :m", m=meal_id).one() == meal_before


# ---------------------------------------------------------------- owner scope


async def test_another_user_a_database_food_or_an_inactive_food_is_not_found(repos):
    ann, bob = _user(), _user()
    anns = await _create(repos, ann)
    inactive = await _create(repos, ann, _bar("Old bar"))
    _log(ann, inactive.id)
    await repos.foods.delete(ann, inactive.id)
    database = _database_food()
    before = {f: _state(f) for f in (anns.id, inactive.id, database)}

    for user_id, food_id in ((bob, anns.id), (ann, database), (ann, inactive.id), (ann, 999_999)):
        assert await repos.foods.update(user_id, food_id, {"name": "Mine"}) == (
            FoodWriteError.NOT_FOUND
        )
        assert await repos.foods.delete(user_id, food_id) == FoodWriteError.NOT_FOUND

    assert {f: _state(f) for f in before} == before


# ---------------------------------------------------------------- delete (D29)


async def test_an_unreferenced_food_is_deleted_with_its_allergen_links(repos):
    owner = _user()
    food = await _create(repos, owner, _bar(allergen_ids=(_allergen("Milk"),)))

    assert await repos.foods.delete(owner, food.id) == FoodDeleted.DELETED
    assert _state(food.id) == (None, ())


@pytest.mark.parametrize("reference", ["log", "deleted log", "plan meal"])
async def test_a_referenced_food_is_deactivated_and_keeps_its_history(repos, reference):
    owner = _user()
    food = await _create(repos, owner, _bar(allergen_ids=(_allergen("Milk"),)))
    if reference == "plan meal":
        _plan_meal(owner, food.id)
    else:
        _log(owner, food.id, deleted=reference == "deleted log")

    assert await repos.foods.delete(owner, food.id) == FoodDeleted.DEACTIVATED

    row, allergens = _state(food.id)
    assert row is not None and allergens == (_allergen("Milk"),)
    assert _sql("SELECT is_active FROM food_item WHERE id = :f", f=food.id).scalar_one() is False


async def test_delete_waits_for_a_log_being_written_and_then_deactivates(repos):
    """A log write locks the food FOR KEY SHARE (as the log and plan stores do); delete's
    FOR UPDATE waits for it and then sees the new reference."""
    owner = _user()
    food = await _create(repos, owner)
    log_id = _sql(
        "INSERT INTO nutrition_log (user_id, log_date, meal_type, actual_cals, actual_protein,"
        " actual_fat, actual_carbs) VALUES (:u, :d, 'snack', 1, 0, 0, 0) RETURNING id",
        u=owner,
        d=TODAY,
    ).scalar_one()

    async with repos.sessions.begin() as writer:
        await writer.execute(
            text("SELECT id FROM food_item WHERE id = :f FOR KEY SHARE"), {"f": food.id}
        )
        await writer.execute(
            text(
                "INSERT INTO nutrition_log_food_item (nutrition_log_id, food_item_id, grams)"
                " VALUES (:l, :f, 10)"
            ),
            {"l": log_id, "f": food.id},
        )
        deleting = asyncio.create_task(repos.foods.delete(owner, food.id))
        await asyncio.sleep(0.3)
        assert not deleting.done()  # blocked on the writer's lock
    assert await deleting == FoodDeleted.DEACTIVATED
    assert _sql("SELECT is_active FROM food_item WHERE id = :f", f=food.id).scalar_one() is False
