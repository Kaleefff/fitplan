"""GDPR deletion audit (T-08, FR-U5): what is left of one user. Read-only.

    uv run python -m app.db.deletion_audit --user-id N --email X [--photo-dir P] [--log FILE ...]

One finding per place, each with the exact check and its count:
- PostgreSQL, FK walk: every table from which an FK path leads to the user's `app_user`
  row, walked over `Base.metadata`, so child tables without a `user_id` column
  (`session_exercise`, `workout_set`, `nutrition_log_food_item`, ...) are counted through
  their parents. A row counts when any of its FKs points at a counted parent row:
  ownership (`training_session` -> `training_plan`) and reference (`session_exercise` -> a
  custom exercise) alike. Library exercises (`exercise.user_id IS NULL`) and database
  foods (`food_item.user_id IS NULL`, D29) are not counted; own foods, their allergen and
  category links and one-off log items are.
- PostgreSQL, email: `app_user` by `lower(email)`, and the email in every text, enum,
  JSON and array column of every table, so a copy such as `oauth_identity.email` is found.
- MongoDB: documents with `userId` = the id, in every collection of the app database.
- Photos: `PHOTO_DIR/meals/<id>/` and the files under it.
- Log files (optional): lines with the email (must be none) and lines naming the user id
  (pseudonymous: listed, never a failure).

Before the deletion the counts are above 0; after it every count is 0 and the exit code
is 0 (1 when something is left, 2 on a usage error). PostgreSQL is read in a READ ONLY
transaction, MongoDB only counted, the photo folder only listed: nothing is changed. The
email is a bound parameter and is never printed, so the output can go into
`docs/gdpr_deletion_audit.md` as it is.
"""

import argparse
import os
import re
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import (
    ARRAY,
    JSON,
    BindParameter,
    ColumnElement,
    Connection,
    Engine,
    MetaData,
    Select,
    String,
    Table,
    Text,
    bindparam,
    cast,
    func,
    literal_column,
    or_,
    select,
    text,
)
from sqlalchemy.dialects.postgresql.base import PGDialect

from app.db import models  # noqa: F401  (registers every table on Base.metadata)
from app.db.base import Base
from app.db.photo_cleanup import MEALS_SUBDIR

ROOT = "app_user"
# Tables that hold no user data: no FK path leads from them to app_user. The coverage test
# (tests/db/test_account_deletion.py) fails for a new table that is neither reachable from
# app_user nor listed here, so every new table is classified on purpose.
# food_item and its links left this list with own foods (DB-18, D29): they are reached
# through food_item.user_id, as exercise is (D26).
REFERENCE_TABLES = frozenset(
    {
        "allergen",
        "food_category",
        "injury_type",
        "muscle_group",
    }
)
# printed SQL: PostgreSQL without a driver's bind casts, named parameters (:user_id,
# :email), never their values
_DIALECT = PGDialect(paramstyle="named")


# ---------------------------------------------------------------- findings


@dataclass(frozen=True)
class Finding:
    store: str  # PostgreSQL, MongoDB, photos or log
    place: str
    check: str  # the exact query or check
    count: int
    allowed: bool = False  # listed but never a failure (a user id in a log)

    @property
    def left(self) -> bool:
        return self.count > 0 and not self.allowed


@dataclass(frozen=True)
class Audit:
    user_id: int
    findings: tuple[Finding, ...]

    @property
    def clean(self) -> bool:
        return not any(f.left for f in self.findings)


# ---------------------------------------------------------------- FK walk


@dataclass(frozen=True, order=True)
class Edge:
    column: str  # the FK column of the child table
    parent: str
    parent_column: str


def user_paths(metadata: MetaData, root: str = ROOT) -> dict[str, tuple[Edge, ...]]:
    """Every table an FK path leads from to `root`, with its FKs to such tables.

    In the order of `metadata.sorted_tables` (parents first); `root` maps to (). A
    self-reference (`refresh_token.replaced_by_id`) is left out: its rows are reached
    through their other FKs.
    """
    reachable = {root}
    grown = True
    while grown:
        grown = False
        for table in metadata.sorted_tables:
            if table.name not in reachable and any(
                fk.column.table.name in reachable
                for fk in table.foreign_keys
                if fk.column.table is not table
            ):
                reachable.add(table.name)
                grown = True
    paths: dict[str, tuple[Edge, ...]] = {}
    for table in metadata.sorted_tables:
        if table.name not in reachable:
            continue
        edges = (
            ()
            if table.name == root
            else tuple(
                sorted(
                    Edge(fk.parent.name, fk.column.table.name, fk.column.name)
                    for fk in table.foreign_keys
                    if fk.column.table.name in reachable and fk.column.table is not table
                )
            )
        )
        paths[table.name] = edges
    return paths


def user_conditions(
    metadata: MetaData, paths: dict[str, tuple[Edge, ...]], user_id: BindParameter[int]
) -> dict[str, ColumnElement[bool]]:
    """Per reachable table, the WHERE clause of the rows that lead to the user.

    The root matches its primary key; any other table matches when one of its FK columns
    is IN the matching rows of that parent. An edge back into a table still being built
    (a cycle) is skipped; the other edges reach those rows.
    """
    conditions: dict[str, ColumnElement[bool]] = {}
    building: set[str] = set()

    def condition(name: str) -> ColumnElement[bool]:
        if name in conditions:
            return conditions[name]
        table = metadata.tables[name]
        if not paths[name]:
            (key,) = table.primary_key.columns
            result: ColumnElement[bool] = key == user_id
        else:
            building.add(name)
            parts = [
                table.c[edge.column].in_(
                    select(metadata.tables[edge.parent].c[edge.parent_column]).where(
                        condition(edge.parent)
                    )
                )
                for edge in paths[name]
                if edge.parent not in building
            ]
            building.discard(name)
            result = or_(*parts)
        conditions[name] = result
        return result

    for name in paths:
        condition(name)
    return conditions


def sql(statement: Select[Any]) -> str:
    """The statement as PostgreSQL SQL on one line, with named parameters."""
    return " ".join(str(statement.compile(dialect=_DIALECT)).split())


def walk_findings(connection: Connection, user_id: int, metadata: MetaData) -> list[Finding]:
    """One count per table reachable from app_user (portable SQL: tests run it on SQLite)."""
    param = bindparam("user_id", value=user_id)
    paths = user_paths(metadata)
    findings = []
    for name, condition in user_conditions(metadata, paths, param).items():
        statement = select(func.count()).select_from(metadata.tables[name]).where(condition)
        count = connection.execute(statement).scalar_one()
        label = "by id" if name == ROOT else "FK walk"
        findings.append(Finding("PostgreSQL", f"{name} ({label})", sql(statement), count))
    return findings


# ---------------------------------------------------------------- email


def searchable_columns(table: Table) -> list[str]:
    """Text, enum, JSON and array columns: anywhere an email could be copied to."""
    return [c.name for c in table.columns if isinstance(c.type, (String, Text, JSON, ARRAY))]


def email_statements(metadata: MetaData, email: str) -> list[tuple[str, Select[Any]]]:
    """app_user by lower(email), then every table with a searchable column (PostgreSQL)."""
    param = bindparam("email", value=email.strip().lower())
    root = metadata.tables[ROOT]
    statements = [
        (
            f"{ROOT} (by lower(email))",
            select(func.count()).select_from(root).where(func.lower(root.c.email) == param),
        )
    ]
    for table in metadata.sorted_tables:
        columns = searchable_columns(table)
        if not columns:
            continue
        found = or_(
            *(
                func.strpos(func.lower(cast(table.c[name], Text)), param) > literal_column("0")
                for name in columns
            )
        )
        statements.append(
            (
                f"{table.name} (email in {', '.join(columns)})",
                select(func.count()).select_from(table).where(found),
            )
        )
    return statements


def email_findings(connection: Connection, email: str, metadata: MetaData) -> list[Finding]:
    return [
        Finding("PostgreSQL", place, sql(statement), connection.execute(statement).scalar_one())
        for place, statement in email_statements(metadata, email)
    ]


# ---------------------------------------------------------------- MongoDB, photos, logs


class MongoDatabase(Protocol):
    """The part of pymongo.database.Database the audit uses."""

    def list_collection_names(self) -> list[str]: ...

    def __getitem__(self, name: str) -> Any: ...


def mongo_findings(db: MongoDatabase, user_id: int) -> list[Finding]:
    """Documents of the user in every collection of the app database (system.* left out)."""
    findings = []
    for name in sorted(n for n in db.list_collection_names() if not n.startswith("system.")):
        query = {"userId": user_id}
        count = db[name].count_documents(query)
        check = f'db.{name}.countDocuments({{"userId": <user id>}})'
        findings.append(Finding("MongoDB", name, check, count))
    return findings


def photo_findings(photo_dir: Path, user_id: int) -> list[Finding]:
    folder = photo_dir / MEALS_SUBDIR / str(user_id)
    exists = folder.is_dir() or folder.is_symlink()
    files = (
        sum(len(names) for _, _, names in os.walk(folder))
        if folder.is_dir() and not folder.is_symlink()
        else 0
    )
    relative = f"PHOTO_DIR/{MEALS_SUBDIR}/<user id>/"
    return [
        Finding("photos", "user folder", f"exists: {relative}", int(exists)),
        Finding("photos", "files", f"files under {relative} (recursive)", files),
    ]


def user_id_pattern(user_id: int) -> re.Pattern[str]:
    """How the app writes a user id into a log line: `Account 7`, `user 7`, `meals/7/`,
    `user_id: 7`, `userId=7`. A bare number is not matched (a status code, a count)."""
    n = str(user_id)
    return re.compile(
        rf"\b(?:account|user)\s+{n}\b|meals/{n}/|\buser_?id\W{{1,3}}{n}\b", re.IGNORECASE
    )


def log_findings(path: Path, email: str, user_id: int) -> list[Finding]:
    email_lines = id_lines = 0
    wanted = email.strip().lower()
    pattern = user_id_pattern(user_id)
    with path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            email_lines += wanted in line.lower()
            id_lines += bool(pattern.search(line))
    return [
        Finding("log", path.name, "lines containing the email (case-insensitive)", email_lines),
        Finding(
            "log",
            path.name,
            f"lines naming the user id ({pattern.pattern}); pseudonymous, allowed",
            id_lines,
            allowed=True,
        ),
    ]


# ---------------------------------------------------------------- the audit


def audit_user(
    user_id: int,
    email: str,
    photo_dir: Path,
    log_files: Iterable[Path] = (),
    *,
    engine: Engine | None = None,
    mongo_db: MongoDatabase | None = None,
    metadata: MetaData = Base.metadata,
) -> Audit:
    """Every place of the user, read-only. Without `engine` or `mongo_db` the audit
    connects with the backend settings (and closes what it opened)."""
    findings: list[Finding] = []
    own_engine = engine is None
    engine = engine or _engine()
    try:
        with engine.connect() as connection:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            findings += walk_findings(connection, user_id, metadata)
            findings += email_findings(connection, email, metadata)
            connection.rollback()
    finally:
        if own_engine:
            engine.dispose()

    client = None
    if mongo_db is None:
        client, mongo_db = _mongo()
    try:
        findings += mongo_findings(mongo_db, user_id)
    finally:
        if client is not None:
            client.close()

    findings += photo_findings(photo_dir, user_id)
    for path in log_files:
        findings += log_findings(path, email, user_id)
    return Audit(user_id, tuple(findings))


def _engine() -> Engine:
    from app.db.session import create_sync_engine

    return create_sync_engine()


def _mongo() -> tuple[Any, MongoDatabase]:
    from pymongo import MongoClient

    from app.core.config import get_settings

    settings = get_settings()
    client: Any = MongoClient(**settings.mongo_client_kwargs(), serverSelectionTimeoutMS=5000)
    return client, client[settings.mongo_db]


def format_audit(audit: Audit) -> str:
    """Every finding with its status, count and check; never the email."""
    lines = [f"T-08 deletion audit of user {audit.user_id} (email given as <email>), read-only"]
    store = None
    for f in audit.findings:
        if f.store != store:
            store = f.store
            lines.append(f"\n== {store} ==")
        status = "LEFT" if f.left else ("info" if f.count else "ok")
        lines.append(f"{status:<5} {f.count:>6}  {f.place}")
        lines.append(f"             {f.check}")
    left = [f for f in audit.findings if f.left]
    lines.append(
        "\nresult: nothing left of the user"
        if not left
        else f"\nresult: {len(left)} place(s) still hold data of the user"
    )
    return "\n".join(lines)


# ---------------------------------------------------------------- command line


def main(argv: Sequence[str] | None = None, audit: Callable[..., Audit] = audit_user) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--user-id", type=int, required=True)
    parser.add_argument("--email", required=True, help="never printed")
    parser.add_argument("--photo-dir", type=Path, help="default: PHOTO_DIR of the backend")
    parser.add_argument(
        "--log", type=Path, action="extend", nargs="+", default=[], help="log files to scan"
    )
    args = parser.parse_args(argv)
    if args.user_id < 1:
        parser.error("--user-id must be at least 1")
    if "@" not in args.email:
        parser.error("--email must be an email address")
    photo_dir = args.photo_dir
    if photo_dir is None:
        from app.core.config import get_settings

        photo_dir = get_settings().photo_dir
    if photo_dir is None:
        parser.error("--photo-dir is required when PHOTO_DIR is not set")
    missing = [str(p) for p in args.log if not p.is_file()]
    if missing:
        parser.error(f"log file(s) not found: {', '.join(missing)}")

    result = audit(args.user_id, args.email, photo_dir, args.log)
    print(format_audit(result))
    return 0 if result.clean else 1


if __name__ == "__main__":
    sys.exit(main())
