"""The deletion audit (app/db/deletion_audit.py; T-08, FR-U5) without PostgreSQL or MongoDB.

The FK walk runs on synthetic metadata in an in-memory SQLite database; MongoDB is a fake
with the two methods the audit calls. The full audit against PostgreSQL and MongoDB is in
test_account_deletion.py.
"""

from pathlib import Path

import pytest
from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    insert,
)

from app.db.base import Base
from app.db.deletion_audit import (
    REFERENCE_TABLES,
    ROOT,
    Audit,
    Edge,
    Finding,
    email_statements,
    format_audit,
    log_findings,
    main,
    mongo_findings,
    photo_findings,
    sql,
    user_id_pattern,
    user_paths,
    walk_findings,
)

EMAIL = "Ann.Smith@Example.com"


def synthetic() -> MetaData:
    """app_user with an owned chain, custom and library rows, a self-FK and references."""
    md = MetaData()
    Table("app_user", md, Column("id", Integer, primary_key=True), Column("email", String))
    Table(
        "plan",
        md,
        Column("id", Integer, primary_key=True),
        Column("user_id", ForeignKey("app_user.id", ondelete="CASCADE")),
    )
    Table(
        "session",
        md,
        Column("id", Integer, primary_key=True),
        Column("plan_id", ForeignKey("plan.id", ondelete="CASCADE")),
    )
    Table("item", md, Column("id", Integer, primary_key=True), Column("name", String))
    Table("item_tag", md, Column("item_id", ForeignKey("item.id"), primary_key=True))
    Table(
        "exercise",  # user_id NULL: a library row
        md,
        Column("id", Integer, primary_key=True),
        Column("user_id", ForeignKey("app_user.id", ondelete="CASCADE"), nullable=True),
    )
    Table(
        "session_exercise",  # no user_id: reached through session and through exercise
        md,
        Column("id", Integer, primary_key=True),
        Column("session_id", ForeignKey("session.id", ondelete="CASCADE")),
        Column("exercise_id", ForeignKey("exercise.id")),
        Column("item_id", ForeignKey("item.id")),
    )
    Table(
        "token",
        md,
        Column("id", Integer, primary_key=True),
        Column("user_id", ForeignKey("app_user.id", ondelete="CASCADE")),
        Column("replaced_by_id", ForeignKey("token.id", ondelete="SET NULL")),
    )
    return md


def test_paths_reach_child_tables_through_their_parents_and_skip_references():
    paths = user_paths(synthetic())

    assert set(paths) == {"app_user", "exercise", "plan", "session", "session_exercise", "token"}
    order = list(paths)  # parents first
    for name, edges in paths.items():
        assert all(order.index(e.parent) < order.index(name) for e in edges), name
    assert paths["app_user"] == ()
    assert paths["session"] == (Edge("plan_id", "plan", "id"),)
    # both FKs to reachable tables, not the one to the reference table item
    assert paths["session_exercise"] == (
        Edge("exercise_id", "exercise", "id"),
        Edge("session_id", "session", "id"),
    )
    # the self-reference is left out
    assert paths["token"] == (Edge("user_id", "app_user", "id"),)
    assert "item" not in paths and "item_tag" not in paths


@pytest.fixture
def sqlite():
    md = synthetic()
    engine = create_engine("sqlite://")
    md.create_all(engine)
    t = md.tables
    with engine.begin() as db:
        db.execute(insert(t["app_user"]), [{"id": 1, "email": "a"}, {"id": 2, "email": "b"}])
        db.execute(insert(t["plan"]), [{"id": 10, "user_id": 1}, {"id": 20, "user_id": 2}])
        db.execute(insert(t["session"]), [{"id": 100, "plan_id": 10}, {"id": 200, "plan_id": 20}])
        db.execute(insert(t["item"]), [{"id": 7, "name": "rice"}])
        db.execute(insert(t["item_tag"]), [{"item_id": 7}])
        db.execute(
            insert(t["exercise"]),
            [{"id": 1, "user_id": None}, {"id": 2, "user_id": 1}, {"id": 3, "user_id": 2}],
        )
        db.execute(
            insert(t["session_exercise"]),
            [
                {"id": 1, "session_id": 100, "exercise_id": 1, "item_id": 7},  # own, library
                {"id": 2, "session_id": 100, "exercise_id": 2, "item_id": 7},  # own, custom
                {"id": 3, "session_id": 200, "exercise_id": 3, "item_id": 7},  # user 2 only
                # user 2's session referencing user 1's custom exercise (D26 forbids it):
                # found through the reference, so the audit would show it
                {"id": 4, "session_id": 200, "exercise_id": 2, "item_id": 7},
            ],
        )
        db.execute(
            insert(t["token"]),
            [
                {"id": 1, "user_id": 1, "replaced_by_id": None},
                {"id": 2, "user_id": 1, "replaced_by_id": 1},
                {"id": 3, "user_id": 2, "replaced_by_id": None},
            ],
        )
    yield engine, md
    engine.dispose()


def test_walk_counts_every_row_that_leads_to_the_user(sqlite):
    engine, md = sqlite
    with engine.connect() as db:
        counts = {f.place: f.count for f in walk_findings(db, 1, md)}

    assert counts == {
        "app_user (by id)": 1,
        "exercise (FK walk)": 1,  # the custom one, never the library row
        "plan (FK walk)": 1,
        "session (FK walk)": 1,
        "session_exercise (FK walk)": 3,  # rows 1 and 2 by session, row 4 by exercise
        "token (FK walk)": 2,
    }


def test_walk_of_a_user_without_rows_is_all_zero(sqlite):
    engine, md = sqlite
    with engine.connect() as db:
        assert {f.count for f in walk_findings(db, 99, md)} == {0}


def test_printed_query_names_the_parameter_never_its_value(sqlite):
    engine, md = sqlite
    with engine.connect() as db:
        findings = {f.place: f for f in walk_findings(db, 1, md)}

    assert findings["app_user (by id)"].check == (
        "SELECT count(*) AS count_1 FROM app_user WHERE app_user.id = :user_id"
    )
    session = findings["session (FK walk)"].check
    assert "session.plan_id IN (SELECT plan.id FROM plan WHERE plan.user_id IN" in session
    assert "\n" not in session


def test_email_is_searched_in_every_text_column_and_never_printed():
    statements = dict(email_statements(synthetic(), EMAIL))

    assert list(statements) == [
        "app_user (by lower(email))",
        "app_user (email in email)",
        "item (email in name)",
    ]
    by_email = sql(statements["app_user (by lower(email))"])
    assert by_email == (
        "SELECT count(*) AS count_1 FROM app_user WHERE lower(app_user.email) = :email"
    )
    search = sql(statements["item (email in name)"])
    assert "strpos(lower(CAST(item.name AS TEXT)), :email) > 0" in search
    for statement in statements.values():
        assert statement.compile().params["email"] == EMAIL.lower()
        assert EMAIL.lower() not in sql(statement)


def test_email_search_covers_json_array_and_enum_columns_of_the_real_schema():
    places = [place for place, _ in email_statements(Base.metadata, EMAIL)]
    assert "oauth_identity (email in provider, subject, email)" in places
    assert "notification (email in message_type, message, data)" in places  # data is JSONB
    assert any(p.startswith("training_plan (") and "skipped_muscle_group_ids" in p for p in places)


def test_real_schema_reaches_the_child_tables_custom_exercises_and_own_foods_only():
    paths = user_paths(Base.metadata)

    for child in (
        "session_exercise",
        "workout_log_exercise",
        "workout_set",
        "nutrition_log_food_item",
        "nutrition_log_custom_item",
        "meal_food_item",
        "plan_adjustment",
        "exercise_muscle_group",
        "food_item_allergen",
        "food_item_category",
    ):
        assert child in paths, child
    assert paths["exercise"] == (Edge("user_id", ROOT, "id"),)
    assert paths["food_item"] == (Edge("user_id", ROOT, "id"),)  # own foods (D29)
    assert all(e.parent != "refresh_token" for e in paths["refresh_token"])
    assert not REFERENCE_TABLES & set(paths)


# ---------------------------------------------------------------- MongoDB, photos, logs


class FakeCollection:
    def __init__(self, docs):
        self.docs = docs

    def count_documents(self, query):
        return sum(all(d.get(k) == v for k, v in query.items()) for d in self.docs)


class FakeMongo:
    def __init__(self, collections):
        self.collections = {n: FakeCollection(d) for n, d in collections.items()}

    def list_collection_names(self):
        return list(self.collections)

    def __getitem__(self, name):
        return self.collections[name]


def test_mongo_counts_the_user_in_every_collection_but_system_ones():
    db = FakeMongo(
        {
            "meal_recognitions": [{"userId": 1}, {"userId": 1}, {"userId": 2}],
            "other": [{"userId": 2}],
            "system.views": [{"userId": 1}],
        }
    )
    findings = mongo_findings(db, 1)

    assert [(f.place, f.count) for f in findings] == [("meal_recognitions", 2), ("other", 0)]
    assert findings[0].check == 'db.meal_recognitions.countDocuments({"userId": <user id>})'


def test_photos_report_the_folder_and_every_file_under_it(tmp_path: Path):
    folder = tmp_path / "meals" / "1"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.jpg").write_bytes(b"x")
    (folder / ".b.jpg.tmp").write_bytes(b"x")
    (folder / "sub" / "c.jpg").write_bytes(b"x")
    (tmp_path / "meals" / "2").mkdir()

    assert [f.count for f in photo_findings(tmp_path, 1)] == [1, 3]
    assert [f.count for f in photo_findings(tmp_path, 2)] == [1, 0]  # an empty folder is left
    assert [f.count for f in photo_findings(tmp_path, 3)] == [0, 0]


@pytest.mark.parametrize(
    ("line", "named"),
    [
        ('{"message": "Account 7 deleted"}', True),
        ("Deleted 3 photos of user 7", True),
        ("PUT /photos meals/7/abc.jpg", True),
        ('{"user_id": 7}', True),
        ("userId=7", True),
        ("Account 70 deleted", False),
        ('"GET /api/v1/foods HTTP/1.1" 200 17', False),
        ("user 17", False),
    ],
)
def test_user_id_pattern(line, named):
    assert bool(user_id_pattern(7).search(line)) is named


def test_logs_count_email_lines_as_left_and_user_id_lines_as_allowed(tmp_path: Path):
    log = tmp_path / "backend.log"
    log.write_text(
        '{"message": "Account 7 deleted"}\nmail to ann.smith@example.COM failed\nnothing here\n',
        encoding="utf-8",
    )
    email, user_id = log_findings(log, EMAIL, 7)

    assert (email.count, email.left) == (1, True)
    assert (user_id.count, user_id.allowed, user_id.left) == (1, True, False)


# ---------------------------------------------------------------- output and exit code


def test_output_lists_every_check_and_never_the_email():
    audit = Audit(
        7,
        (
            Finding("PostgreSQL", "plan (FK walk)", "SELECT 1", 0),
            Finding("PostgreSQL", "session (FK walk)", "SELECT 2", 3),
            Finding("log", "backend.log", "user id", 2, allowed=True),
        ),
    )
    out = format_audit(audit)

    assert "ok         0  plan (FK walk)\n             SELECT 1" in out
    assert "LEFT       3  session (FK walk)" in out
    assert "info       2  backend.log" in out
    assert "result: 1 place(s) still hold data of the user" in out
    assert not audit.clean


def test_main_exits_0_when_clean_and_1_when_something_is_left(tmp_path: Path, capsys):
    calls = []

    def fake(left: int):
        def audit(user_id, email, photo_dir, logs):
            calls.append((user_id, email, photo_dir, logs))
            return Audit(user_id, (Finding("MongoDB", "meal_recognitions", "q", left),))

        return audit

    argv = ["--user-id", "7", "--email", EMAIL, "--photo-dir", str(tmp_path)]
    assert main(argv, audit=fake(0)) == 0
    assert main(argv, audit=fake(2)) == 1
    assert calls[0] == (7, EMAIL, tmp_path, [])
    assert EMAIL.lower() not in capsys.readouterr().out.lower()


def test_main_passes_every_log_file(tmp_path: Path):
    a, b = tmp_path / "a.log", tmp_path / "b.log"
    a.write_text("", encoding="utf-8")
    b.write_text("", encoding="utf-8")
    seen = []

    def audit(user_id, email, photo_dir, logs):
        seen.extend(logs)
        return Audit(user_id, ())

    argv = ["--user-id", "7", "--email", EMAIL, "--photo-dir", str(tmp_path), "--log", str(a)]
    assert main([*argv, str(b)], audit=audit) == 0
    assert seen == [a, b]


@pytest.mark.parametrize(
    "argv",
    [
        ["--user-id", "0", "--email", EMAIL, "--photo-dir", "."],
        ["--user-id", "7", "--email", "not-an-email", "--photo-dir", "."],
        ["--user-id", "7", "--email", EMAIL, "--photo-dir", ".", "--log", "missing.log"],
    ],
)
def test_main_refuses_bad_arguments(argv):
    with pytest.raises(SystemExit) as raised:
        main(argv, audit=lambda *a: Audit(7, ()))
    assert raised.value.code == 2
