"""Own training plans and structural edits over HTTP on PostgreSQL (B-30; FR-P11, FR-P16,
algorithms.md 13.1 and 13.3, D28).

The store rules are DB-17's (test_own_plans.py); these tests check the routes: status
codes, error codes and fields, the 13.1 defaults, the merge-weight rule of api-rules.md
"Own plans", and the loop own plan -> accept -> next session -> adaptation. Uses the
fixtures of the diet plan tests (the whole seed); skipped without PostgreSQL.
"""

from datetime import timedelta

from sqlalchemy import text

from tests.db import test_diet_plans as diet
from tests.db.test_diet_plans import TODAY, _login, _rows, _sync_engine

api = diet.api
seeded = diet.seeded
migrated_db = diet.migrated_db
_close_sync_engine = diet._close_sync_engine

PLANS = "/api/v1/training-plans"
SESSIONS = "/api/v1/training-sessions/{}"
EXERCISES = "/api/v1/training-sessions/{}/exercises"


def _exercise(name: str) -> int:
    return _rows("SELECT id FROM exercise WHERE name = :n AND user_id IS NULL", n=name)[0][0]


def _entry(name: str, sets=3, reps=10, rest=90, **extra) -> dict:
    return {
        "exercise_id": _exercise(name),
        "planned_sets": sets,
        "planned_reps": reps,
        "rest_seconds": rest,
    } | extra


def _session(day: int, *names: str, **extra) -> dict:
    return {"day_of_week": day, "exercises": [_entry(n) for n in names or ("Push-up",)]} | extra


def _create(api, headers, *sessions: dict, **fields):
    body = {"sessions": list(sessions) or [_session(1)]} | fields
    return api.post(PLANS, json=body, headers=headers)


def _created(api, headers, *sessions: dict, **fields) -> dict:
    response = _create(api, headers, *sessions, **fields)
    assert response.status_code == 201, response.text
    return response.json()


def _details(response, status: int) -> list[tuple[str | None, str]]:
    assert response.status_code == status, response.text
    return [(d.get("field"), d["code"]) for d in response.json()["details"]]


def _accept(api, headers, plan_id: int) -> dict:
    response = api.post(f"{PLANS}/{plan_id}/accept", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _archived(api, headers) -> dict:
    """A plan that is archived: accepted, then replaced by another accepted plan."""
    first = _created(api, headers)
    _accept(api, headers, first["id"])
    _accept(api, headers, _created(api, headers)["id"])
    return first


def _by_day(plan: dict) -> dict[int, dict]:
    return {s["day_of_week"]: s for s in plan["sessions"]}


# ---------------------------------------------------------------- POST /training-plans


def test_create_stores_a_custom_draft_with_the_13_1_defaults(api):
    headers = _login(api, goal="strength")  # beginner, gym
    bench = _entry("Barbell bench press", 4, 8, 120, planned_weight=60)
    raise_ = _entry("Lateral raise", 3, 12, 75)

    plan = _created(
        api,
        headers,
        {"day_of_week": 5, "exercises": [bench, raise_]},
        _session(2, "Push-up"),
    )

    assert (plan["source"], plan["status"], plan["plan_name"]) == (
        "custom",
        "draft",
        "Custom, 2 days per week",
    )
    assert (plan["goal"], plan["experience_level"], plan["equipment"]) == (
        "strength",
        "beginner",
        "gym",
    )
    assert (plan["num_training_days"], plan["skipped_muscle_groups"]) == (2, [])
    # session_order follows the weekday; "Day <k>" is that order
    assert [
        (s["day_of_week"], s["session_order"], s["session_name"]) for s in plan["sessions"]
    ] == [
        (2, 1, "Day 1"),
        (5, 2, "Day 2"),
    ]
    friday = _by_day(plan)[5]
    assert friday["estimated_duration"] == 30  # the 13.1 vector: 1620 s -> 30 min
    assert [(e["sort_order"], e["planned_weight"]) for e in friday["exercises"]] == [
        (1, 60.0),
        (2, None),  # left out: NULL until the baseline workout
    ]
    assert not any(e["injury_warning"] for e in friday["exercises"])


def test_create_takes_the_sent_name_goal_level_and_equipment(api):
    headers = _login(api)
    plan = _created(
        api,
        headers,
        _session(3, session_name="  Push day  "),
        plan_name="  My plan ",
        goal="endurance",
        experience_level="advanced",
        equipment="none",
    )
    assert (plan["plan_name"], plan["goal"], plan["experience_level"], plan["equipment"]) == (
        "My plan",
        "endurance",
        "advanced",
        "none",
    )
    assert plan["sessions"][0]["session_name"] == "Push day"
    assert _created(api, headers)["plan_name"] == "Custom, 1 day per week"


def test_without_a_profile_goal_level_and_equipment_are_required(api):
    headers = _login(api, profile=None)

    assert _details(_create(api, headers, goal="strength"), 422) == [
        ("body.experience_level", "missing"),
        ("body.equipment", "missing"),
    ]
    full = {"goal": "strength", "experience_level": "beginner", "equipment": "home"}
    assert _create(api, headers, **full).status_code == 201


def test_create_rejects_unknown_and_duplicate_entries_with_the_body_path(api):
    headers = _login(api)
    bob = _login(api, email="bob@example.com")
    bobs = api.post(
        "/api/v1/exercises",
        json={
            "name": "Bob's row",
            "difficulty_level": "beginner",
            "equipment": "none",
            "primary_muscle_group_id": _rows(
                "SELECT id FROM muscle_group WHERE group_name = 'back'"
            )[0][0],
        },
        headers=bob,
    ).json()
    unknown = {"exercise_id": 999_999, "planned_sets": 3, "planned_reps": 10, "rest_seconds": 60}
    others = unknown | {"exercise_id": bobs["id"]}

    cases = [
        ([_session(1), {"day_of_week": 2, "exercises": [unknown]}], ("sessions", 1, 0)),
        ([{"day_of_week": 2, "exercises": [others]}], ("sessions", 0, 0)),
    ]
    for sessions, (_, i, j) in cases:
        assert _details(_create(api, headers, *sessions), 422) == [
            (f"body.sessions.{i}.exercises.{j}.exercise_id", "unknown_exercise")
        ]
    assert _details(_create(api, headers, _session(1), _session(1)), 422) == [
        ("body.sessions.1.day_of_week", "duplicate")
    ]
    assert _details(_create(api, headers, _session(1, "Push-up", "Push-up")), 422) == [
        ("body.sessions.0.exercises.1.exercise_id", "duplicate")
    ]
    assert api.get(f"{PLANS}/active", headers=headers).status_code == 404
    assert _rows("SELECT count(*) FROM training_plan")[0][0] == 0  # nothing stored


def test_create_checks_the_own_plan_ranges(api):
    headers = _login(api)
    push_up = _entry("Push-up")
    bad_entries = [
        push_up | {"planned_sets": 0},
        push_up | {"planned_sets": 11},
        push_up | {"planned_reps": 101},
        push_up | {"rest_seconds": 601},
        push_up | {"planned_weight": 1000},
        push_up | {"planned_weight": None},
    ]
    for entry in bad_entries:
        response = _create(api, headers, {"day_of_week": 1, "exercises": [entry]})
        assert response.status_code == 422, entry
    too_many = [_entry(row.name) for row in _rows("SELECT name FROM exercise ORDER BY id LIMIT 16")]
    for body in (
        {"sessions": []},
        {"sessions": [_session(d) for d in range(1, 8)] + [_session(1)]},
        {"sessions": [{"day_of_week": 1, "exercises": []}]},
        {"sessions": [{"day_of_week": 1, "exercises": too_many}]},
        {"sessions": [_session(8)]},
        {"sessions": [_session(1)], "plan_name": "   "},
        {"sessions": [_session(1)], "plan_name": "x" * 46},
        {"sessions": [_session(1, session_name="x" * 31)]},
        {"sessions": [_session(1)], "goal": None},
    ):
        assert api.post(PLANS, json=body, headers=headers).status_code == 422, body


def test_an_own_draft_replaces_a_generated_one_and_generating_replaces_an_own_draft(api):
    headers = _login(api)
    generated = api.post(
        f"{PLANS}/generate",
        json={
            "goal": "strength",
            "num_training_days": 3,
            "experience_level": "beginner",
            "equipment": "gym",
        },
        headers=headers,
    ).json()
    assert generated["source"] == "generated"

    own = _created(api, headers)
    assert api.get(f"{PLANS}/{generated['id']}", headers=headers).status_code == 404

    again = api.post(
        f"{PLANS}/generate",
        json={
            "goal": "strength",
            "num_training_days": 3,
            "experience_level": "beginner",
            "equipment": "gym",
        },
        headers=headers,
    )
    assert again.status_code == 201 and again.json()["source"] == "generated"
    assert api.get(f"{PLANS}/{own['id']}", headers=headers).status_code == 404


def test_injury_warning_is_set_at_read_time_and_never_blocks(api):
    headers = _login(api)
    plan = _created(api, headers, _session(1, "Barbell bench press", "Lateral raise"))
    chest, injury_type = _rows(
        "SELECT (SELECT id FROM muscle_group WHERE group_name = 'chest'),"
        " (SELECT min(id) FROM injury_type)"
    )[0]
    injury = api.post(
        "/api/v1/users/me/injuries",
        json={
            "injury_type_id": injury_type,
            "affected_muscle_group_id": chest,
            "severity": "moderate",
            "start_date": TODAY.isoformat(),
        },
        headers=headers,
    )
    assert injury.status_code == 201, injury.text

    read = api.get(f"{PLANS}/{plan['id']}", headers=headers).json()
    assert [e["injury_warning"] for e in read["sessions"][0]["exercises"]] == [True, False]
    assert _accept(api, headers, plan["id"])["status"] == "active"


# ---------------------------------------------------------------- PATCH /training-plans/{id}


def test_patch_plan_changes_name_and_goal(api):
    headers = _login(api)
    plan = _created(api, headers)

    renamed = api.patch(f"{PLANS}/{plan['id']}", json={"plan_name": " Mine "}, headers=headers)
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["plan_name"], renamed.json()["goal"]) == ("Mine", plan["goal"])

    regoaled = api.patch(f"{PLANS}/{plan['id']}", json={"goal": "endurance"}, headers=headers)
    assert (regoaled.json()["plan_name"], regoaled.json()["goal"]) == ("Mine", "endurance")
    assert regoaled.json()["source"] == "custom"  # source never changes


def test_patch_plan_errors(api):
    headers = _login(api)
    bob = _login(api, email="bob@example.com")
    plan = _created(api, headers)
    archived = _archived(api, headers)
    url = f"{PLANS}/{plan['id']}"

    for body in ({}, {"plan_name": None}, {"goal": None}, {"plan_name": ""}, {"goal": "x"}):
        assert api.patch(url, json=body, headers=headers).status_code == 422, body
    assert api.patch(url, json={"goal": "strength"}, headers=bob).status_code == 404
    assert (
        api.patch(f"{PLANS}/999999", json={"goal": "strength"}, headers=headers).status_code == 404
    )
    archived_url = f"{PLANS}/{archived['id']}"
    assert api.patch(archived_url, json={"goal": "strength"}, headers=headers).status_code == 409


# ---------------------------------------------------------------- POST .../sessions


def test_add_session_stores_it_with_its_exercises_in_weekday_order(api):
    headers = _login(api)
    plan = _created(api, headers, _session(2), _session(6))

    response = api.post(
        f"{PLANS}/{plan['id']}/sessions",
        json=_session(4, "Push-up", "Lateral raise"),
        headers=headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["num_training_days"] == 3
    assert [(s["day_of_week"], s["session_order"]) for s in body["sessions"]] == [
        (2, 1),
        (4, 2),
        (6, 3),
    ]
    added = _by_day(body)[4]
    assert added["session_name"] == "Day 2"
    assert [e["exercise_name"] for e in added["exercises"]] == ["Push-up", "Lateral raise"]


def test_add_session_errors_store_nothing(api):
    headers = _login(api)
    bob = _login(api, email="bob@example.com")
    plan = _created(api, headers, _session(2))
    url = f"{PLANS}/{plan['id']}/sessions"
    unknown = {"exercise_id": 999_999, "planned_sets": 3, "planned_reps": 10, "rest_seconds": 60}

    assert _details(api.post(url, json=_session(2), headers=headers), 409) == [
        ("body.day_of_week", "conflict")
    ]
    assert _details(
        api.post(url, json={"day_of_week": 3, "exercises": [unknown]}, headers=headers), 422
    ) == [("body.exercises.0.exercise_id", "unknown_exercise")]
    assert _details(
        api.post(url, json=_session(3, "Push-up", "Push-up"), headers=headers), 422
    ) == [("body.exercises.1.exercise_id", "duplicate")]
    assert (
        api.post(url, json={"day_of_week": 3, "exercises": []}, headers=headers).status_code == 422
    )
    assert api.post(url, json=_session(3), headers=bob).status_code == 404
    assert len(api.get(f"{PLANS}/{plan['id']}", headers=headers).json()["sessions"]) == 1

    archived = _archived(api, headers)
    archived_url = f"{PLANS}/{archived['id']}/sessions"
    assert api.post(archived_url, json=_session(3), headers=headers).status_code == 409


# ---------------------------------------------------------------- DELETE /training-sessions/{id}


def test_delete_session_renumbers_and_the_last_one_is_409(api):
    headers = _login(api)
    bob = _login(api, email="bob@example.com")
    plan = _created(api, headers, _session(1), _session(3), _session(5))
    first, middle, last = (s["id"] for s in plan["sessions"])

    assert api.delete(SESSIONS.format(middle), headers=bob).status_code == 404
    assert api.delete(SESSIONS.format(middle), headers=headers).status_code == 204
    after = api.get(f"{PLANS}/{plan['id']}", headers=headers).json()
    assert after["num_training_days"] == 2
    assert [(s["id"], s["session_order"]) for s in after["sessions"]] == [(first, 1), (last, 2)]

    assert api.delete(SESSIONS.format(first), headers=headers).status_code == 204
    assert api.delete(SESSIONS.format(last), headers=headers).status_code == 409
    assert api.delete(SESSIONS.format(middle), headers=headers).status_code == 404

    archived = _archived(api, headers)
    archived_session = archived["sessions"][0]["id"]
    assert api.delete(SESSIONS.format(archived_session), headers=headers).status_code == 409


# ---------------------------------------------------------------- PATCH /training-sessions/{id}


def test_patch_session_renames_and_moves_with_a_new_order(api):
    headers = _login(api)
    plan = _created(api, headers, _session(1), _session(3))
    monday = _by_day(plan)[1]["id"]

    renamed = api.patch(SESSIONS.format(monday), json={"session_name": " Legs "}, headers=headers)
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["session_name"], renamed.json()["day_of_week"]) == ("Legs", 1)

    both = api.patch(
        SESSIONS.format(monday), json={"day_of_week": 6, "session_name": "Sat"}, headers=headers
    )
    assert (both.json()["day_of_week"], both.json()["session_name"]) == (6, "Sat")
    assert both.json()["session_order"] == 2  # now after Wednesday
    plan = api.get(f"{PLANS}/{plan['id']}", headers=headers).json()
    assert [(s["day_of_week"], s["session_order"]) for s in plan["sessions"]] == [(3, 1), (6, 2)]


def test_patch_session_errors(api):
    headers = _login(api)
    plan = _created(api, headers, _session(1), _session(3))
    url = SESSIONS.format(plan["sessions"][0]["id"])

    for body in ({}, {"session_name": None}, {"day_of_week": None}, {"session_name": "x" * 31}):
        assert api.patch(url, json=body, headers=headers).status_code == 422, body
    assert _details(api.patch(url, json={"day_of_week": 3}, headers=headers), 409) == [
        ("body.day_of_week", "conflict")
    ]
    archived = _archived(api, headers)
    archived_url = SESSIONS.format(archived["sessions"][0]["id"])
    assert api.patch(archived_url, json={"session_name": "x"}, headers=headers).status_code == 409


# ---------------------------------------------------------------- PUT .../exercises


def test_replace_exercises_merges_by_id_and_keeps_a_left_out_weight(api):
    headers = _login(api)
    plan = _created(
        api,
        headers,
        {
            "day_of_week": 1,
            "exercises": [
                _entry("Barbell bench press", planned_weight=60),
                _entry("Lateral raise", planned_weight=8),
                _entry("Push-up"),
            ],
        },
    )
    session = plan["sessions"][0]
    bench, lateral, push_up = session["exercises"]

    response = api.put(
        EXERCISES.format(session["id"]),
        json={
            "exercises": [
                # an id without planned_weight keeps the stored 60 kg
                {k: bench[k] for k in ("id", "exercise_id", "rest_seconds")}
                | {"planned_sets": 5, "planned_reps": 5},
                # an explicit null clears it
                _entry("Lateral raise", planned_weight=None) | {"id": lateral["id"]},
                # a new entry without a weight is NULL
                _entry("Dumbbell bench press"),
            ]
        },
        headers=headers,
    )

    assert response.status_code == 200, response.text
    after = response.json()["sessions"][0]
    assert [
        (e["id"], e["exercise_name"], e["sort_order"], e["planned_sets"], e["planned_weight"])
        for e in after["exercises"][:2]
    ] == [
        (bench["id"], "Barbell bench press", 1, 5, 60.0),
        (lateral["id"], "Lateral raise", 2, 3, None),
    ]
    new = after["exercises"][2]
    assert (new["exercise_name"], new["planned_weight"]) == ("Dumbbell bench press", None)
    assert new["id"] not in {bench["id"], lateral["id"], push_up["id"]}  # Push-up deleted
    # 600 + 5 * (45 + 90) + 3 * (45 + 90) + 3 * (45 + 90) = 2085 s -> 35 min
    assert after["estimated_duration"] == 35


def test_replace_exercises_errors(api):
    headers = _login(api)
    bob = _login(api, email="bob@example.com")
    plan = _created(api, headers, _session(1, "Push-up"), _session(2, "Lateral raise"))
    monday, tuesday = plan["sessions"]
    url = EXERCISES.format(monday["id"])
    other_row = tuesday["exercises"][0]["id"]

    def put(entries, who=headers):
        return api.put(url, json={"exercises": entries}, headers=who)

    assert _details(put([_entry("Push-up") | {"id": other_row}]), 422) == [
        ("body.exercises.0.id", "unknown_id")
    ]
    own = monday["exercises"][0]["id"]
    assert _details(
        put([_entry("Push-up") | {"id": own}, _entry("Lateral raise") | {"id": own}]), 422
    ) == [("body.exercises.1.id", "duplicate")]
    assert _details(put([_entry("Push-up"), _entry("Push-up")]), 422) == [
        ("body.exercises.1.exercise_id", "duplicate")
    ]
    unknown = {"exercise_id": 999_999, "planned_sets": 3, "planned_reps": 10, "rest_seconds": 60}
    assert _details(put([unknown]), 422) == [("body.exercises.0.exercise_id", "unknown_exercise")]
    assert put([]).status_code == 422  # 1-15 entries
    assert put([_entry("Push-up")], who=bob).status_code == 404
    assert (
        api.put(
            EXERCISES.format(999_999), json={"exercises": [_entry("Push-up")]}, headers=headers
        ).status_code
        == 404
    )

    archived = _archived(api, headers)
    archived_url = EXERCISES.format(archived["sessions"][0]["id"])
    archived_put = api.put(archived_url, json={"exercises": [_entry("Push-up")]}, headers=headers)
    assert archived_put.status_code == 409


# ---------------------------------------------------------------- accept, PATCH /session-exercises


def test_accept_rejects_a_session_without_exercises(api):
    headers = _login(api)
    plan = _created(api, headers, _session(1), _session(2))
    with _sync_engine().begin() as db:  # the API never leaves a session empty
        db.execute(
            text("DELETE FROM session_exercise WHERE training_session_id = :s"),
            {"s": plan["sessions"][1]["id"]},
        )

    response = api.post(f"{PLANS}/{plan['id']}/accept", headers=headers)

    assert _details(response, 422) == [("sessions.1.exercises", "empty_plan")]
    assert api.get(f"{PLANS}/{plan['id']}", headers=headers).json()["status"] == "draft"


def test_session_exercise_patch_uses_the_own_plan_ranges_and_recomputes_the_duration(api):
    headers = _login(api)
    plan = _created(api, headers, {"day_of_week": 1, "exercises": [_entry("Push-up", 3, 10, 90)]})
    session = plan["sessions"][0]
    url = f"/api/v1/session-exercises/{session['exercises'][0]['id']}"
    assert session["estimated_duration"] == 20  # 600 + 3 * 135 = 1005 s, up to 5 min

    assert api.patch(url, json={"planned_sets": 10}, headers=headers).status_code == 200
    after = api.get(f"{PLANS}/{plan['id']}", headers=headers).json()["sessions"][0]
    assert after["estimated_duration"] == 35  # 600 + 10 * 135 = 1950 s

    for body in ({"planned_sets": 11}, {"planned_reps": 101}, {"rest_seconds": 601}):
        assert api.patch(url, json=body, headers=headers).status_code == 422, body


# ---------------------------------------------------------------- the whole loop


def test_own_plan_with_an_own_exercise_is_accepted_scheduled_and_progressed(api):
    """FR-P11 with FR-P10 and FR-A5: vector A of algorithms.md 6 on an own plan."""
    headers = _login(api)
    chest = _rows("SELECT id FROM muscle_group WHERE group_name = 'chest'")[0][0]
    own = api.post(
        "/api/v1/exercises",
        json={
            "name": "Floor press",
            "difficulty_level": "beginner",
            "equipment": "home",
            "primary_muscle_group_id": chest,
        },
        headers=headers,
    ).json()
    planned = {
        "exercise_id": own["id"],
        "planned_sets": 3,
        "planned_reps": 10,
        "rest_seconds": 90,
        "planned_weight": 60,
    }
    plan = _created(api, headers, {"day_of_week": TODAY.isoweekday(), "exercises": [planned]})
    _accept(api, headers, plan["id"])

    upcoming = api.get("/api/v1/sessions/next", headers=headers)
    assert upcoming.status_code == 200, upcoming.text
    session = upcoming.json()["session"]
    assert (upcoming.json()["date"], session["id"]) == (
        TODAY.isoformat(),
        plan["sessions"][0]["id"],
    )
    slot = session["exercises"][0]
    assert (slot["exercise_id"], slot["exercise_name"]) == (own["id"], "Floor press")

    workout = api.post(
        "/api/v1/workouts",
        json={
            "training_session_id": session["id"],
            "log_date": TODAY.isoformat(),
            "rpe_rating": 6,
            "exercises": [
                {
                    "exercise_id": own["id"],
                    "session_exercise_id": slot["id"],
                    "sort_order": 1,
                    "sets": [
                        {"set_number": n, "reps": 10, "weight": 60, "completed": True}
                        for n in (1, 2, 3)
                    ],
                }
            ],
        },
        headers=headers,
    )

    assert workout.status_code == 201, workout.text
    adjustment = workout.json()["adjustments"][0]
    assert (adjustment["reason"], adjustment["new_weight"]) == ("progression", 62.5)
    active = api.get(f"{PLANS}/active", headers=headers).json()
    assert active["sessions"][0]["exercises"][0]["planned_weight"] == 62.5
    nxt = api.get("/api/v1/sessions/next", headers=headers).json()
    assert nxt["date"] == (TODAY + timedelta(7)).isoformat()  # today's session is done
