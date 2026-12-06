"""Offline sync over HTTP on PostgreSQL (B-27; NFR-OFF, D10, D27; api-rules.md "Sync").

DB-13's change feed and lookup are tested in test_sync_store.py; these tests check the
two routes: every push outcome (a)-(g) of api-rules.md "Sync" per entity where it applies,
the cases (a)-(g) leave open, replays that change no row, item-relative errors that
never undo another item, synced workouts that update records but never adapt the plan,
pull paging and cursors, the request envelope, and S-02 (tasks.md). Uses the fixtures of
the diet plan tests (the whole seed); skipped without PostgreSQL.
"""

import base64
import json
import uuid
from datetime import datetime, timedelta

from sqlalchemy import text

from app.db.repositories.sync import SqlSyncStore
from app.db.repositories.workouts import SqlWorkoutStore
from tests.db import test_diet_plans as diet
from tests.db.test_diet_plans import TODAY, _login, _rows

api = diet.api
seeded = diet.seeded
migrated_db = diet.migrated_db
_close_sync_engine = diet._close_sync_engine

PUSH, PULL = "/api/v1/sync/push", "/api/v1/sync/pull"
TABLES = {
    "workout": "workout_log",
    "nutrition_log": "nutrition_log",
    "body_metrics": "body_metrics",
}
BAR = {"name": "Chocolate bar", "kcal": 244, "protein": 4.3, "fat": 12.0, "carbs": 30.5}
STALE = "2020-01-01T00:00:00.000001Z"


# ---------------------------------------------------------------- helpers


def _uuid() -> str:
    return str(uuid.uuid4())


def _create(entity: str, client_uuid: str, data: dict) -> dict:
    return {"entity": entity, "client_uuid": client_uuid, "data": data}


def _edit(entity: str, client_uuid: str, base: str | None, data: dict) -> dict:
    return {"entity": entity, "client_uuid": client_uuid, "base_updated_at": base, "data": data}


def _delete(entity: str, client_uuid: str, base: str | None) -> dict:
    return {"entity": entity, "client_uuid": client_uuid, "deleted": True, "base_updated_at": base}


def _push(api, headers, *changes) -> list[dict]:
    response = api.post(PUSH, json={"changes": list(changes)}, headers=headers)
    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert [r["client_uuid"] for r in results] == [c["client_uuid"] for c in changes]
    return results


def _statuses(results: list[dict]) -> list[str]:
    return [r["status"] for r in results]


def _pull_all(api, headers, limit: int = 100, cursor: str | None = None):
    """Every page until has_more is false: (changes, the last next_cursor)."""
    changes = []
    while True:
        params = {"limit": limit} | ({"cursor": cursor} if cursor else {})
        response = api.get(PULL, params=params, headers=headers)
        assert response.status_code == 200, response.text
        page = response.json()
        assert len(page["changes"]) <= limit
        changes += page["changes"]
        cursor = page["next_cursor"]
        if not page["has_more"]:
            return changes, cursor


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _row(entity: str, client_uuid: str):
    rows = _rows(f"SELECT * FROM {TABLES[entity]} WHERE client_uuid = :u", u=uuid.UUID(client_uuid))
    return rows[0] if rows else None


def _snapshot() -> dict[str, list]:
    """Every row the sync writes, with its updated_at where it has one."""
    tables = {
        **{t: f"SELECT id, updated_at, deleted_at FROM {t} ORDER BY id" for t in TABLES.values()},
        "workout_set": "SELECT * FROM workout_set ORDER BY id",
        "nutrition_log_food_item": "SELECT * FROM nutrition_log_food_item ORDER BY 1, 2",
        "nutrition_log_custom_item": "SELECT * FROM nutrition_log_custom_item ORDER BY id",
        "personal_record": "SELECT * FROM personal_record ORDER BY id",
        "plan_adjustment": "SELECT * FROM plan_adjustment ORDER BY id",
        "notification": "SELECT id FROM notification ORDER BY id",
        "user_profile": "SELECT user_id, current_weight, tdee FROM user_profile ORDER BY 1",
    }
    return {name: [tuple(r) for r in _rows(sql)] for name, sql in tables.items()}


def _foods() -> tuple[int, int]:
    rows = _rows("SELECT id FROM food_item WHERE user_id IS NULL AND is_active ORDER BY id LIMIT 2")
    return rows[0].id, rows[1].id


def _log(grams=(100, 50), custom=(BAR,), **fields) -> dict:
    first, second = _foods()
    items = [{"food_item_id": f, "grams": g} for f, g in zip((first, second), grams, strict=False)]
    return {
        "log_date": TODAY.isoformat(),
        "meal_type": "lunch",
        "hunger_level_before": 3,
        "items": items,
        "custom_items": list(custom),
    } | fields


def _metrics(day=TODAY, weight=80.0, **fields) -> dict:
    return {"measured_on": day.isoformat(), "weight": weight} | fields


def _session(api, headers) -> dict:
    """The first session of an accepted generated plan (planned weights still null)."""
    plan = api.post(
        "/api/v1/training-plans/generate",
        json={
            "goal": "strength",
            "num_training_days": 3,
            "experience_level": "beginner",
            "equipment": "gym",
        },
        headers=headers,
    ).json()
    accepted = api.post(f"/api/v1/training-plans/{plan['id']}/accept", headers=headers)
    assert accepted.status_code == 200, accepted.text
    return plan["sessions"][0]


def _workout(session: dict | None = None, rpe: int = 7, weight: float = 40.0, **fields) -> dict:
    """Every planned exercise of `session` with its sets at `rpe`; without a session one
    library exercise."""
    if session is None:
        exercise = _rows("SELECT id FROM exercise WHERE user_id IS NULL ORDER BY id LIMIT 1")[0]
        planned = [{"id": None, "exercise_id": exercise.id, "sort_order": 1, "planned_sets": 2}]
    else:
        planned = session["exercises"]
    return {
        "training_session_id": None if session is None else session["id"],
        "log_date": TODAY.isoformat(),
        "rpe_rating": rpe,
        "exercises": [
            {
                "exercise_id": e["exercise_id"],
                "session_exercise_id": e["id"],
                "sort_order": e["sort_order"],
                "sets": [
                    {"set_number": n, "reps": 8, "weight": weight, "completed": True, "rpe": rpe}
                    for n in range(1, e["planned_sets"] + 1)
                ],
            }
            for e in planned
        ],
    } | fields


def _three(api, headers) -> tuple[dict, list[dict]]:
    """A workout, a nutrition log and a measurement created by push: (uuids, results)."""
    uuids = {"workout": _uuid(), "nutrition_log": _uuid(), "body_metrics": _uuid()}
    results = _push(
        api,
        headers,
        _create("workout", uuids["workout"], _workout()),
        _create("nutrition_log", uuids["nutrition_log"], _log()),
        _create("body_metrics", uuids["body_metrics"], _metrics()),
    )
    assert _statuses(results) == ["applied"] * 3
    return uuids, results


def _details(result: dict) -> list[tuple[str, str]]:
    assert result["status"] == "rejected", result
    assert result["error"]["code"] == "validation_error"
    return [(d["field"], d["code"]) for d in result["error"]["details"]]


# ---------------------------------------------------------------- push outcomes


def test_a_create_of_an_unknown_client_uuid_is_applied_with_the_rows_updated_at(api):
    """(c); applied carries the row's updated_at to the microsecond, and nothing else."""
    headers = _login(api)

    uuids, results = _three(api, headers)

    for (entity, client_uuid), result in zip(uuids.items(), results, strict=True):
        row = _row(entity, client_uuid)
        assert row is not None and row.deleted_at is None, entity
        assert _time(result["updated_at"]) == row.updated_at, entity
        assert (result["server_copy"], result["error"]) == (None, None)
    weight = _rows("SELECT current_weight FROM user_profile")[0].current_weight
    assert float(weight) == 80.0  # the newest measurement reaches the profile, as online


def test_replaying_a_whole_push_is_unchanged_and_changes_no_row(api):
    """tasks.md B-27 Done: a push of creates, a delete, a body-metrics edit and a delete
    of an unknown client_uuid, sent again (its answer was lost), is unchanged item by item
    (b) and leaves every row and its updated_at as they were."""
    headers = _login(api)
    x, y = _uuid(), _uuid()
    setup = _push(
        api,
        headers,
        _create("nutrition_log", x, _log(grams=(30,))),
        _create("body_metrics", y, _metrics(TODAY - timedelta(days=1), 81)),
    )
    whole = [
        _create("workout", _uuid(), _workout()),
        _create("nutrition_log", _uuid(), _log()),
        _create("body_metrics", _uuid(), _metrics()),
        _delete("nutrition_log", x, setup[0]["updated_at"]),
        _edit("body_metrics", y, setup[1]["updated_at"], _metrics(TODAY - timedelta(days=1), 80.5)),
        _delete("workout", _uuid(), None),
    ]
    first = _push(api, headers, *whole)
    assert _statuses(first) == [*["applied"] * 5, "unchanged"]
    before = _snapshot()

    replay = _push(api, headers, *whole)

    assert _statuses(replay) == ["unchanged"] * 6
    assert _snapshot() == before
    assert [r["updated_at"] for r in replay] == [r["updated_at"] for r in first]
    stored = [_row(c["entity"], c["client_uuid"]) for c in whole[:5]]
    assert [_time(r["updated_at"]) for r in replay[:5]] == [row.updated_at for row in stored]
    assert replay[5]["updated_at"] is None  # a delete of an unknown client_uuid


def test_unchanged_compares_the_values_as_stored_not_the_json(api):
    """Rounded as stored, items and sets in another order, the planned exercise the
    server matched by exercise_id sent explicitly."""
    headers = _login(api)
    session = _session(api, headers)
    w, n, b = _uuid(), _uuid(), _uuid()
    workout = _workout(session, weight=40.004)
    for e in workout["exercises"]:
        e["session_exercise_id"] = None  # matched by exercise_id
    first = _push(
        api,
        headers,
        _create("workout", w, workout),
        _create("nutrition_log", n, _log(grams=(100.04, 50.0), custom=[BAR | {"kcal": 244.004}])),
        _create("body_metrics", b, _metrics(weight=80.004, waist=90.005)),
    )
    assert _statuses(first) == ["applied"] * 3

    same_workout = _workout(session, weight=40)  # the matched session_exercise_ids sent
    for e in same_workout["exercises"]:
        e["sets"].reverse()
    same_log = _log(grams=(100, 50), custom=[BAR])
    same_log["items"].reverse()
    again = _push(
        api,
        headers,
        _create("workout", w, same_workout),
        _create("nutrition_log", n, same_log),
        _create("body_metrics", b, _metrics(weight=80, waist=90.01)),
    )

    assert _statuses(again) == ["unchanged"] * 3


def test_a_create_of_a_known_client_uuid_with_other_data_is_a_conflict_with_the_server_copy(api):
    """(c); server_copy has the GET shape of the entity."""
    headers = _login(api)
    uuids, _ = _three(api, headers)
    before = _snapshot()

    results = _push(
        api,
        headers,
        _create("workout", uuids["workout"], _workout(rpe=8)),
        _create("nutrition_log", uuids["nutrition_log"], _log(grams=(120, 50))),
        _create("body_metrics", uuids["body_metrics"], _metrics(weight=81)),
    )

    assert _statuses(results) == ["conflict"] * 3
    assert [r["updated_at"] for r in results] == [None] * 3
    workout, log, metrics = (r["server_copy"] for r in results)
    assert workout["rpe_rating"] == 7 and workout["exercises"][0]["sets"][0]["weight"] == 40
    assert log["items"][0]["grams"] == 100 and log["custom_items"][0]["name"] == BAR["name"]
    assert metrics["weight"] == 80 and metrics["client_uuid"] == uuids["body_metrics"]
    assert _snapshot() == before


def test_any_change_to_a_deleted_client_uuid_is_a_conflict_with_the_tombstone(api):
    """(d) a deleted item stays deleted: a create again, a body-metrics edit."""
    headers = _login(api)
    uuids, created = _three(api, headers)
    deletes = _push(
        api,
        headers,
        *(_delete(e, u, r["updated_at"]) for (e, u), r in zip(uuids.items(), created, strict=True)),
    )
    assert _statuses(deletes) == ["applied"] * 3
    before = _snapshot()

    results = _push(
        api,
        headers,
        _create("workout", uuids["workout"], _workout()),
        _create("nutrition_log", uuids["nutrition_log"], _log()),
        _edit("body_metrics", uuids["body_metrics"], deletes[2]["updated_at"], _metrics(weight=70)),
        _create("body_metrics", uuids["body_metrics"], _metrics()),
    )

    assert _statuses(results) == ["conflict"] * 4
    for entity, result in zip([*uuids, "body_metrics"], results, strict=True):
        row = _row(entity, result["client_uuid"])
        assert result["server_copy"] == {
            "deleted_at": result["server_copy"]["deleted_at"],
            "data": None,
        }
        assert _time(result["server_copy"]["deleted_at"]) == row.deleted_at
    assert _snapshot() == before


def test_a_delete_of_a_tombstone_or_of_an_unknown_client_uuid_is_unchanged(api):
    """(b); the tombstone's updated_at, null for an unknown client_uuid."""
    headers = _login(api)
    uuids, created = _three(api, headers)
    deleted = _push(api, headers, _delete("workout", uuids["workout"], created[0]["updated_at"]))

    results = _push(
        api,
        headers,
        _delete("workout", uuids["workout"], STALE),
        _delete("nutrition_log", _uuid(), None),
        _delete("body_metrics", _uuid(), STALE),
    )

    assert _statuses(results) == ["unchanged"] * 3
    assert results[0]["updated_at"] == deleted[0]["updated_at"]
    assert results[1]["updated_at"] is None and results[2]["updated_at"] is None


def test_a_delete_needs_the_rows_current_updated_at(api):
    """(e) for every entity: a stale or missing base_updated_at is a conflict with the
    live row; the current one deletes it softly."""
    headers = _login(api)
    uuids, created = _three(api, headers)
    before = _snapshot()
    stale = [_delete(e, u, STALE) for e in uuids for u in [uuids[e]]]
    missing = [_delete(e, u, None) for e in uuids for u in [uuids[e]]]

    conflicts = _push(api, headers, *stale, *missing)

    assert _statuses(conflicts) == ["conflict"] * 6
    assert conflicts[0]["server_copy"]["exercises"]
    assert conflicts[1]["server_copy"]["custom_items"]
    assert conflicts[2]["server_copy"]["measured_on"] == TODAY.isoformat()
    assert _snapshot() == before

    applied = _push(
        api,
        headers,
        *(_delete(e, u, r["updated_at"]) for (e, u), r in zip(uuids.items(), created, strict=True)),
    )

    assert _statuses(applied) == ["applied"] * 3
    for (entity, client_uuid), result in zip(uuids.items(), applied, strict=True):
        row = _row(entity, client_uuid)
        assert row.deleted_at is not None
        assert _time(result["updated_at"]) == row.updated_at


def test_a_body_metrics_edit_needs_the_rows_current_updated_at(api):
    """(e): stale is a conflict; the updated_at of each result is the next base."""
    headers = _login(api)
    b = _uuid()
    (created,) = _push(api, headers, _create("body_metrics", b, _metrics(chest=100)))

    (stale,) = _push(api, headers, _edit("body_metrics", b, STALE, _metrics(weight=79)))
    (first,) = _push(
        api, headers, _edit("body_metrics", b, created["updated_at"], _metrics(weight=79))
    )
    (old_base,) = _push(
        api, headers, _edit("body_metrics", b, created["updated_at"], _metrics(weight=78))
    )
    (second,) = _push(
        api, headers, _edit("body_metrics", b, first["updated_at"], _metrics(weight=78))
    )

    assert _statuses([stale, first, old_base, second]) == [
        "conflict",
        "applied",
        "conflict",
        "applied",
    ]
    assert stale["server_copy"]["weight"] == 80 and old_base["server_copy"]["weight"] == 79
    row = _row("body_metrics", b)
    assert (float(row.weight), row.chest) == (78.0, None)  # fields not sent become null
    assert _time(second["updated_at"]) == row.updated_at
    assert float(_rows("SELECT current_weight FROM user_profile")[0].current_weight) == 78.0


def test_one_live_measurement_per_day_and_sync_never_rewrites_its_client_uuid(api):
    """(f) a create on a taken day, and an edit that moves a row to one, are
    conflicts with that day's row; the online POST still
    replaces the day's row."""
    headers = _login(api)
    today, yesterday = _uuid(), _uuid()
    created = _push(
        api,
        headers,
        _create("body_metrics", today, _metrics()),
        _create("body_metrics", yesterday, _metrics(TODAY - timedelta(days=1), 81)),
    )
    before = _snapshot()

    results = _push(
        api,
        headers,
        _create("body_metrics", _uuid(), _metrics(weight=82)),
        _edit("body_metrics", yesterday, created[1]["updated_at"], _metrics(weight=81)),
    )

    assert _statuses(results) == ["conflict", "conflict"]
    for result in results:
        assert result["server_copy"]["client_uuid"] == today
        assert result["server_copy"]["weight"] == 80
    assert _snapshot() == before
    row_id = _row("body_metrics", today).id
    online = api.post(
        "/api/v1/body-metrics", json=_metrics(weight=83) | {"client_uuid": _uuid()}, headers=headers
    )
    assert online.status_code == 201, online.text
    assert online.json()["id"] == row_id  # the online POST replaces the day's row


def test_a_body_metrics_edit_of_an_unknown_client_uuid_is_a_create(api):
    """An edit of an unknown client_uuid is a create: the measurement is kept."""
    headers = _login(api)
    b = _uuid()

    (result,) = _push(api, headers, _edit("body_metrics", b, STALE, _metrics(weight=77)))

    assert result["status"] == "applied"
    assert float(_row("body_metrics", b).weight) == 77.0


def test_workout_and_nutrition_log_edits_are_rejected_as_append_only(api):
    """A log edit is rejected as append_only; an identical edit is still unchanged (b)."""
    headers = _login(api)
    uuids, created = _three(api, headers)
    before = _snapshot()

    results = _push(
        api,
        headers,
        _edit("workout", uuids["workout"], created[0]["updated_at"], _workout(rpe=9)),
        _edit("nutrition_log", uuids["nutrition_log"], created[1]["updated_at"], _log(grams=(1,))),
        _edit("nutrition_log", _uuid(), STALE, _log()),
        _edit("workout", uuids["workout"], created[0]["updated_at"], _workout()),
    )

    assert _statuses(results) == ["rejected", "rejected", "rejected", "unchanged"]
    for result in results[:3]:
        assert _details(result) == [("base_updated_at", "append_only")]
    assert _snapshot() == before


def test_invalid_data_is_rejected_with_item_relative_fields_and_later_items_still_apply(api):
    """(g): the online endpoint's errors, schema and service ones, with `data.` fields;
    each item has its own transaction, so a rejected item undoes nothing else."""
    headers = _login(api)
    w1, n1, w2 = _uuid(), _uuid(), _uuid()
    negative = _workout()
    negative["exercises"][0]["sets"][0]["reps"] = -1
    unknown_exercise = _workout()
    unknown_exercise["exercises"][0]["exercise_id"] = 999_999
    unknown_food = _log()
    unknown_food["items"][0]["food_item_id"] = 999_999
    future = (TODAY + timedelta(days=5)).isoformat()
    rejected = [
        _create("workout", _uuid(), negative),
        _create("workout", _uuid(), unknown_exercise),
        _create("nutrition_log", _uuid(), unknown_food),
        _create("nutrition_log", _uuid(), _log(custom=[BAR | {"kcal": -1}])),
        _create("body_metrics", _uuid(), _metrics(TODAY + timedelta(days=5))),
        _create("workout", _uuid(), _workout(log_date=future)),
        _create("body_metrics", _uuid(), "not an object"),
    ]

    results = _push(
        api,
        headers,
        _create("workout", w1, _workout()),
        *rejected,
        _create("nutrition_log", n1, _log()),
        _create("workout", w2, _workout(rpe=6)),
    )

    assert _statuses(results) == ["applied", *["rejected"] * 7, "applied", "applied"]
    assert [_details(r) for r in results[1:8]] == [
        [("data.exercises.0.sets.0.reps", "greater_than_equal")],
        [("data.exercises.0.exercise_id", "not_found")],
        [("data.items.0.food_item_id", "not_found")],
        [("data.custom_items.0.kcal", "greater_than_equal")],
        [("data.measured_on", "future_date")],
        [("data.log_date", "future_date")],
        [("data", "model_type")],
    ]
    for change in rejected:
        assert _row(change["entity"], change["client_uuid"]) is None
    assert all(
        _row(e, u) is not None for e, u in [("workout", w1), ("nutrition_log", n1), ("workout", w2)]
    )


def test_a_value_the_database_refuses_rejects_only_that_item(api, monkeypatch):
    """api-rules.md "Sync" (g): a value that passes validation but that PostgreSQL refuses
    (SQLSTATE class 22) rejects only its item, 422 `invalid_value` without `field`; its
    transaction is rolled back and the items before and after it apply. No real input is
    known to reach this, so the store raises a genuine class-22 error after its insert."""
    from app.db.repositories.body_metrics import SqlBodyMetricsStore

    insert = SqlBodyMetricsStore.insert

    async def refused_after_insert(self, user_id, values, client_uuid):
        metrics_id = await insert(self, user_id, values, client_uuid)
        if float(values.weight) == 77.7:
            await self._session.execute(text("SELECT 1 / 0"))  # SQLSTATE 22012
        return metrics_id

    monkeypatch.setattr(SqlBodyMetricsStore, "insert", refused_after_insert)
    headers = _login(api)
    before, refused, after = _uuid(), _uuid(), _uuid()

    results = _push(
        api,
        headers,
        _create("body_metrics", before, _metrics(TODAY - timedelta(days=2), 80)),
        _create("body_metrics", refused, _metrics(TODAY - timedelta(days=1), 77.7)),
        _create("body_metrics", after, _metrics(TODAY, 79)),
    )

    assert _statuses(results) == ["applied", "rejected", "applied"]
    error = results[1]["error"]
    assert error["code"] == "validation_error"
    assert error["details"] == [
        {"code": "invalid_value", "message": "A value is not accepted by the database"}
    ]
    assert _row("body_metrics", refused) is None
    assert _row("body_metrics", before) is not None
    assert _row("body_metrics", after) is not None


def test_an_item_of_the_wrong_shape_is_rejected_before_anything_else(api):
    """Push item shape: a delete with data, a create without data, and a
    data.client_uuid other than the item's."""
    headers = _login(api)
    uuids, created = _three(api, headers)
    before = _snapshot()

    results = _push(
        api,
        headers,
        _delete("workout", uuids["workout"], created[0]["updated_at"]) | {"data": _workout()},
        {"entity": "nutrition_log", "client_uuid": _uuid()},
        _create("body_metrics", _uuid(), _metrics(client_uuid=_uuid())),
    )

    assert [_details(r) for r in results[:3]] == [
        [("data", "not_allowed")],
        [("data", "missing")],
        [("data.client_uuid", "mismatch")],
    ]
    assert _snapshot() == before
    n = _uuid()
    (fine,) = _push(api, headers, _create("nutrition_log", n, _log(client_uuid=n)))
    assert fine["status"] == "applied"  # data.client_uuid equal to the item's, or null


def test_a_synced_workout_at_rpe_9_never_adapts_the_plan_but_sets_personal_records(api):
    """api-rules.md "Sync": records and their achievement notifications as online, no
    plan_adjustment, the planned values unchanged; the same workout online adapts."""
    headers = _login(api)
    session = _session(api, headers)
    planned = (
        "SELECT id, planned_sets, planned_reps, planned_weight FROM session_exercise ORDER BY id"
    )
    plan_before = _rows(planned)
    w = _uuid()

    (result,) = _push(api, headers, _create("workout", w, _workout(session, rpe=9, weight=60)))

    assert result["status"] == "applied"
    workout_id = _row("workout", w).id
    assert _rows("SELECT count(*) AS n FROM plan_adjustment")[0].n == 0
    assert _rows(planned) == plan_before
    records = _rows("SELECT * FROM personal_record WHERE workout_log_id = :w", w=workout_id)
    assert len(records) == len(session["exercises"])
    assert {float(r.max_weight) for r in records} == {60.0}
    notes = _rows("SELECT data FROM notification WHERE message_type = 'achievement'")
    assert {n.data["personal_record_id"] for n in notes} == {r.id for r in records}

    online = api.post(
        "/api/v1/workouts",
        json=_workout(session, rpe=9, weight=60) | {"client_uuid": _uuid()},
        headers=headers,
    )
    assert online.status_code == 201, online.text
    assert online.json()["adjustments"]  # the same data adapts the plan online


def test_a_lost_race_with_an_online_create_is_a_conflict_with_the_rows_that_won(api, monkeypatch):
    """An online create of the same client_uuid commits between the lookup and the write:
    the workout insert fails and the item is decided again in a new transaction; the
    nutrition store answers with the winner (its replay). Either way the server copy wins."""
    headers = _login(api)
    user = _rows("SELECT id FROM app_user")[0].id
    w, n = _uuid(), _uuid()
    insert_workout = SqlWorkoutStore.insert_workout
    lookup = SqlSyncStore.lookup

    async def racing_insert(self, user_id, workout, session_exercise_ids):
        if workout.client_uuid == uuid.UUID(w) and _row("workout", w) is None:
            with diet._sync_engine().begin() as db:
                db.execute(
                    text(
                        "INSERT INTO workout_log (user_id, client_uuid, log_date, rpe_rating)"
                        " VALUES (:u, :c, :d, 5)"
                    ),
                    {"u": user, "c": w, "d": TODAY},
                )
        return await insert_workout(self, user_id, workout, session_exercise_ids)

    async def racing_lookup(self, user_id, entity, client_uuid):
        row = await lookup(self, user_id, entity, client_uuid)
        if client_uuid == uuid.UUID(n) and row is None:
            with diet._sync_engine().begin() as db:
                db.execute(
                    text(
                        "INSERT INTO nutrition_log (user_id, client_uuid, log_date, meal_type,"
                        " actual_cals, actual_protein, actual_fat, actual_carbs)"
                        " VALUES (:u, :c, :d, 'snack', 1, 1, 1, 1)"
                    ),
                    {"u": user, "c": n, "d": TODAY},
                )
        return row

    monkeypatch.setattr(SqlWorkoutStore, "insert_workout", racing_insert)
    monkeypatch.setattr(SqlSyncStore, "lookup", racing_lookup)

    results = _push(
        api, headers, _create("workout", w, _workout()), _create("nutrition_log", n, _log())
    )

    assert _statuses(results) == ["conflict", "conflict"]
    assert results[0]["server_copy"]["rpe_rating"] == 5
    assert results[1]["server_copy"]["meal_type"] == "snack"
    assert _rows("SELECT count(*) AS n FROM workout_log")[0].n == 1
    assert _rows("SELECT count(*) AS n FROM nutrition_log")[0].n == 1


# ---------------------------------------------------------------- pull


def test_a_nutrition_log_with_one_off_items_round_trips_through_push_and_pull(api):
    headers = _login(api)
    n = _uuid()
    data = _log(custom=[BAR, BAR | {"name": "Juice", "kcal": 56, "grams": 250}])
    _push(api, headers, _create("nutrition_log", n, data))

    changes, _ = _pull_all(api, headers)

    (change,) = [c for c in changes if c["client_uuid"] == n]
    assert change["entity"] == "nutrition_log" and change["deleted_at"] is None
    log = change["data"]
    assert [log] == api.get("/api/v1/nutrition-logs", headers=headers).json()["items"]
    assert [(c["name"], c["grams"]) for c in log["custom_items"]] == [
        ("Chocolate bar", None),
        ("Juice", 250),
    ]
    assert _push(api, headers, _create("nutrition_log", n, data))[0]["status"] == "unchanged"


def test_paging_with_limit_1_returns_every_change_once_and_in_order(api):
    """Tombstones too, also without a cursor (api-rules.md "Sync"); the last cursor sends
    the last minute again (the 60 s overlap)."""
    headers = _login(api)
    uuids, created = _three(api, headers)
    extra = [_uuid() for _ in range(3)]
    _push(
        api,
        headers,
        _create("body_metrics", extra[0], _metrics(TODAY - timedelta(days=2))),
        _create("nutrition_log", extra[1], _log(grams=(10,))),
        _create("workout", extra[2], _workout(rpe=5)),
        _delete("workout", uuids["workout"], created[0]["updated_at"]),
    )

    changes, cursor = _pull_all(api, headers, limit=1)

    keys = [c["client_uuid"] for c in changes]
    assert sorted(keys) == sorted([*uuids.values(), *extra])  # once each
    order = [(_time(c["updated_at"]), c["entity"]) for c in changes]
    assert order == sorted(order)
    (tombstone,) = [c for c in changes if c["client_uuid"] == uuids["workout"]]
    assert tombstone["data"] is None
    assert _time(tombstone["deleted_at"]) == _row("workout", uuids["workout"]).deleted_at
    for change in changes:
        assert (
            _time(change["updated_at"]) == _row(change["entity"], change["client_uuid"]).updated_at
        )
    again, _ = _pull_all(api, headers, cursor=cursor)
    assert sorted(c["client_uuid"] for c in again) == sorted(keys)  # all within the minute


def test_a_malformed_cursor_or_limit_is_422(api):
    headers = _login(api)
    other_keys = base64.urlsafe_b64encode(json.dumps({"t": "x"}).encode()).decode().rstrip("=")
    for cursor in ["nope!", "", "e30", other_keys]:
        response = api.get(PULL, params={"cursor": cursor}, headers=headers)
        assert response.status_code == 422, cursor
        assert response.json()["code"] == "validation_error"
        assert [d["field"] for d in response.json()["details"]] == ["query.cursor"]
    for limit in [0, 101]:
        response = api.get(PULL, params={"limit": limit}, headers=headers)
        assert response.status_code == 422
        assert response.json()["details"][0]["field"] == "query.limit"
    assert api.get(PULL).status_code == 401
    assert api.post(PUSH, json={"changes": []}).status_code == 401


def test_the_request_envelope_is_checked_for_the_whole_push(api):
    """tasks.md B-27 Done: 201 items are 422; also no items, an unknown entity, a
    malformed client_uuid or a base_updated_at without a time zone; nothing is applied."""
    headers = _login(api)
    item = _create("body_metrics", _uuid(), _metrics())
    bad = [
        [item] * 201,
        [],
        [item | {"entity": "plan"}],
        [item | {"client_uuid": "not-a-uuid"}],
        [_edit("body_metrics", _uuid(), "2026-12-01T10:00:00", _metrics())],
    ]
    for changes in bad:
        response = api.post(PUSH, json={"changes": changes}, headers=headers)
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "validation_error"
    assert _rows("SELECT count(*) AS n FROM body_metrics")[0].n == 0
    ok = api.post(
        PUSH, json={"changes": [_delete("workout", _uuid(), None)] * 200}, headers=headers
    )
    assert ok.status_code == 200 and len(ok.json()["results"]) == 200


def test_another_users_rows_never_appear_and_their_client_uuid_is_unknown(api):
    """Every query is the user's: Bob's push of Ann's client_uuid creates Bob's own row,
    his delete of it is unchanged, and neither pull holds the other's rows."""
    ann = _login(api)
    bob = _login(api, email="bob@example.com")
    uuids, created = _three(api, ann)

    results = _push(
        api,
        bob,
        _delete("workout", uuids["workout"], created[0]["updated_at"]),
        _create("body_metrics", uuids["body_metrics"], _metrics(weight=90)),
    )

    assert _statuses(results) == ["unchanged", "applied"]
    assert results[0]["updated_at"] is None
    assert _row("workout", uuids["workout"]).deleted_at is None
    bobs, _ = _pull_all(api, bob)
    anns, _ = _pull_all(api, ann)
    assert [(c["client_uuid"], c["data"]["weight"]) for c in bobs] == [(uuids["body_metrics"], 90)]
    assert sorted(c["client_uuid"] for c in anns) == sorted(uuids.values())
    assert {c["data"]["weight"] for c in anns if c["entity"] == "body_metrics"} == {80}


# ---------------------------------------------------------------- S-02


def test_s02_logs_made_offline_reach_the_server_once_and_a_push_again_changes_nothing(api):
    """tasks.md S-02 Done on the API side: a workout and a nutrition entry logged in
    airplane mode are pushed after reconnecting, the push is repeated (the answer was
    lost), and each is on the server exactly once; pulls on another device see them."""
    headers = _login(api)
    session = _session(api, headers)
    queue = [
        _create("workout", _uuid(), _workout(session)),
        _create("nutrition_log", _uuid(), _log()),
    ]

    first = _push(api, headers, *queue)
    before = _snapshot()
    again = _push(api, headers, *queue)

    assert _statuses(first) == ["applied", "applied"]
    assert _statuses(again) == ["unchanged", "unchanged"]
    assert _snapshot() == before
    assert len(before["workout_log"]) == len(before["nutrition_log"]) == 1
    changes, _ = _pull_all(api, headers)
    assert sorted(c["client_uuid"] for c in changes) == sorted(c["client_uuid"] for c in queue)


def test_s02_a_measurement_created_and_deleted_offline_leaves_no_live_row(api):
    """M-20 compacts a create and a delete of an unpushed client_uuid away; pushed
    after a create, the delete with that result's updated_at leaves a tombstone only."""
    headers = _login(api)
    b = _uuid()

    (created,) = _push(api, headers, _create("body_metrics", b, _metrics()))
    (deleted,) = _push(api, headers, _delete("body_metrics", b, created["updated_at"]))

    assert (created["status"], deleted["status"]) == ("applied", "applied")
    assert _rows("SELECT count(*) AS n FROM body_metrics WHERE deleted_at IS NULL")[0].n == 0
    changes, _ = _pull_all(api, headers)
    assert [(c["client_uuid"], c["data"]) for c in changes] == [(b, None)]


def test_a_create_and_a_delete_in_one_push_leave_the_row_live(api):
    """A create and a delete in one push (api-rules.md "Sync"): the delete cannot carry the
    row's updated_at, so (e) makes it a conflict; M-20 compacts such a pair away."""
    headers = _login(api)
    b = _uuid()

    results = _push(
        api, headers, _create("body_metrics", b, _metrics()), _delete("body_metrics", b, None)
    )

    assert _statuses(results) == ["applied", "conflict"]
    assert results[1]["server_copy"]["client_uuid"] == b
    assert _row("body_metrics", b).deleted_at is None
