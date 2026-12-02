"""T-05 security review on PostgreSQL (tasks.md T-05): user A cannot read user B, custom
exercises (FR-P10) and own foods (FR-P13) included, and injection into queries.

Ann creates one row of every kind the API stores per user; Bob reads her ids and his lists.
Every read answers exactly as for a missing row (api-rules.md "Conventions"). Recognitions
(MongoDB) are covered in tests/api/test_t05_security.py. Uses the fixtures of the training
plan tests (whole seed, reloaded per test); skipped without PostgreSQL.
"""

from datetime import timedelta

import pytest

from tests.db import test_training_plans as plans
from tests.db.test_training_plans import _generate, _login, _scalar

api = plans.api
sessions = plans.sessions
migrated_db = plans.migrated_db
_close_sync_engine = plans._close_sync_engine

V1 = "/api/v1"
PROFILE = {
    "age": 30,
    "sex": "female",
    "current_weight": 70,
    "height": 168,
    "activity_level_pal": 1.55,
    "goal": "maintenance",
    "experience_level": "beginner",
    "equipment": "gym",
    "target_value": 65,
}


def _today():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("Europe/Warsaw")).date()  # the default app_user.timezone


def _ok(response, status=200) -> dict:
    assert response.status_code == status, response.text
    return response.json() if response.content else {}


@pytest.fixture
def ann_rows(api) -> tuple[dict, dict]:
    """Ann (user 1) with one row of every kind; returns her headers and the ids."""
    ann = _login(api)
    _ok(api.put(f"{V1}/users/me/profile", json=PROFILE, headers=ann))
    injury_type = api.get(f"{V1}/injury-types", headers=ann).json()[0]["id"]
    group = api.get(f"{V1}/muscle-groups", headers=ann).json()[0]["id"]
    today = _today()
    ids: dict = {}
    ids["injury"] = _ok(
        api.post(
            f"{V1}/users/me/injuries",
            json={
                "injury_type_id": injury_type,
                "affected_muscle_group_id": group,
                "severity": "mild",
                "start_date": today.isoformat(),
            },
            headers=ann,
        ),
        201,
    )["id"]
    plan = _ok(_generate(api, ann, goal="maintenance", equipment="gym"), 201)
    _ok(api.post(f"{V1}/training-plans/{plan['id']}/accept", headers=ann))
    session = plan["sessions"][0]
    slot = session["exercises"][0]
    ids |= {
        "training_plan": plan["id"],
        "session": session["id"],
        "slot": slot["id"],
        "slot_exercise": slot["exercise_id"],
    }
    diet = _ok(api.post(f"{V1}/diet-plans/generate", json={"meals_per_day": 3}, headers=ann), 201)
    ids |= {"diet_plan": diet["id"], "meal": diet["meals"][0]["id"]}
    ids["workout"] = _ok(
        api.post(
            f"{V1}/workouts",
            json={
                "training_session_id": session["id"],
                "log_date": today.isoformat(),
                "rpe_rating": 8,
                "exercises": [
                    {
                        "exercise_id": slot["exercise_id"],
                        "session_exercise_id": slot["id"],
                        "sort_order": 1,
                        "sets": [{"set_number": 1, "reps": 8, "weight": 20, "completed": True}],
                    }
                ],
            },
            headers=ann,
        ),
        201,
    )["workout"]["id"]
    food = api.get(f"{V1}/foods", params={"limit": 1}, headers=ann).json()["items"][0]["id"]
    ids["nutrition_log"] = _ok(
        api.post(
            f"{V1}/nutrition-logs",
            json={
                "log_date": today.isoformat(),
                "meal_type": "lunch",
                "items": [{"food_item_id": food, "grams": 100}],
            },
            headers=ann,
        ),
        201,
    )["id"]
    for days_ago in range(7):  # 7 days of history, so a report can be made
        body = {"measured_on": (today - timedelta(days=days_ago)).isoformat(), "weight": 70}
        metrics = _ok(api.post(f"{V1}/body-metrics", json=body, headers=ann), 201)
    ids["body_metrics"] = metrics["id"]
    ids["exercise"] = _ok(
        api.post(
            f"{V1}/exercises",
            json={
                "name": "Ann's towel row",
                "difficulty_level": "beginner",
                "equipment": "none",
                "primary_muscle_group_id": slot_group(slot["exercise_id"]),
            },
            headers=ann,
        ),
        201,
    )["id"]
    ids["food"] = _ok(
        api.post(
            f"{V1}/foods",
            json={
                "name": "Ann's protein bar",
                "cals_per_100g": 500,
                "protein_per_100g": 20,
                "fat_per_100g": 18,
                "carbs_per_100g": 60,
            },
            headers=ann,
        ),
        201,
    )["id"]
    ids["report"] = _ok(
        api.post(
            f"{V1}/reports",
            json={
                "period_start": (today - timedelta(days=6)).isoformat(),
                "period_end": today.isoformat(),
            },
            headers=ann,
        ),
        201,
    )["id"]
    _ok(
        api.put(
            f"{V1}/reminders",
            json=[{"message_type": "training_reminder", "time_of_day": "07:00", "message": "Go"}],
            headers=ann,
        )
    )
    return ann, ids


def slot_group(exercise_id: int) -> int:
    return _scalar(
        "SELECT muscle_group_id FROM exercise_muscle_group WHERE exercise_id = :e AND is_primary",
        e=exercise_id,
    )


def test_bob_cannot_read_any_of_anns_rows(api, ann_rows):
    ann, ids = ann_rows
    bob = _login(api, "bob@example.com")
    reads = [
        f"/training-plans/{ids['training_plan']}",
        f"/diet-plans/{ids['diet_plan']}",
        f"/exercises/{ids['exercise']}",
        f"/foods/{ids['food']}",
        f"/exercises/{ids['exercise']}/alternatives",
        f"/exercises/{ids['slot_exercise']}/alternatives?session_exercise_id={ids['slot']}",
        f"/reports/{ids['report']}",
        f"/reports/{ids['report']}/export?format=csv",
    ]

    answers = {path: api.get(V1 + path, headers=bob) for path in reads}

    wrong = {k: (r.status_code, r.text[:80]) for k, r in answers.items() if r.status_code != 404}
    assert wrong == {}
    assert {r.json()["code"] for r in answers.values()} == {"not_found"}
    assert _ok(api.get(f"{V1}/exercises/{ids['exercise']}", headers=ann))["name"] == (
        "Ann's towel row"
    )
    assert _ok(api.get(f"{V1}/foods/{ids['food']}", headers=ann))["name"] == "Ann's protein bar"


def test_bobs_lists_never_contain_anns_rows(api, ann_rows):
    _, ids = ann_rows
    bob = _login(api, "bob@example.com")

    def items(path, **params):
        body = _ok(api.get(V1 + path, params=params, headers=bob))
        return body["items"] if isinstance(body, dict) else body

    assert items("/workouts") == []
    assert items("/nutrition-logs") == []
    assert items("/body-metrics") == []
    assert items("/reports") == []
    assert items("/notifications") == []
    assert items("/users/me/injuries") == []
    assert items("/reminders") == []
    assert items("/exercises", custom_only="true") == []
    assert ids["exercise"] not in [e["id"] for e in items("/exercises", q="towel", limit=100)]
    assert items("/foods", custom_only="true") == []
    assert ids["food"] not in [f["id"] for f in items("/foods", q="protein bar", limit=100)]
    assert api.get(f"{V1}/training-plans/active", headers=bob).status_code == 404
    assert api.get(f"{V1}/diet-plans/active", headers=bob).status_code == 404
    assert api.get(f"{V1}/sessions/next", headers=bob).status_code == 404
    summary = _ok(api.get(f"{V1}/analytics/summary", headers=bob))
    assert summary["status"] == "insufficient_data"


# ---------------------------------------------------------------- injection into queries


@pytest.mark.parametrize(
    "q",
    [
        "' OR '1'='1",
        "%",
        "_",
        "'; DROP TABLE exercise; --",
        "\\",
        "squat' UNION SELECT password_hash FROM app_user --",
    ],
)
def test_search_text_is_data_never_sql(api, q):
    """The text matches names literally (no SQL, no LIKE wildcards): the totals equal the
    names that contain it as plain text, and nothing changes."""
    headers = _login(api)
    exercises_before = _scalar("SELECT count(*) FROM exercise")
    literal = "strpos(lower(name), lower(:q)) > 0"
    expected_exercises = _scalar(
        f"SELECT count(*) FROM exercise WHERE user_id IS NULL AND {literal}", q=q
    )
    expected_foods = _scalar(f"SELECT count(*) FROM food_item WHERE is_active AND {literal}", q=q)

    exercises = api.get(f"{V1}/exercises", params={"q": q}, headers=headers)
    foods = api.get(f"{V1}/foods", params={"q": q}, headers=headers)

    assert (exercises.status_code, foods.status_code) == (200, 200)
    assert exercises.json()["total"] == expected_exercises
    assert foods.json()["total"] == expected_foods
    assert _scalar("SELECT count(*) FROM exercise") == exercises_before
