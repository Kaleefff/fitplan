"""Own foods in every food read (DB-18, FR-P13, D29; api-rules.md "Own foods").

Isolation: user A never sees user B's own food in the food list, the food detail, a
nutrition log, an own diet plan, the excluded foods or a recognition review. Database
only: an own food is never in the generator's foods, `eligible_foods`, the single-food
suggestions or the recognition labels, even when it would score best. The write side is
tests/db/test_custom_foods.py. Uses the fixtures of the diet plan tests (the whole seed
over HTTP); skipped without PostgreSQL.
"""

import asyncio
import uuid
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.repositories.diet_plans import SqlDietPlanUnitOfWork
from app.db.repositories.library import SqlLibraryRepository
from app.db.repositories.recognition import Detection, FoodNotAvailableError
from app.db.repositories.recognition_store import SqlRecognitionStore
from app.db.session import database_url
from tests.db import test_diet_plans as diet
from tests.db.test_diet_plans import TEST_DB, _generate, _login, _rows

api = diet.api
seeded = diet.seeded
migrated_db = diet.migrated_db
_close_sync_engine = diet._close_sync_engine

FOODS = "/api/v1/foods"
LOGS = "/api/v1/nutrition-logs"
PLANS = "/api/v1/diet-plans"
EXCLUDED = "/api/v1/users/me/excluded-foods"
SUGGESTIONS = "/api/v1/nutrition/suggestions"
EVERYTHING = {"limit": 100}


def _sql(sql: str, **params) -> None:
    with diet._sync_engine().begin() as db:
        db.execute(diet.text(sql), params)


def _user_id(email: str) -> int:
    return _rows("SELECT id FROM app_user WHERE email = :e", e=email)[0].id


def _own_food(user_id: int, name: str = "Soy yoghurt", per_100g=(100, 10, 5, 10)) -> int:
    kcal, protein, fat, carbs = per_100g
    with diet._sync_engine().begin() as db:
        return db.execute(
            diet.text(
                "INSERT INTO food_item (user_id, name, cals_per_100g, protein_per_100g,"
                " fat_per_100g, carbs_per_100g, diet_role, suitable_meal_types,"
                " is_vegetarian, is_vegan, default_portion_g, min_portion_g, max_portion_g,"
                " portion_step_g)"
                " VALUES (:u, :n, :k, :p, :f, :c, 'other',"
                " '{breakfast,lunch,dinner,snack}', true, true, 100, 1, 2000, 1) RETURNING id"
            ),
            {"u": user_id, "n": name, "k": kcal, "p": protein, "f": fat, "c": carbs},
        ).scalar_one()


def _two_users(api) -> tuple[dict, dict, int]:
    """Ann with an own food, Bob with none; returns both headers and Ann's food id."""
    ann = _login(api, email="ann@example.com")
    bob = _login(api, email="bob@example.com")
    return ann, bob, _own_food(_user_id("ann@example.com"))


def _log(api, headers, food_id: int):
    return api.post(
        LOGS,
        json={
            "client_uuid": str(uuid.uuid4()),
            "log_date": diet.TODAY.isoformat(),
            "meal_type": "snack",
            "items": [{"food_item_id": food_id, "grams": 150}],
        },
        headers=headers,
    )


def _store_call(method):
    """Runs `method(sessions)` against the test database with its own engine."""

    async def run():
        engine = create_async_engine(database_url().set(database=TEST_DB))
        try:
            return await method(async_sessionmaker(engine, expire_on_commit=False))
        finally:
            await engine.dispose()

    return asyncio.run(run())


# ---------------------------------------------------------------- isolation


def test_the_food_list_shows_database_foods_and_the_users_own_only(api):
    ann, bob, food = _two_users(api)

    anns = api.get(FOODS, params={"q": "Soy yoghurt", **EVERYTHING}, headers=ann).json()
    bobs = api.get(FOODS, params={"q": "Soy yoghurt", **EVERYTHING}, headers=bob).json()

    assert food in {f["id"] for f in anns["items"]}
    assert food not in {f["id"] for f in bobs["items"]}
    assert anns["total"] == bobs["total"] + 1


def test_custom_only_lists_the_own_foods_and_inactive_ones_are_hidden(api):
    _ann, _bob, food = _two_users(api)
    old = _own_food(_user_id("ann@example.com"), "Old yoghurt")
    _sql("UPDATE food_item SET is_active = false WHERE id = :f", f=old)

    async def read(sessions):
        library = SqlLibraryRepository(sessions)
        ann_id = _user_id("ann@example.com")
        return (
            await library.list_foods(ann_id, custom_only=True),
            await library.list_foods(ann_id, q="yoghurt", limit=100),
        )

    own, searched = _store_call(read)

    assert [(f.id, f.is_custom) for f in own.items] == [(food, True)]
    assert own.total == 1
    assert old not in {f.id for f in searched.items}
    assert not any(f.is_custom for f in searched.items if f.id != food)


def test_the_food_detail_of_another_users_food_is_404(api):
    ann, bob, food = _two_users(api)

    assert api.get(f"{FOODS}/{food}", headers=ann).status_code == 200
    assert api.get(f"{FOODS}/{food}", headers=bob).status_code == 404


def test_another_users_food_cannot_be_logged(api):
    ann, bob, food = _two_users(api)

    assert _log(api, ann, food).status_code == 201
    response = _log(api, bob, food)

    assert response.status_code == 422, response.text
    assert [(d["field"], d["code"]) for d in response.json()["details"]] == [
        ("body.items.0.food_item_id", "not_found")
    ]
    assert (
        _rows(
            "SELECT count(*) AS n FROM nutrition_log WHERE user_id = :u",
            u=_user_id("bob@example.com"),
        )[0].n
        == 0
    )


def test_another_users_food_cannot_be_planned(api):
    ann, bob, food = _two_users(api)
    meal = {"day_index": 1, "meal_type": "snack", "items": [{"food_item_id": food, "grams": 100}]}

    mine = api.post(PLANS, json={"daily_cal_goal": 2000, "meals": [meal]}, headers=ann)
    theirs = api.post(PLANS, json={"daily_cal_goal": 2000, "meals": [meal]}, headers=bob)

    assert mine.status_code == 201, mine.text
    assert theirs.status_code == 422, theirs.text
    assert [(d["field"], d["code"]) for d in theirs.json()["details"]] == [
        ("body.meals.0.items.0.food_item_id", "unknown_food")
    ]


def test_an_own_food_cannot_be_excluded_and_another_users_never_shows(api):
    """Excluded foods only filter the generator, which reads database foods only."""
    ann, bob, food = _two_users(api)

    response = api.put(EXCLUDED, json={"food_item_ids": [food]}, headers=ann)
    assert response.status_code == 422, response.text

    # a row written outside the API (no route can) is still never shown to Bob
    _sql(
        "INSERT INTO user_excluded_food (user_id, food_item_id) VALUES (:u, :f)",
        u=_user_id("bob@example.com"),
        f=food,
    )
    assert api.get(EXCLUDED, headers=bob).json() == []


def test_a_recognition_review_prices_the_users_own_food_only(api):
    _two_users(api)
    food = _rows("SELECT id FROM food_item WHERE user_id IS NOT NULL")[0].id
    ann, bob = _user_id("ann@example.com"), _user_id("bob@example.com")

    async def price(sessions):
        store = SqlRecognitionStore(sessions)
        mine = await store.price_item(ann, food, 150)
        with pytest.raises(FoodNotAvailableError):
            await store.price_item(bob, food, 150)
        return mine

    priced = _store_call(price)
    assert (priced.food_item_id, priced.grams, priced.nutrition.kcal) == (food, 150.0, 150.0)


# ---------------------------------------------------------------- database foods only


def test_the_generator_foods_eligible_foods_and_labels_never_hold_an_own_food(api):
    ann, _bob, food = _two_users(api)
    ann_id = _user_id("ann@example.com")

    async def read(sessions):
        async with SqlDietPlanUnitOfWork(sessions)() as store:
            generator = await store.foods()
        eligible = await SqlLibraryRepository(sessions).eligible_foods(ann_id)
        recognition = SqlRecognitionStore(sessions)
        labels = await recognition.active_labels()
        matched, _ = await recognition.match(ann_id, [Detection("soy yoghurt", 0.9, 150.0, ())])
        return generator, eligible, labels, matched

    generator, eligible, labels, matched = _store_call(read)

    assert food not in {f.id for f in generator}
    assert generator and food not in {f.id for f in eligible}
    assert "soy yoghurt" not in labels
    assert [item.food_item_id for item in matched] == [None]

    plan = _generate(api, ann)
    assert plan.status_code == 201, plan.text
    planned = {item["food_item_id"] for m in plan.json()["meals"] for item in m["items"]}
    assert food not in planned


def test_an_own_food_is_never_a_single_food_suggestion_even_when_it_fits_best(api):
    """Its macros match the remaining targets exactly, so it would score 0 (10.4)."""
    ann = _login(api, email="ann@example.com")
    plan = _generate(api, ann).json()
    accepted = api.post(f"{PLANS}/{plan['id']}/accept", headers=ann)
    assert accepted.status_code == 200, accepted.text
    goals = accepted.json()
    scale = Decimal(goals["daily_cal_goal"]) / 300  # 300 kcal per 100 g
    per_100g = (
        300,
        round(Decimal(goals["protein_goal"]) / scale, 2),
        round(Decimal(goals["fat_goal"]) / scale, 2),
        round(Decimal(goals["carbs_goal"]) / scale, 2),
    )
    food = _own_food(_user_id("ann@example.com"), "Perfect shake", per_100g)

    body = api.get(SUGGESTIONS, headers=ann).json()

    assert body["status"] == "ok"
    assert food not in {s["food_item_id"] for s in body["suggestions"]}
