"""T-02: the FR-P2 property test and the FR-A4 negative test on the seeded catalogue
(tasks.md T-02; algorithms.md 4.2-4.6 and 6).

The domain tests already check these rules on a synthetic catalogue (test_training.py,
test_adaptation.py); here the real seed goes through the API: every plan the generator
gives covers each required muscle group and holds no exercise above the level or equipment
or excluded by an injury, and a workout without a signal leaves the plan unchanged.
Uses the fixtures of the training plan tests; skipped without PostgreSQL.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from app.domain.constants import EQUIPMENT_ORDER, LEVEL_ORDER, MAIN_GROUPS, Goal
from tests.db import test_training_plans as plans
from tests.db.test_training_plans import _login, _scalar, _sync_engine

api = plans.api
sessions = plans.sessions
migrated_db = plans.migrated_db
_close_sync_engine = plans._close_sync_engine

V1 = "/api/v1"


def _catalogue() -> dict[int, dict]:
    """Per exercise: level, equipment, primary group, secondary groups, their regions."""
    with _sync_engine().connect() as db:
        rows = db.execute(
            text(
                "SELECT e.id, e.difficulty_level::text, e.equipment::text, m.group_name,"
                " m.region::text, g.is_primary FROM exercise e"
                " JOIN exercise_muscle_group g ON g.exercise_id = e.id"
                " JOIN muscle_group m ON m.id = g.muscle_group_id"
            )
        ).all()
    catalogue: dict[int, dict] = {}
    for exercise_id, level, equipment, group, region, primary in rows:
        info = catalogue.setdefault(
            exercise_id, {"level": level, "equipment": equipment, "secondary": set()}
        )
        if primary:
            info |= {"primary": group, "region": region}
        else:
            info["secondary"].add(group)
    return catalogue


def _generate(api, headers, goal, days, level, equipment) -> dict:
    response = api.post(
        f"{V1}/training-plans/generate",
        json={
            "goal": goal,
            "num_training_days": days,
            "experience_level": level,
            "equipment": equipment,
        },
        headers=headers,
    )
    assert response.status_code == 201, (goal, level, equipment, response.text)
    return response.json()


def _planned_ids(plan: dict) -> list[int]:
    return [e["exercise_id"] for s in plan["sessions"] for e in s["exercises"]]


# ---------------------------------------------------------------- FR-P2 property


def test_fr_p2_every_goal_level_and_equipment_covers_the_required_groups(api):
    headers = _login(api)
    catalogue = _catalogue()
    failures = []

    for n, goal in enumerate(Goal):
        for level in LEVEL_ORDER:
            for equipment in EQUIPMENT_ORDER:
                days = 1 + (n + LEVEL_ORDER.index(level) + EQUIPMENT_ORDER.index(equipment)) % 7
                plan = _generate(api, headers, goal.value, days, level.value, equipment.value)
                ids = _planned_ids(plan)
                trained = {catalogue[i]["primary"] for i in ids}
                if plan["skipped_muscle_groups"] or trained != set(MAIN_GROUPS[goal]):
                    failures.append((goal, level, equipment, "groups", trained))
                for i in ids:
                    info = catalogue[i]
                    if LEVEL_ORDER.index(level) < [lv.value for lv in LEVEL_ORDER].index(
                        info["level"]
                    ) or EQUIPMENT_ORDER.index(equipment) < [
                        eq.value for eq in EQUIPMENT_ORDER
                    ].index(info["equipment"]):
                        failures.append((goal, level, equipment, "ineligible", i))
                if len(plan["sessions"]) != days:
                    failures.append((goal, level, equipment, "sessions", len(plan["sessions"])))
                for session in plan["sessions"]:
                    in_session = [e["exercise_id"] for e in session["exercises"]]
                    if len(in_session) != len(set(in_session)):
                        failures.append((goal, level, equipment, "repeated", session["id"]))

    assert failures == []


INJURY_CASES = [
    ("chest", "mild"),  # rule 2: no exercise with chest as its primary group
    ("shoulders", "moderate"),  # rule 3: shoulders not even as a secondary group
    ("calves", "severe"),  # region rule: the whole lower region is skipped
    ("back", "severe"),  # region rule: the whole upper region is skipped
]


@pytest.mark.parametrize(("affected", "severity"), INJURY_CASES)
def test_fr_p2_an_injury_never_lets_an_excluded_exercise_into_the_plan(api, affected, severity):
    headers = _login(api)
    # the injury type with the most listed exercises, so rule 1 is exercised too
    injury_type = _scalar(
        "SELECT injury_type_id FROM injury_type_excluded_exercise"
        " GROUP BY injury_type_id ORDER BY count(*) DESC, injury_type_id LIMIT 1"
    )
    group = _scalar("SELECT id FROM muscle_group WHERE group_name = :g", g=affected)
    with _sync_engine().begin() as db:
        db.execute(
            text(
                "INSERT INTO injury (user_id, injury_type_id, affected_muscle_group_id, severity,"
                " start_date) VALUES (1, :t, :g, :s, current_date)"
            ),
            {"t": injury_type, "g": group, "s": severity},
        )
        listed = set(
            db.execute(
                text(
                    "SELECT exercise_id FROM injury_type_excluded_exercise"
                    " WHERE injury_type_id = :t"
                ),
                {"t": injury_type},
            ).scalars()
        )
        region = db.execute(
            text("SELECT region::text FROM muscle_group WHERE id = :g"), {"g": group}
        ).scalar_one()
    catalogue = _catalogue()

    plan = _generate(api, headers, "muscle_gain", 4, "advanced", "gym")

    ids = _planned_ids(plan)
    assert ids
    assert not set(ids) & listed  # rule 1
    assert all(catalogue[i]["primary"] != affected for i in ids)  # rule 2
    if severity != "mild":  # rule 3
        assert all(affected not in catalogue[i]["secondary"] for i in ids)
    if severity == "severe":  # region rule
        assert all(catalogue[i]["region"] != region for i in ids)
    trained = {catalogue[i]["primary"] for i in ids}
    required = set(MAIN_GROUPS[Goal.MUSCLE_GAIN]) - set(plan["skipped_muscle_groups"])
    assert trained == required
    assert (
        affected in plan["skipped_muscle_groups"] or affected not in MAIN_GROUPS[Goal.MUSCLE_GAIN]
    )


# ---------------------------------------------------------------- FR-A4 negative


def _today() -> str:
    return datetime.now(ZoneInfo("Europe/Warsaw")).date().isoformat()


def _workout(session: dict, rpe: int, weights: dict[int, float] | None = None) -> dict:
    """Every planned set done at the planned reps and weight (or the given weights)."""
    exercises = []
    for n, e in enumerate(session["exercises"], start=1):
        weight = (weights or {}).get(e["id"], e["planned_weight"] or 0)
        exercises.append(
            {
                "exercise_id": e["exercise_id"],
                "session_exercise_id": e["id"],
                "sort_order": n,
                "sets": [
                    {
                        "set_number": k,
                        "reps": e["planned_reps"],
                        "weight": weight,
                        "completed": True,
                    }
                    for k in range(1, e["planned_sets"] + 1)
                ],
            }
        )
    return {
        "training_session_id": session["id"],
        "log_date": _today(),
        "rpe_rating": rpe,
        "exercises": exercises,
    }


def _session(api, headers) -> dict:
    plan = api.get(f"{V1}/training-plans/active", headers=headers).json()
    return plan["sessions"][0]


def test_fr_a4_a_workout_without_a_signal_changes_nothing_in_the_plan(api):
    headers = _login(api)
    plan = _generate(api, headers, "strength", 3, "intermediate", "gym")
    assert api.post(f"{V1}/training-plans/{plan['id']}/accept", headers=headers).status_code == 200
    # the first workout sets the baseline weights (algorithms.md 6.4), not a FR-A4 change
    baseline = _session(api, headers)
    first = api.post(
        f"{V1}/workouts",
        json=_workout(baseline, 8, {e["id"]: 40 for e in baseline["exercises"]}),
        headers=headers,
    )
    assert first.status_code == 201, first.text
    before = _session(api, headers)

    # RPE 8 and every planned set completed: neither signal of FR-A4
    quiet = api.post(f"{V1}/workouts", json=_workout(before, 8), headers=headers)

    assert quiet.status_code == 201, quiet.text
    assert quiet.json()["adjustments"] == []
    assert _session(api, headers) == before
    adjustments = _scalar("SELECT count(*) FROM plan_adjustment")

    # control: RPE 9 is a signal, so the same workout does change the plan
    loud = api.post(f"{V1}/workouts", json=_workout(before, 9), headers=headers)
    assert loud.status_code == 201, loud.text
    assert loud.json()["adjustments"]
    assert {a["reason"] for a in loud.json()["adjustments"]} == {"reduce_high_rpe"}
    assert _scalar("SELECT count(*) FROM plan_adjustment") > adjustments
