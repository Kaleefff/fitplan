"""Own food endpoints on PostgreSQL (B-31; FR-P13, D29, algorithms.md 13.4).

The repository rules are DB-18's (test_custom_foods.py, test_own_food_reads.py); these
tests check the HTTP layer: status codes, error fields, `is_custom`, "My foods", the 404
for another user's, a database or a deactivated food on every read and write, and the
13.4 vector from the app's converted values to a log. Uses the fixtures of the diet plan
tests (the whole seed); skipped without PostgreSQL.
"""

import uuid

from tests.db import test_diet_plans as diet
from tests.db.test_diet_plans import TODAY, _login, _rows

api = diet.api
seeded = diet.seeded
migrated_db = diet.migrated_db
_close_sync_engine = diet._close_sync_engine

FOODS = "/api/v1/foods"
LOGS = "/api/v1/nutrition-logs"
EVERYTHING = {"limit": 100}


def _allergen(name: str) -> int:
    return _rows("SELECT id FROM allergen WHERE name = :n", n=name)[0].id


def _database_food(name: str = "Chicken breast, roasted") -> int:
    return _rows("SELECT id FROM food_item WHERE name = :n AND user_id IS NULL", n=name)[0].id


def _body(**changes) -> dict:
    """algorithms.md 13.4: a 50 g bar of 250 kcal, P 10, F 9, C 30, as the app converts
    it to 100 g (value x 100 / serving_g)."""
    return {
        "name": "Protein bar, homemade",
        "cals_per_100g": 500,
        "protein_per_100g": 20,
        "fat_per_100g": 18,
        "carbs_per_100g": 60,
        "serving_g": 50,
        "is_vegetarian": True,
    } | changes


def _create(api, headers, **changes) -> dict:
    response = api.post(FOODS, json=_body(**changes), headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _details(response, status: int) -> list[tuple[str | None, str]]:
    assert response.status_code == status, response.text
    return [(d.get("field"), d["code"]) for d in response.json()["details"]]


def _names(api, headers, **params) -> list[str]:
    response = api.get(FOODS, params={**EVERYTHING, **params}, headers=headers)
    assert response.status_code == 200, response.text
    return [f["name"] for f in response.json()["items"]]


def _log(api, headers, food_id: int, grams: float = 75):
    return api.post(
        LOGS,
        json={
            "client_uuid": str(uuid.uuid4()),
            "log_date": TODAY.isoformat(),
            "meal_type": "snack",
            "items": [{"food_item_id": food_id, "grams": grams}],
        },
        headers=headers,
    )


# ---------------------------------------------------------------- create and read


def test_create_returns_the_food_marked_custom_with_the_13_4_fields(api):
    headers = _login(api)
    milk = _allergen("Milk")

    created = _create(api, headers, name="  Protein bar, homemade  ", allergen_ids=[milk])

    assert created == {
        "id": created["id"],
        "name": "Protein bar, homemade",
        "cals_per_100g": 500.0,
        "protein_per_100g": 20.0,
        "fat_per_100g": 18.0,
        "carbs_per_100g": 60.0,
        "diet_role": "other",
        "suitable_meal_types": ["breakfast", "lunch", "dinner", "snack"],
        "is_vegetarian": True,
        "is_vegan": False,
        "default_portion_g": 50.0,
        "min_portion_g": 1.0,
        "max_portion_g": 2000.0,
        "portion_step_g": 1.0,
        "category_ids": [],
        "allergen_ids": [milk],
        "is_custom": True,
    }
    assert api.get(f"{FOODS}/{created['id']}", headers=headers).json() == created


def test_without_a_serving_the_portion_is_100_g_and_values_round_as_stored(api):
    headers = _login(api)

    created = _create(api, headers, serving_g=None, cals_per_100g=123.456, fat_per_100g=1.005)

    assert (created["default_portion_g"], created["cals_per_100g"], created["fat_per_100g"]) == (
        100.0,
        123.46,
        1.01,
    )


def test_my_foods_and_the_food_list(api):
    headers = _login(api)
    food = _create(api, headers)

    assert _names(api, headers, custom_only=True) == ["Protein bar, homemade"]
    assert "Protein bar, homemade" in _names(api, headers, q="protein bar")
    database = api.get(FOODS, params={"limit": 1}, headers=headers).json()["items"][0]
    assert database["is_custom"] is False
    assert food["is_custom"] is True


def test_the_13_4_vector_end_to_end(api):
    """Stored per 100 g: 500 kcal, P 20, F 18, C 60; 75 g logged: 375, 15.0, 13.5, 45.0."""
    headers = _login(api)
    food = _create(api, headers)

    log = _log(api, headers, food["id"], 75)

    assert log.status_code == 201, log.text
    body = log.json()
    assert (
        body["actual_cals"],
        body["actual_protein"],
        body["actual_fat"],
        body["actual_carbs"],
    ) == (375.0, 15.0, 13.5, 45.0)
    assert body["items"] == [
        {"food_item_id": food["id"], "name": "Protein bar, homemade", "grams": 75.0}
    ]


# ---------------------------------------------------------------- isolation (T-05)


def test_another_user_gets_404_on_every_read_and_write_and_cannot_log_it(api):
    ann = _login(api)
    food = _create(api, ann)
    bob = _login(api, email="bob@example.com")
    url = f"{FOODS}/{food['id']}"

    assert "Protein bar, homemade" not in _names(api, bob, q="Protein bar")
    assert _names(api, bob, custom_only=True) == []
    assert api.get(url, headers=bob).status_code == 404
    assert api.patch(url, json={"name": "Mine"}, headers=bob).status_code == 404
    assert api.delete(url, headers=bob).status_code == 404
    assert _details(_log(api, bob, food["id"]), 422) == [("body.items.0.food_item_id", "not_found")]
    assert api.get(url, headers=ann).json() == food  # unchanged


def test_database_foods_are_read_only(api):
    headers = _login(api)
    url = f"{FOODS}/{_database_food()}"

    assert api.patch(url, json={"name": "Mine"}, headers=headers).status_code == 404
    assert api.delete(url, headers=headers).status_code == 404
    assert api.get(url, headers=headers).json()["name"] == "Chicken breast, roasted"


# ---------------------------------------------------------------- names and the limit


def test_names_are_unique_per_user_in_any_case_but_may_equal_a_database_name(api):
    headers = _login(api)
    _create(api, headers)
    _create(api, headers, name="Chicken breast, roasted")  # a database name

    duplicate = api.post(FOODS, json=_body(name="PROTEIN BAR, homemade"), headers=headers)

    assert _details(duplicate, 409) == [("body.name", "duplicate")]
    assert duplicate.json()["code"] == "conflict"
    other = _login(api, email="bob@example.com")
    assert _create(api, other)["name"] == "Protein bar, homemade"  # another user's name


def test_the_501st_active_food_is_409_limit_reached(api):
    headers = _login(api)
    user_id = _rows("SELECT id FROM app_user WHERE email = 'ann@example.com'")[0].id
    with diet._sync_engine().begin() as db:
        db.execute(
            diet.text(
                "INSERT INTO food_item (user_id, name, cals_per_100g, protein_per_100g,"
                " fat_per_100g, carbs_per_100g, diet_role, suitable_meal_types,"
                " default_portion_g, min_portion_g, max_portion_g, portion_step_g)"
                " SELECT :u, 'Food ' || n, 100, 1, 1, 1, 'other', '{snack}', 100, 1, 2000, 1"
                " FROM generate_series(1, 500) AS n"
            ),
            {"u": user_id},
        )

    response = api.post(FOODS, json=_body(), headers=headers)

    assert _details(response, 409) == [(None, "limit_reached")]


# ---------------------------------------------------------------- validation


def test_invalid_bodies_are_422_with_the_field_and_store_nothing(api):
    headers = _login(api)
    cases = [
        (_body(is_vegetarian=False, is_vegan=True), ("body.is_vegan", "vegan_not_vegetarian")),
        (
            _body(protein_per_100g=40, fat_per_100g=30, carbs_per_100g=30.01),
            ("body", "macros_over_100"),
        ),
        (_body(cals_per_100g=900.01), ("body.cals_per_100g", "less_than_equal")),
        (_body(protein_per_100g=-1), ("body.protein_per_100g", "greater_than_equal")),
        (_body(serving_g=0.5), ("body.serving_g", "greater_than_equal")),
        (_body(name="   "), ("body.name", "string_too_short")),
        (_body(name="x" * 151), ("body.name", "string_too_long")),
        (_body(allergen_ids=[999_999]), ("body.allergen_ids", "not_found")),
    ]
    for body, expected in cases:
        response = api.post(FOODS, json=body, headers=headers)
        assert _details(response, 422) == [expected], body
    repeated = api.post(FOODS, json=_body(allergen_ids=[1, 1]), headers=headers)
    assert _details(repeated, 422) == [("body.allergen_ids", "value_error")]
    assert _names(api, headers, custom_only=True) == []

    exactly = _create(api, headers, protein_per_100g=40, fat_per_100g=30, carbs_per_100g=30)
    assert exactly["is_custom"] is True  # P + F + C = 100 is allowed


# ---------------------------------------------------------------- PATCH


def test_patch_changes_the_sent_fields_and_checks_the_food_after_the_change(api):
    headers = _login(api)
    milk, peanuts = _allergen("Milk"), _allergen("Peanuts")
    food = _create(api, headers, allergen_ids=[milk])
    url = f"{FOODS}/{food['id']}"

    renamed = api.patch(url, json={"name": "Bar", "cals_per_100g": 480}, headers=headers)
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["name"], renamed.json()["cals_per_100g"]) == ("Bar", 480.0)
    assert renamed.json()["allergen_ids"] == [milk]  # not sent, kept

    portion = api.patch(url, json={"serving_g": None, "allergen_ids": [peanuts]}, headers=headers)
    assert (portion.json()["default_portion_g"], portion.json()["allergen_ids"]) == (
        100.0,
        [peanuts],
    )
    assert api.patch(url, json={"allergen_ids": []}, headers=headers).json()["allergen_ids"] == []

    # 20 + 18 + 60 stored; protein 30 gives 108
    assert _details(api.patch(url, json={"protein_per_100g": 30}, headers=headers), 422) == [
        ("body", "macros_over_100")
    ]
    assert api.patch(url, json={"is_vegetarian": False}, headers=headers).status_code == 200
    assert _details(api.patch(url, json={"is_vegan": True}, headers=headers), 422) == [
        ("body.is_vegan", "vegan_not_vegetarian")
    ]
    both = api.patch(url, json={"is_vegetarian": True, "is_vegan": True}, headers=headers)
    assert (both.json()["is_vegetarian"], both.json()["is_vegan"]) == (True, True)


def test_patch_rejects_an_empty_body_null_fields_and_a_taken_name(api):
    headers = _login(api)
    food = _create(api, headers)
    _create(api, headers, name="Oat bar")
    url = f"{FOODS}/{food['id']}"

    assert api.patch(url, json={}, headers=headers).status_code == 422
    assert api.patch(url, json={"name": None}, headers=headers).status_code == 422
    assert api.patch(url, json={"allergen_ids": None}, headers=headers).status_code == 422
    assert _details(api.patch(url, json={"name": "OAT BAR"}, headers=headers), 409) == [
        ("body.name", "duplicate")
    ]


# ---------------------------------------------------------------- DELETE (D29)


def test_deleting_a_logged_food_deactivates_it_and_frees_its_name(api):
    headers = _login(api)
    food = _create(api, headers)
    log = _log(api, headers, food["id"]).json()
    url = f"{FOODS}/{food['id']}"

    assert api.delete(url, headers=headers).status_code == 204

    assert api.get(url, headers=headers).status_code == 404
    assert api.patch(url, json={"name": "Again"}, headers=headers).status_code == 404
    assert api.delete(url, headers=headers).status_code == 404
    assert _names(api, headers, custom_only=True) == []
    logs = api.get(LOGS, headers=headers).json()["items"]
    assert [(entry["id"], entry["items"][0]["name"]) for entry in logs] == [
        (log["id"], "Protein bar, homemade")
    ]
    assert (
        _rows("SELECT is_active FROM food_item WHERE id = :f", f=food["id"])[0].is_active is False
    )
    again = _create(api, headers)  # the name is free again
    assert again["id"] != food["id"]


def test_an_unused_food_is_deleted_for_real(api):
    headers = _login(api)
    food = _create(api, headers)

    assert api.delete(f"{FOODS}/{food['id']}", headers=headers).status_code == 204
    assert _rows("SELECT id FROM food_item WHERE id = :f", f=food["id"]) == []


# ---------------------------------------------------------------- meal suggestions (10 step 1)


def test_an_own_plan_meal_with_an_own_food_is_suggested_until_its_allergen_is_added(api):
    """10 step 1 (B-31): in an own plan a meal is allowed while its foods are active and
    free of the user's allergens, own foods included. 175 g of the food give exactly the
    ideal 700 kcal (35 % of 2000) in the targets' proportions, so the meal scores 0."""
    headers = _login(api)
    milk = _allergen("Milk")
    food = _create(
        api,
        headers,
        name="Homemade shake",
        cals_per_100g=400,
        protein_per_100g=30,
        fat_per_100g=12,
        carbs_per_100g=43,
        allergen_ids=[milk],
    )
    meal = {
        "day_index": 1,
        "meal_type": "lunch",
        "items": [{"food_item_id": food["id"], "grams": 175}],
    }
    targets = {"daily_cal_goal": 2000, "protein_goal": 150, "fat_goal": 60, "carbs_goal": 215}
    plan = api.post("/api/v1/diet-plans", json=targets | {"meals": [meal]}, headers=headers)
    assert plan.status_code == 201, plan.text
    accepted = api.post(f"/api/v1/diet-plans/{plan.json()['id']}/accept", headers=headers)
    assert accepted.status_code == 200, accepted.text  # starts today: day 1
    meal_id = accepted.json()["meals"][0]["id"]

    before = api.get("/api/v1/nutrition/suggestions", headers=headers).json()
    allergy = api.put("/api/v1/users/me/allergies", json={"allergen_ids": [milk]}, headers=headers)
    assert allergy.status_code == 200, allergy.text
    after = api.get("/api/v1/nutrition/suggestions", headers=headers).json()

    first = before["suggestions"][0]
    assert (first["kind"], first["meal_id"], first["grams"]) == ("planned_meal", meal_id, 175.0)
    assert meal_id not in {s["meal_id"] for s in after["suggestions"]}
    assert after["suggestions"]  # single database foods are still suggested
    own = {s["food_item_id"] for s in before["suggestions"] + after["suggestions"]}
    assert food["id"] not in own  # never as a single food (D29)
