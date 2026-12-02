"""One-off items over HTTP on PostgreSQL (B-31; FR-P14, algorithms.md 13.5).

The store rules are DB-18's (test_one_off_items.py); these tests check the routes: the
13.5 vector end to end, a log of one-off items only in the list, the daily summary and
the analytics calories, PATCH of each kind, and every 422 with its field. Uses the
fixtures of the diet plan tests (the whole seed); skipped without PostgreSQL.
"""

import uuid
from datetime import timedelta

from tests.db import test_diet_plans as diet
from tests.db.test_diet_plans import TODAY, _login, _rows

api = diet.api
seeded = diet.seeded
migrated_db = diet.migrated_db
_close_sync_engine = diet._close_sync_engine

LOGS = "/api/v1/nutrition-logs"
BAR = {"name": "Chocolate bar", "kcal": 244, "protein": 4.3, "fat": 12.0, "carbs": 30.5}


def _chicken() -> int:
    """165 kcal, P 31.00, F 3.57, C 0 per 100 g."""
    name = "Chicken breast, roasted"
    return _rows("SELECT id FROM food_item WHERE name = :n AND user_id IS NULL", n=name)[0].id


def _body(items=(), custom=(), **fields) -> dict:
    return {
        "client_uuid": str(uuid.uuid4()),
        "log_date": TODAY.isoformat(),
        "meal_type": "snack",
        "items": list(items),
        "custom_items": list(custom),
    } | fields


def _created(api, headers, **body) -> dict:
    response = api.post(LOGS, json=_body(**body), headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _totals(log: dict) -> tuple:
    return (log["actual_cals"], log["actual_protein"], log["actual_fat"], log["actual_carbs"])


def _details(response, status: int) -> list[tuple[str | None, str]]:
    assert response.status_code == status, response.text
    return [(d.get("field"), d["code"]) for d in response.json()["details"]]


def test_the_13_5_vector_end_to_end(api):
    """100 g of chicken + a one-off chocolate bar: 409 kcal, P 35.30, F 15.57, C 30.50."""
    headers = _login(api)

    log = _created(api, headers, items=[{"food_item_id": _chicken(), "grams": 100}], custom=[BAR])

    assert _totals(log) == (409.0, 35.3, 15.57, 30.5)
    assert log["custom_items"] == [{"id": log["custom_items"][0]["id"], "grams": None} | BAR]
    listed = api.get(LOGS, headers=headers).json()["items"]
    assert listed == [log]


def test_a_log_of_one_off_items_only_counts_in_the_summary_and_the_analytics_calories(api):
    """tasks.md B-31 Done; `items` may be left out."""
    headers = _login(api)
    body = _body(custom=[BAR, BAR | {"name": "Juice", "kcal": 56, "grams": 250}])
    del body["items"]

    response = api.post(LOGS, json=body, headers=headers)

    assert response.status_code == 201, response.text
    log = response.json()
    assert (log["items"], [c["name"] for c in log["custom_items"]]) == (
        [],
        ["Chocolate bar", "Juice"],
    )
    assert log["custom_items"][1]["grams"] == 250.0
    summary = api.get("/api/v1/nutrition/daily-summary", headers=headers).json()
    assert summary["totals"]["kcal"] == 300.0
    assert [entry["id"] for entry in summary["logs"]] == [log["id"]]
    # 7 distinct days with a record (FR-R5): 6 weigh-ins before today and today's log
    for days_ago in range(1, 7):
        weigh_in = api.post(
            "/api/v1/body-metrics",
            json={"measured_on": (TODAY - timedelta(days_ago)).isoformat(), "weight": 80},
            headers=headers,
        )
        assert weigh_in.status_code == 201, weigh_in.text
    chart = api.get("/api/v1/analytics/charts/calories", params={"period": "week"}, headers=headers)
    assert chart.status_code == 200, chart.text
    assert {p["date"]: p["value"] for p in chart.json()["points"]}[TODAY.isoformat()] == 300.0


def test_patch_replaces_each_kind_only_when_sent(api):
    headers = _login(api)
    log = _created(api, headers, items=[{"food_item_id": _chicken(), "grams": 100}], custom=[BAR])
    url = f"{LOGS}/{log['id']}"

    custom = api.patch(url, json={"custom_items": [BAR | {"kcal": 100}]}, headers=headers)
    assert custom.status_code == 200, custom.text
    assert (custom.json()["items"], _totals(custom.json())) == (
        log["items"],
        (265.0, 35.3, 15.57, 30.5),
    )

    food = api.patch(url, json={"items": []}, headers=headers)
    assert (food.json()["items"], len(food.json()["custom_items"])) == ([], 1)
    assert _totals(food.json()) == (100.0, 4.3, 12.0, 30.5)

    assert _details(api.patch(url, json={"custom_items": []}, headers=headers), 422) == [
        ("body.items", "empty_log")
    ]
    assert api.patch(url, json={"custom_items": None}, headers=headers).status_code == 422
    assert api.get(LOGS, headers=headers).json()["items"][0] == food.json()  # unchanged


def test_invalid_logs_are_422_with_the_field_and_store_nothing(api):
    headers = _login(api)
    cases = [
        (_body(), ("body.items", "empty_log")),
        (_body(custom=[BAR] * 21), ("body.custom_items", "too_long")),
        (_body(custom=[BAR | {"kcal": 5000.01}]), ("body.custom_items.0.kcal", "less_than_equal")),
        (_body(custom=[BAR | {"fat": 500.5}]), ("body.custom_items.0.fat", "less_than_equal")),
        (
            _body(custom=[BAR | {"grams": 0.05}]),
            ("body.custom_items.0.grams", "greater_than_equal"),
        ),
        (_body(custom=[BAR | {"name": " "}]), ("body.custom_items.0.name", "string_too_short")),
        (
            _body(
                items=[{"food_item_id": _chicken(), "grams": 3000}],  # 4950 kcal
                custom=[BAR | {"kcal": 5000}, BAR | {"kcal": 50}],
            ),
            ("body.items", "too_large"),
        ),
    ]
    for body, expected in cases:
        assert _details(api.post(LOGS, json=body, headers=headers), 422) == [expected], expected
    assert api.get(LOGS, headers=headers).json()["total"] == 0

    twenty = _created(api, headers, custom=[BAR] * 20)
    assert len(twenty["custom_items"]) == 20
