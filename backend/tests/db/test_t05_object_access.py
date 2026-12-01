"""T-05 security review on PostgreSQL: user A against user B, and injection into queries
(api-rules.md "Conventions": 404 for other users' rows, no difference; NFR-SEC, FR-P10).

Ann creates one row of every kind the API stores per user; Bob tries every read, write and
delete on her ids, and tries to reference her rows in his own writes. Every attempt must
answer exactly as for a missing row and change nothing. Recognitions (MongoDB) are covered
in tests/db/test_recognition_api.py and tests/api/test_t05_security.py. Uses the fixtures
of the training plan tests (whole seed, reloaded per test); skipped without PostgreSQL.
"""

from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core.security import create_access_token
from tests.conftest import TEST_JWT_SECRET
from tests.db import test_training_plans as plans
from tests.db.test_training_plans import _generate, _login, _scalar, _sync_engine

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


def _rows_of_user(user_id: int) -> dict[str, int]:
    tables = (
        "injury",
        "training_plan",
        "diet_plan",
        "workout_log",
        "nutrition_log",
        "body_metrics",
        "progress_report",
        "reminder",
    )
    with _sync_engine().connect() as db:
        counts = {
            t: db.execute(
                text(f"SELECT count(*) FROM {t} WHERE user_id = :u"), {"u": user_id}
            ).scalar_one()
            for t in tables
        }
        counts["exercise"] = db.execute(
            text("SELECT count(*) FROM exercise WHERE user_id = :u"), {"u": user_id}
        ).scalar_one()
    return counts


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
    ids |= {"training_plan": plan["id"], "session": session["id"], "slot": slot["id"]}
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


def test_bob_gets_404_for_every_one_of_anns_rows_and_changes_nothing(api, ann_rows):
    ann, ids = ann_rows
    bob = _login(api, "bob@example.com")
    before = _rows_of_user(1)
    attempts = [
        ("PATCH", f"/users/me/injuries/{ids['injury']}", {"severity": "severe"}),
        ("DELETE", f"/users/me/injuries/{ids['injury']}", None),
        ("GET", f"/training-plans/{ids['training_plan']}", None),
        ("POST", f"/training-plans/{ids['training_plan']}/accept", None),
        ("PATCH", f"/training-sessions/{ids['session']}", {"day_of_week": 7}),
        ("PATCH", f"/session-exercises/{ids['slot']}", {"planned_reps": 1}),
        ("PUT", f"/session-exercises/{ids['slot']}/swap", {"exercise_id": ids["exercise"]}),
        ("GET", f"/diet-plans/{ids['diet_plan']}", None),
        ("POST", f"/diet-plans/{ids['diet_plan']}/accept", None),
        ("DELETE", f"/workouts/{ids['workout']}", None),
        ("PATCH", f"/nutrition-logs/{ids['nutrition_log']}", {"hunger_level_before": 1}),
        ("DELETE", f"/nutrition-logs/{ids['nutrition_log']}", None),
        ("DELETE", f"/body-metrics/{ids['body_metrics']}", None),
        ("GET", f"/exercises/{ids['exercise']}", None),
        ("PATCH", f"/exercises/{ids['exercise']}", {"name": "Mine now"}),
        ("DELETE", f"/exercises/{ids['exercise']}", None),
        ("GET", f"/exercises/{ids['exercise']}/alternatives", None),
        ("GET", f"/reports/{ids['report']}", None),
        ("GET", f"/reports/{ids['report']}/export?format=csv", None),
    ]

    answers = {
        (method, path): api.request(method, V1 + path, json=body, headers=bob)
        for method, path, body in attempts
    }

    wrong = {k: (r.status_code, r.text[:80]) for k, r in answers.items() if r.status_code != 404}
    assert wrong == {}
    assert {r.json()["code"] for r in answers.values()} == {"not_found"}
    assert _rows_of_user(1) == before
    assert _ok(api.get(f"{V1}/exercises/{ids['exercise']}", headers=ann))["name"] == (
        "Ann's towel row"
    )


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
    assert api.get(f"{V1}/training-plans/active", headers=bob).status_code == 404
    assert api.get(f"{V1}/diet-plans/active", headers=bob).status_code == 404
    assert api.get(f"{V1}/sessions/next", headers=bob).status_code == 404
    summary = _ok(api.get(f"{V1}/analytics/summary", headers=bob))
    assert summary["status"] == "insufficient_data"


def test_bob_cannot_reference_anns_rows_in_his_own_writes(api, ann_rows):
    _, ids = ann_rows
    bob = _login(api, "bob@example.com")
    today = _today().isoformat()
    exercise = _scalar("SELECT id FROM exercise WHERE user_id IS NULL ORDER BY id LIMIT 1")
    food = _scalar("SELECT id FROM food_item WHERE is_active ORDER BY id LIMIT 1")

    in_anns_session = api.post(
        f"{V1}/workouts",
        json={
            "training_session_id": ids["session"],
            "log_date": today,
            "rpe_rating": 7,
            "exercises": [
                {
                    "exercise_id": exercise,
                    "sort_order": 1,
                    "sets": [{"set_number": 1, "reps": 5, "weight": 10, "completed": True}],
                }
            ],
        },
        headers=bob,
    )
    with_anns_exercise = api.post(
        f"{V1}/workouts",
        json={
            "log_date": today,
            "rpe_rating": 7,
            "exercises": [
                {
                    "exercise_id": ids["exercise"],
                    "sort_order": 1,
                    "sets": [{"set_number": 1, "reps": 5, "weight": 10, "completed": True}],
                }
            ],
        },
        headers=bob,
    )
    with_anns_meal = api.post(
        f"{V1}/nutrition-logs",
        json={
            "log_date": today,
            "meal_type": "lunch",
            "planned_meal_id": ids["meal"],
            "items": [{"food_item_id": food, "grams": 50}],
        },
        headers=bob,
    )

    for response in (in_anns_session, with_anns_exercise, with_anns_meal):
        assert response.status_code == 422, response.text
        assert {d["code"] for d in response.json()["details"]} == {"not_found"}
    assert _rows_of_user(2)["workout_log"] == _rows_of_user(2)["nutrition_log"] == 0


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


def test_ids_out_of_range_are_422_never_500(api):
    headers = _login(api)

    answers = [
        api.get(f"{V1}/exercises/99999999999", headers=headers),
        api.get(f"{V1}/reports/-1", headers=headers),
        api.get(f"{V1}/foods", params={"limit": 10_000}, headers=headers),
    ]

    assert [r.status_code for r in answers] == [422, 422, 422], [r.text for r in answers]


@pytest.mark.xfail(
    strict=True,
    reason=(
        "T-05 finding (API): a NUL character in a custom exercise name answers 500, while"
        " api-rules.md Conventions require 422 for NUL in text"
    ),
)
def test_a_nul_character_in_text_is_422(api):
    headers = _login(api)

    response = api.post(
        f"{V1}/exercises",
        json={
            "name": "bad\u0000name",
            "difficulty_level": "beginner",
            "equipment": "none",
            "primary_muscle_group_id": 1,
        },
        headers=headers,
    )

    assert response.status_code == 422, response.text


# ---------------------------------------------------------------- passwords at rest


def test_passwords_are_stored_as_bcrypt_hashes_only(api):
    _login(api)

    stored = _scalar("SELECT password_hash FROM app_user WHERE id = 1")

    assert stored.startswith("$2b$") and "secret123" not in stored


# ---------------------------------------------------------------- recorded findings


@pytest.mark.xfail(
    strict=True,
    reason=(
        "gdpr_deletion_audit.md F5, questions.md [B-05] deleted-user-token (API): an access"
        " token stays valid up to 15 min after the account is deleted"
    ),
)
def test_a_deleted_users_access_token_is_refused(api):
    headers = _login(api)
    deleted = api.post(f"{V1}/users/me/delete", json={"password": "secret123"}, headers=headers)
    assert deleted.status_code == 204, deleted.text

    assert api.get(f"{V1}/workouts", headers=headers).status_code == 401


def test_a_token_for_a_user_that_never_existed_reads_nothing(api):
    from datetime import UTC, datetime

    _login(api)
    ghost = create_access_token(999, TEST_JWT_SECRET, timedelta(minutes=15), datetime.now(UTC))
    headers = {"Authorization": f"Bearer {ghost}"}

    listed = api.get(f"{V1}/workouts", headers=headers)

    assert listed.status_code in (200, 401)
    if listed.status_code == 200:
        assert listed.json()["items"] == []
