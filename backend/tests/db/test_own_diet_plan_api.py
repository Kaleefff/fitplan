"""Own targets and diet plans and their edits over HTTP on PostgreSQL (B-30; FR-P12,
FR-P16, algorithms.md 13.2 and 13.3, D28).

The store rules are DB-17's (test_own_plans.py); these tests check the routes: the 13.2
split and its vectors, `macros_match`, the warnings, the 5.1 default times, the merge of
a day's meals, every error code and field, and the loop targets-only plan -> accept ->
daily summary, suggestions and diet compliance. Uses the fixtures of the diet plan tests
(the whole seed); skipped without PostgreSQL.
"""

import uuid
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.domain.constants import Goal
from app.domain.nutrition import split_targets
from tests.db import test_diet_plans as diet
from tests.db.test_diet_plans import TODAY, _login, _rows

api = diet.api
seeded = diet.seeded
migrated_db = diet.migrated_db
_close_sync_engine = diet._close_sync_engine

PLANS = "/api/v1/diet-plans"
DAY = "/api/v1/diet-plans/{}/days/{}"


def _foods(n: int) -> list[int]:
    """Active database foods without allergens, by id."""
    return [
        row.id
        for row in _rows(
            "SELECT f.id FROM food_item f WHERE f.is_active AND NOT EXISTS"
            " (SELECT 1 FROM food_item_allergen a WHERE a.food_item_id = f.id)"
            " ORDER BY f.id LIMIT :n",
            n=n,
        )
    ]


def _food(name: str):
    return _rows("SELECT * FROM food_item WHERE name = :n", n=name)[0]


def _item(food_id: int, grams: float = 100) -> dict:
    return {"food_item_id": food_id, "grams": grams}


def _meal(day: int, meal_type: str, *food_ids: int, **extra) -> dict:
    items = [_item(f) for f in food_ids or _foods(1)]
    return {"day_index": day, "meal_type": meal_type, "items": items} | extra


def _create(api, headers, kcal: int = 2000, **fields):
    return api.post(PLANS, json={"daily_cal_goal": kcal} | fields, headers=headers)


def _created(api, headers, kcal: int = 2000, **fields) -> dict:
    response = _create(api, headers, kcal, **fields)
    assert response.status_code == 201, response.text
    return response.json()


def _details(response, status: int) -> list[tuple[str | None, str]]:
    assert response.status_code == status, response.text
    return [(d.get("field"), d["code"]) for d in response.json()["details"]]


def _targets(plan: dict) -> tuple:
    return (plan["daily_cal_goal"], plan["protein_goal"], plan["fat_goal"], plan["carbs_goal"])


def _accept(api, headers, plan_id: int) -> dict:
    response = api.post(f"{PLANS}/{plan_id}/accept", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _archived(api, headers) -> dict:
    first = _created(api, headers)
    _accept(api, headers, first["id"])
    _accept(api, headers, _created(api, headers)["id"])
    return first


MACROS = {"protein_goal": 150, "fat_goal": 60, "carbs_goal": 215}  # 600 + 540 + 860 = 2000


# ---------------------------------------------------------------- POST /diet-plans


def test_targets_only_plan_splits_the_kcal_as_13_2(api):
    headers = _login(api, goal="muscle_gain", profile="male")  # 80 kg

    plan = _created(api, headers, 2500)

    assert _targets(plan) == (2500, 144.0, 69.4, 324.8)  # the first 13.2 vector
    assert (plan["name"], plan["goal"], plan["source"], plan["status"]) == (
        "Custom diet, 2500 kcal",
        "muscle_gain",
        "custom",
        "draft",
    )
    assert (plan["meals_per_day"], plan["diet_type"], plan["meals"], plan["warnings"]) == (
        3,
        "omnivore",
        [],
        [],
    )


def test_the_plan_goal_drives_the_split_and_sent_fields_are_kept(api):
    headers = _login(api, goal="maintenance", profile="female")  # 60 kg

    plan = _created(
        api, headers, 1400, goal="weight_loss", name=" Cut ", meals_per_day=5, diet_type="vegan"
    )

    assert _targets(plan) == (1400, 120.0, 46.7, 125.0)  # the second 13.2 vector
    assert (plan["name"], plan["goal"], plan["meals_per_day"], plan["diet_type"]) == (
        "Cut",
        "weight_loss",
        5,
        "vegan",
    )


def test_a_goal_below_the_recommended_minimum_is_stored_with_a_warning(api):
    female = _login(api, goal="maintenance", profile="female")
    male = _login(api, goal="maintenance", profile="male", email="bob@example.com")
    nobody = _login(api, profile=None, email="cy@example.com")

    low = _created(api, female, 1100)
    assert low["warnings"] == [{"code": "below_recommended_minimum", "minimum": 1200}]
    # computed when read, on every read
    assert _accept(api, female, low["id"])["warnings"][0]["minimum"] == 1200
    active = api.get(f"{PLANS}/active", headers=female).json()
    assert active["warnings"] == [{"code": "below_recommended_minimum", "minimum": 1200}]
    assert _created(api, female, 1200)["warnings"] == []
    assert _created(api, male, 1400)["warnings"] == [
        {"code": "below_recommended_minimum", "minimum": 1500}
    ]
    without_profile = {"goal": "maintenance", "protein_goal": 80, "fat_goal": 35, "carbs_goal": 115}
    assert _created(api, nobody, 1100, **without_profile)["warnings"] == [
        {"code": "below_recommended_minimum", "minimum": 1200}
    ]


def test_without_a_profile_goal_and_macros_are_required(api):
    headers = _login(api, profile=None)

    assert _details(_create(api, headers), 422) == [
        ("body.goal", "missing"),
        ("body.protein_goal", "missing"),
        ("body.fat_goal", "missing"),
        ("body.carbs_goal", "missing"),
    ]
    assert [f for f, _ in _details(_create(api, headers, goal="strength"), 422)] == [
        "body.protein_goal",
        "body.fat_goal",
        "body.carbs_goal",
    ]
    plan = _created(api, headers, goal="strength", **MACROS)
    assert _targets(plan) == (2000, 150.0, 60.0, 215.0)


def test_macros_are_all_three_or_none_and_must_match_the_kcal(api):
    headers = _login(api)

    assert _details(_create(api, headers, protein_goal=150), 422) == [
        ("body.fat_goal", "missing"),
        ("body.carbs_goal", "missing"),
    ]
    # 4 * 150 + 9 * 60 + 4 * 300 = 2340: more than 10 % above 2000
    off = MACROS | {"carbs_goal": 300}
    assert _details(_create(api, headers, **off), 422) == [("body", "macros_mismatch")]
    # 2200 is exactly +10 %
    edge = MACROS | {"carbs_goal": 265}
    assert _targets(_created(api, headers, **edge)) == (2000, 150.0, 60.0, 265.0)


def test_meals_get_5_1_times_list_order_planned_values_and_allergy_warnings(api):
    headers = _login(api)
    plain, other = _foods(2)
    allergen, allergic_food = _rows(
        "SELECT a.allergen_id, a.food_item_id FROM food_item_allergen a"
        " JOIN food_item f ON f.id = a.food_item_id WHERE f.is_active"
        " ORDER BY a.food_item_id LIMIT 1"
    )[0]
    api.put("/api/v1/users/me/allergies", json={"allergen_ids": [allergen]}, headers=headers)

    plan = _created(
        api,
        headers,
        meals=[
            _meal(1, "dinner", plain, planned_time="18:15"),
            _meal(1, "breakfast", plain, allergic_food),
            _meal(1, "snack", other),  # no snack slot for 3 meals: the 5-meal row's
            _meal(2, "lunch", plain),
        ],
    )

    day1 = [m for m in plan["meals"] if m["day_index"] == 1]
    assert [(m["meal_order"], m["meal_type"], m["planned_time"]) for m in day1] == [
        (1, "dinner", "18:15:00"),
        (2, "breakfast", "08:00:00"),
        (3, "snack", "10:30:00"),
    ]
    lunch = next(m for m in plan["meals"] if m["day_index"] == 2)
    assert lunch["planned_time"] == "13:00:00"
    food = _rows("SELECT * FROM food_item WHERE id = :i", i=plain)[0]
    kcal = int(Decimal(str(food.cals_per_100g)).quantize(Decimal(1), ROUND_HALF_UP))
    assert (lunch["planned_cals"], lunch["planned_protein"]) == (kcal, float(food.protein_per_100g))
    assert [(i["food_item_id"], i["allergy_warning"]) for i in day1[1]["items"]] == [
        (plain, False),
        (allergic_food, True),
    ]
    assert _accept(api, headers, plan["id"])["status"] == "active"  # warnings never block


def test_meal_errors_have_the_body_path(api):
    headers = _login(api)
    food = _foods(1)[0]

    unknown = _meal(1, "lunch") | {"items": [_item(999_999)]}
    assert _details(_create(api, headers, meals=[unknown]), 422) == [
        ("body.meals.0.items.0.food_item_id", "unknown_food")
    ]
    twice = _meal(1, "lunch", food, food)
    assert _details(_create(api, headers, meals=[_meal(2, "lunch"), twice]), 422) == [
        ("body.meals.1.items.1.food_item_id", "duplicate")
    ]
    four = [_meal(1, t) for t in ("breakfast", "lunch", "dinner")] + [_meal(2, "lunch")]
    four.append(_meal(1, "snack"))
    assert _details(_create(api, headers, meals=four), 422) == [("body.meals.4", "too_long")]
    oils = [
        _food(name).id
        for name in ("Olive oil", "Rapeseed oil", "Sunflower oil", "Flaxseed oil", "Lard", "Ghee")
    ]
    heavy = _meal(1, "lunch") | {"items": [_item(f, 2000) for f in oils]}  # > 9999.99 g fat
    assert _details(_create(api, headers, meals=[heavy]), 422) == [
        ("body.meals.0.items", "too_large")
    ]
    assert _rows("SELECT count(*) FROM diet_plan")[0][0] == 0  # nothing stored


def test_create_checks_the_own_plan_ranges(api):
    headers = _login(api)
    food = _foods(1)[0]
    meal = _meal(1, "lunch", food)
    for body in (
        {"daily_cal_goal": 999},
        {"daily_cal_goal": 6001},
        {"daily_cal_goal": 2000, **MACROS, "protein_goal": 601},
        {"daily_cal_goal": 2000, "meals_per_day": 6},
        {"daily_cal_goal": 2000, "meals_per_day": 2},
        {"daily_cal_goal": 2000, "name": "  "},
        {"daily_cal_goal": 2000, "goal": None},
        {"daily_cal_goal": 2000, "meals": [meal | {"day_index": 8}]},
        {"daily_cal_goal": 2000, "meals": [meal | {"items": []}]},
        {"daily_cal_goal": 2000, "meals": [meal | {"items": [_item(food, 0)]}]},
        {"daily_cal_goal": 2000, "meals": [meal | {"items": [_item(food, 2001)]}]},
        {"daily_cal_goal": 2000, "meals": [meal | {"items": [_item(f) for f in _foods(11)]}]},
    ):
        assert api.post(PLANS, json=body, headers=headers).status_code == 422, body


def test_an_own_draft_replaces_a_generated_one_and_generating_replaces_an_own_draft(api):
    headers = _login(api)
    generated = diet._generate(api, headers).json()
    assert (generated["source"], generated["warnings"]) == ("generated", [])

    own = _created(api, headers)
    assert api.get(f"{PLANS}/{generated['id']}", headers=headers).status_code == 404

    again = diet._generate(api, headers)
    assert again.status_code == 201 and again.json()["source"] == "generated"
    assert api.get(f"{PLANS}/{own['id']}", headers=headers).status_code == 404


# ---------------------------------------------------------------- PATCH /diet-plans/{id}


def test_patch_kcal_alone_splits_again_and_macros_alone_are_checked(api):
    headers = _login(api, goal="maintenance", profile="male")  # 80 kg
    plan = _created(api, headers, meals=[_meal(1, "lunch")])
    url = f"{PLANS}/{plan['id']}"

    resplit = api.patch(url, json={"daily_cal_goal": 2600}, headers=headers)
    assert resplit.status_code == 200, resplit.text
    split = split_targets(Decimal(80), Goal.MAINTENANCE, 2600)
    assert _targets(resplit.json()) == (
        2600,
        float(split.protein_g),
        float(split.fat_g),
        float(split.carbs_g),
    )
    assert resplit.json()["meals"] == plan["meals"]  # meals are not changed

    # against the stored 2600: 4 * 150 + 9 * 60 + 4 * 215 = 2000 is off by 23 %
    assert _details(api.patch(url, json=MACROS, headers=headers), 422) == [
        ("body", "macros_mismatch")
    ]
    both = api.patch(url, json={"daily_cal_goal": 2000, **MACROS}, headers=headers)
    assert _targets(both.json()) == (2000, 150.0, 60.0, 215.0)

    regoaled = api.patch(url, json={"goal": "strength", "name": "New"}, headers=headers)
    assert _targets(regoaled.json()) == (2000, 150.0, 60.0, 215.0)  # goal alone keeps them
    assert (regoaled.json()["goal"], regoaled.json()["name"]) == ("strength", "New")


def test_patch_plan_errors(api):
    headers = _login(api)
    bob = _login(api, email="bob@example.com")
    nobody = _login(api, profile=None, email="cy@example.com")
    plan = _created(api, headers)
    url = f"{PLANS}/{plan['id']}"

    for body in ({}, {"name": None}, {"daily_cal_goal": None}, {"daily_cal_goal": 999}):
        assert api.patch(url, json=body, headers=headers).status_code == 422, body
    assert _details(api.patch(url, json={"fat_goal": 60}, headers=headers), 422) == [
        ("body.protein_goal", "missing"),
        ("body.carbs_goal", "missing"),
    ]
    assert api.patch(url, json={"name": "x"}, headers=bob).status_code == 404
    archived = _archived(api, headers)
    archived_url = f"{PLANS}/{archived['id']}"
    assert (
        api.patch(archived_url, json={"daily_cal_goal": 2100}, headers=headers).status_code == 409
    )

    own = _created(api, nobody, goal="strength", **MACROS)
    assert [
        f
        for f, _ in _details(
            api.patch(f"{PLANS}/{own['id']}", json={"daily_cal_goal": 2100}, headers=nobody), 422
        )
    ] == ["body.protein_goal", "body.fat_goal", "body.carbs_goal"]


# ---------------------------------------------------------------- PUT .../days/{day_index}


def test_replace_day_merges_meals_by_id(api):
    headers = _login(api)
    first, second, third = _foods(3)
    plan = _created(
        api,
        headers,
        meals=[
            _meal(1, "breakfast", first),
            _meal(1, "lunch", second),
            _meal(2, "dinner", third),
        ],
    )
    breakfast, lunch = (m for m in plan["meals"] if m["day_index"] == 1)
    day2 = [m for m in plan["meals"] if m["day_index"] == 2]

    response = api.put(
        DAY.format(plan["id"], 1),
        json={
            "meals": [
                {"meal_type": "dinner", "items": [_item(third, 150)]},  # new
                {"id": breakfast["id"], "meal_type": "breakfast", "items": [_item(second)]},
            ]
        },
        headers=headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    day1 = [m for m in body["meals"] if m["day_index"] == 1]
    assert [(m["meal_order"], m["meal_type"], m["planned_time"]) for m in day1] == [
        (1, "dinner", "19:00:00"),
        (2, "breakfast", "08:00:00"),
    ]
    kept = day1[1]
    assert kept["id"] == breakfast["id"]
    assert [(i["food_item_id"], i["grams"]) for i in kept["items"]] == [(second, 100.0)]
    assert lunch["id"] not in {m["id"] for m in body["meals"]}  # left out: deleted
    assert [m for m in body["meals"] if m["day_index"] == 2] == day2  # other days untouched

    cleared = api.put(DAY.format(plan["id"], 1), json={"meals": []}, headers=headers)
    assert [m["day_index"] for m in cleared.json()["meals"]] == [2]


def test_replace_day_errors(api):
    headers = _login(api)
    bob = _login(api, email="bob@example.com")
    food = _foods(1)[0]
    plan = _created(api, headers, meals=[_meal(1, "lunch"), _meal(2, "lunch")])
    day2_meal = next(m["id"] for m in plan["meals"] if m["day_index"] == 2)
    url = DAY.format(plan["id"], 1)
    lunch = {"meal_type": "lunch", "items": [_item(food)]}

    def put(meals, who=headers, to=url):
        return api.put(to, json={"meals": meals}, headers=who)

    assert _details(put([lunch | {"id": day2_meal}]), 422) == [("body.meals.0.id", "unknown_id")]
    assert _details(put([lunch | {"items": [_item(999_999)]}]), 422) == [
        ("body.meals.0.items.0.food_item_id", "unknown_food")
    ]
    assert _details(put([lunch] * 4), 422) == [("body.meals", "too_long")]  # meals_per_day 3
    assert put([lunch] * 6).status_code == 422  # above 5 for any plan
    assert put([lunch], to=DAY.format(plan["id"], 8)).status_code == 422
    assert put([lunch], who=bob).status_code == 404
    assert put([lunch], to=DAY.format(999_999, 1)).status_code == 404
    archived = _archived(api, headers)
    assert put([lunch], to=DAY.format(archived["id"], 1)).status_code == 409


# ---------------------------------------------------------------- the whole loop


def test_a_targets_only_plan_drives_summary_suggestions_and_diet_compliance(api):
    """FR-P12 with FR-A3, FR-N5 and FR-R2: own targets without meals work everywhere."""
    headers = _login(api)
    plan = _created(api, headers, 2000, **MACROS)
    _accept(api, headers, plan["id"])  # starts today

    summary = api.get("/api/v1/nutrition/daily-summary", headers=headers)
    assert summary.status_code == 200, summary.text
    assert summary.json()["targets"] == {"kcal": 2000, "protein": 150, "fat": 60, "carbs": 215}

    suggestions = api.get("/api/v1/nutrition/suggestions", headers=headers)
    assert suggestions.status_code == 200, suggestions.text
    assert suggestions.json()["status"] == "ok"
    assert suggestions.json()["suggestions"]
    assert {s["kind"] for s in suggestions.json()["suggestions"]} == {"food"}  # no planned meals

    # 7 distinct days with a record (FR-R5): 6 weigh-ins before today and today's log
    for days_ago in range(1, 7):
        weigh_in = api.post(
            "/api/v1/body-metrics",
            json={"measured_on": (TODAY - timedelta(days_ago)).isoformat(), "weight": 80},
            headers=headers,
        )
        assert weigh_in.status_code == 201, weigh_in.text
    oil = _food("Olive oil")
    grams = round(2000 / float(oil.cals_per_100g) * 100, 1)  # about 2000 kcal: within 10 %
    log = api.post(
        "/api/v1/nutrition-logs",
        json={
            "client_uuid": str(uuid.uuid4()),
            "log_date": TODAY.isoformat(),
            "meal_type": "lunch",
            "items": [_item(oil.id, grams)],
        },
        headers=headers,
    )
    assert log.status_code == 201, log.text

    analytics = api.get("/api/v1/analytics/summary", params={"period": "week"}, headers=headers)
    assert analytics.status_code == 200, analytics.text
    assert (analytics.json()["status"], analytics.json()["diet_compliance_pct"]) == ("ok", 100.0)
    reached = api.get("/api/v1/nutrition/suggestions", headers=headers).json()
    assert reached["status"] == "target_reached"
