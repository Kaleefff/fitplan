"""T-02: scenarios S1-S3 of the thesis (chapter 6.1, tables 6.1-6.3) end to end through the
API on PostgreSQL with the whole seed (requirements.md, tasks.md T-02).

S1 registration and the biometric profile (FR-U1, U2, U5-U7), S2 a personalised training
plan and diet (FR-P1-P7, P9), S3 progress analysis and the report (FR-R1-R5). Each
scenario follows its main flow, then its alternative flow and its exceptional situation.
The client-side parts (no internet, 300 ms reactions, screen sizes) belong to APP (T-06,
T-07). Uses the fixtures of the training plan tests; skipped without PostgreSQL.
"""

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text

from tests.db import test_training_plans as plans
from tests.db.test_training_plans import _scalar, _sync_engine

api = plans.api
sessions = plans.sessions
migrated_db = plans.migrated_db
_close_sync_engine = plans._close_sync_engine

V1 = "/api/v1"
PASSWORD = "secret123"
PROFILE = {
    "age": 28,
    "sex": "male",
    "current_weight": 82,
    "height": 181,
    "activity_level_pal": 1.55,
    "goal": "weight_loss",
    "experience_level": "beginner",
    "equipment": "gym",
    "target_value": 76,
}


def _today():
    return datetime.now(ZoneInfo("Europe/Warsaw")).date()  # the default app_user.timezone


def _ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def _register(api, email="s1@example.com") -> dict[str, str]:
    pair = _ok(
        api.post(
            f"{V1}/auth/register",
            json={"email": email, "password": PASSWORD, "name": "Jan", "surname": "Kowalski"},
        ),
        201,
    )
    return {"Authorization": f"Bearer {pair['access_token']}"}


def _with_profile(api, email="user@example.com", **changes) -> dict[str, str]:
    headers = _register(api, email)
    _ok(api.put(f"{V1}/users/me/profile", json=PROFILE | changes, headers=headers))
    return headers


# ---------------------------------------------------------------- S1 (table 6.1)


def test_s1_registration_then_the_biometric_profile_and_injuries(api):
    # S1.5 steps 1-3: register; the account exists and the password is hashed with bcrypt
    headers = _register(api)
    assert _scalar("SELECT password_hash FROM app_user WHERE id = 1").startswith("$2b$")
    login = api.post(f"{V1}/auth/login", json={"email": "s1@example.com", "password": PASSWORD})
    assert login.status_code == 200
    # step 4: no profile yet, so the app shows the biometric form
    assert api.get(f"{V1}/users/me/profile", headers=headers).status_code == 404

    # steps 5-7: age, sex, weight, height, activity, injuries; ranges validated, then saved
    profile = _ok(api.put(f"{V1}/users/me/profile", json=PROFILE, headers=headers))
    injury_type = _ok(api.get(f"{V1}/injury-types", headers=headers))[0]["id"]
    knee = _scalar("SELECT id FROM muscle_group WHERE group_name = 'quadriceps'")
    injury = _ok(
        api.post(
            f"{V1}/users/me/injuries",
            json={
                "injury_type_id": injury_type,
                "affected_muscle_group_id": knee,
                "severity": "mild",
                "start_date": _today().isoformat(),
            },
            headers=headers,
        ),
        201,
    )

    assert profile["current_weight"] == 82 and profile["tdee"] > 0
    assert _ok(api.get(f"{V1}/users/me/profile", headers=headers)) == profile
    assert [i["id"] for i in _ok(api.get(f"{V1}/users/me/injuries", headers=headers))] == [
        injury["id"]
    ]


def test_s1_a1_invalid_registration_or_biometric_data_is_rejected_on_the_field(api):
    weak = api.post(
        f"{V1}/auth/register",
        json={"email": "s1@example.com", "password": "short", "name": "J", "surname": "K"},
    )
    no_email = api.post(
        f"{V1}/auth/register",
        json={"email": "not-an-email", "password": PASSWORD, "name": "J", "surname": "K"},
    )
    assert (weak.status_code, no_email.status_code) == (422, 422)

    headers = _register(api)
    for field, value in (
        ("current_weight", 29),  # S1.5 step 6: weight 30-300 kg
        ("current_weight", 301),
        ("age", 15),
        ("height", 119),
        ("activity_level_pal", 0.9),
    ):
        response = api.put(f"{V1}/users/me/profile", json=PROFILE | {field: value}, headers=headers)
        assert response.status_code == 422, (field, value, response.text)
        assert f"body.{field}" in [d["field"] for d in response.json()["details"]]
    assert api.get(f"{V1}/users/me/profile", headers=headers).status_code == 404  # nothing saved


def test_s1_gdpr_the_account_can_be_deleted_with_its_data(api):
    headers = _with_profile(api, "s1@example.com")

    deleted = api.post(f"{V1}/users/me/delete", json={"password": PASSWORD}, headers=headers)

    assert deleted.status_code == 204, deleted.text
    with _sync_engine().connect() as db:
        assert db.execute(text("SELECT count(*) FROM app_user")).scalar_one() == 0
        assert db.execute(text("SELECT count(*) FROM user_profile")).scalar_one() == 0
    login = api.post(f"{V1}/auth/login", json={"email": "s1@example.com", "password": PASSWORD})
    assert login.status_code == 401


# ---------------------------------------------------------------- S2 (table 6.2)


def test_s2_training_plan_and_diet_from_the_profile(api):
    headers = _with_profile(api)
    # S2.5 steps 3-4: profile and TDEE
    targets = _ok(api.get(f"{V1}/nutrition/targets", headers=headers))
    assert targets["tdee"] > targets["target_kcal"] > 0  # weight loss: a deficit

    # step 5: the training plan, in at most 3 s (S2.8)
    started = time.perf_counter()
    plan = _ok(
        api.post(
            f"{V1}/training-plans/generate",
            json={
                "goal": "weight_loss",
                "num_training_days": 3,
                "experience_level": "beginner",
                "equipment": "gym",
            },
            headers=headers,
        ),
        201,
    )
    assert time.perf_counter() - started <= 3
    assert len(plan["sessions"]) == 3
    assert all(e["planned_sets"] >= 2 for s in plan["sessions"] for e in s["exercises"])

    # step 6: the diet with the same targets, in at most 3 s
    started = time.perf_counter()
    diet = _ok(
        api.post(f"{V1}/diet-plans/generate", json={"meals_per_day": 4}, headers=headers), 201
    )
    assert time.perf_counter() - started <= 3
    assert diet["daily_cal_goal"] == targets["target_kcal"]
    assert {m["day_index"] for m in diet["meals"]} == set(range(1, 8))

    # steps 7-8: the user accepts both; reminders are saved from the plan's weekdays
    _ok(api.post(f"{V1}/training-plans/{plan['id']}/accept", headers=headers))
    _ok(api.post(f"{V1}/diet-plans/{diet['id']}/accept", headers=headers))
    reminders = [
        {
            "message_type": "training_reminder",
            "day_of_week": s["day_of_week"],
            "time_of_day": "07:30",
            "message": s["session_name"],
        }
        for s in plan["sessions"]
    ]
    saved = _ok(api.put(f"{V1}/reminders", json=reminders, headers=headers))
    assert len(saved) == 3
    assert _ok(api.get(f"{V1}/training-plans/active", headers=headers))["id"] == plan["id"]
    assert _ok(api.get(f"{V1}/diet-plans/active", headers=headers))["id"] == diet["id"]
    assert _ok(api.get(f"{V1}/sessions/next", headers=headers))["training_plan_id"] == plan["id"]


def test_s2_a1_a_rejected_plan_is_generated_again_with_changed_preferences(api):
    headers = _with_profile(api)
    first = _ok(
        api.post(
            f"{V1}/training-plans/generate",
            json={
                "goal": "weight_loss",
                "num_training_days": 3,
                "experience_level": "beginner",
                "equipment": "gym",
            },
            headers=headers,
        ),
        201,
    )

    again = _ok(
        api.post(
            f"{V1}/training-plans/generate",
            json={
                "goal": "strength",
                "num_training_days": 4,
                "experience_level": "beginner",
                "equipment": "home",
            },
            headers=headers,
        ),
        201,
    )

    assert again["id"] != first["id"] and again["status"] == "draft"
    assert (again["goal"], len(again["sessions"]), again["equipment"]) == ("strength", 4, "home")
    # the new draft replaces the old one (algorithms.md 4.8)
    assert api.get(f"{V1}/training-plans/{first['id']}", headers=headers).status_code == 404


def test_s2_w1_not_enough_exercises_suggests_another_equipment_or_goal(api):
    headers = _with_profile(api)
    with _sync_engine().begin() as db:  # calves left only in the gym
        db.execute(
            text(
                "DELETE FROM exercise WHERE user_id IS NULL AND equipment <> 'gym' AND id IN"
                " (SELECT g.exercise_id FROM exercise_muscle_group g JOIN muscle_group m"
                " ON m.id = g.muscle_group_id WHERE g.is_primary AND m.group_name = 'calves')"
            )
        )

    response = api.post(
        f"{V1}/training-plans/generate",
        json={
            "goal": "muscle_gain",
            "num_training_days": 3,
            "experience_level": "beginner",
            "equipment": "home",
        },
        headers=headers,
    )

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "insufficient_exercises"
    codes = [d["code"] for d in body["details"]]
    assert "no_eligible_exercise" in codes
    assert {"change_equipment", "change_goal"} & set(codes)
    assert api.get(f"{V1}/training-plans/active", headers=headers).status_code == 404


# ---------------------------------------------------------------- S3 (table 6.3)


def _log_days(api, headers, plan, days, weights):
    """A weigh-in, a workout and a meal on each day (days ago)."""
    session = plan["sessions"][0]
    food = _scalar("SELECT id FROM food_item WHERE is_active ORDER BY id LIMIT 1")
    today = _today()
    for days_ago, weight in zip(days, weights, strict=True):
        day = (today - timedelta(days=days_ago)).isoformat()
        _ok(
            api.post(
                f"{V1}/body-metrics", json={"measured_on": day, "weight": weight}, headers=headers
            ),
            201,
        )
        _ok(
            api.post(
                f"{V1}/workouts",
                json={
                    "training_session_id": session["id"],
                    "log_date": day,
                    "rpe_rating": 8,
                    "exercises": [
                        {
                            "exercise_id": e["exercise_id"],
                            "session_exercise_id": e["id"],
                            "sort_order": n,
                            "sets": [
                                {"set_number": 1, "reps": 10, "weight": 40, "completed": True}
                            ],
                        }
                        for n, e in enumerate(session["exercises"], start=1)
                    ],
                },
                headers=headers,
            ),
            201,
        )
        _ok(
            api.post(
                f"{V1}/nutrition-logs",
                json={
                    "log_date": day,
                    "meal_type": "lunch",
                    "items": [{"food_item_id": food, "grams": 300}],
                },
                headers=headers,
            ),
            201,
        )


def _active_plan(api, headers) -> dict:
    plan = _ok(
        api.post(
            f"{V1}/training-plans/generate",
            json={
                "goal": "weight_loss",
                "num_training_days": 3,
                "experience_level": "beginner",
                "equipment": "gym",
            },
            headers=headers,
        ),
        201,
    )
    start = (_today() - timedelta(days=30)).isoformat()
    _ok(
        api.post(
            f"{V1}/training-plans/{plan['id']}/accept",
            json={"start_date": start},
            headers=headers,
        )
    )
    return plan


def test_s3_a1_fewer_than_7_days_of_data_is_not_enough_for_analysis(api):
    headers = _with_profile(api)
    plan = _active_plan(api, headers)
    _log_days(api, headers, plan, days=range(6), weights=[82, 81.9, 81.8, 81.7, 81.6, 81.5])

    summary = _ok(api.get(f"{V1}/analytics/summary", headers=headers))
    chart = _ok(api.get(f"{V1}/analytics/charts/weight", headers=headers))
    report = api.post(
        f"{V1}/reports",
        json={
            "period_start": (_today() - timedelta(days=6)).isoformat(),
            "period_end": _today().isoformat(),
        },
        headers=headers,
    )

    assert summary["status"] == chart["status"] == "insufficient_data"
    assert chart["points"] == []
    assert report.status_code == 422 and report.json()["code"] == "insufficient_data"


def test_s3_progress_compliance_weight_tonnage_charts_prediction_and_report(api):
    headers = _with_profile(api)
    plan = _active_plan(api, headers)
    # 8 days, steadily towards 76 kg: the prediction needs weigh-ins spanning 7 days
    weights = [82.0, 81.8, 81.6, 81.4, 81.2, 81.0, 80.8, 80.6]
    _log_days(api, headers, plan, days=range(7, -1, -1), weights=weights)

    # S3.5 steps 2-3: compliance %, weight change and tonnage
    summary = _ok(api.get(f"{V1}/analytics/summary", params={"period": "week"}, headers=headers))
    assert summary["status"] == "ok"
    assert summary["weight_change"] == -1.2
    assert summary["total_workouts"] == 7
    assert summary["tonnage"] == 7 * len(plan["sessions"][0]["exercises"]) * 400
    assert summary["workout_compliance_pct"] is not None
    # step 4: charts and the goal prediction
    chart = _ok(
        api.get(f"{V1}/analytics/charts/weight", params={"period": "week"}, headers=headers)
    )
    assert [p["value"] for p in chart["points"]] == weights[1:]  # the week: 6 days ago on
    prediction = _ok(api.get(f"{V1}/analytics/goal-prediction", headers=headers))
    assert prediction["status"] == "ok" and prediction["estimated_date"] > _today().isoformat()
    # step 5: the stored report holds the same figures
    report = _ok(
        api.post(
            f"{V1}/reports",
            json={
                "period_start": summary["period_start"],
                "period_end": summary["period_end"],
            },
            headers=headers,
        ),
        201,
    )
    assert (report["weight_difference"], report["training_sessions_completed"]) == (-1.2, 7)
    assert report["estimated_goal_completion_date"] == prediction["estimated_date"]


def test_s3_w1_irregular_data_gives_a_prediction_warning(api):
    headers = _with_profile(api)
    plan = _active_plan(api, headers)
    # weigh-ins 27-21 days ago, then a gap of over 10 days, then today
    _log_days(
        api,
        headers,
        plan,
        days=[27, 26, 25, 24, 23, 22, 21, 0],
        weights=[82.0, 81.9, 81.8, 81.7, 81.6, 81.5, 81.4, 80.0],
    )

    prediction = _ok(api.get(f"{V1}/analytics/goal-prediction", headers=headers))

    assert "gaps" in prediction["warnings"]
    assert prediction["irregular_data"] is True
