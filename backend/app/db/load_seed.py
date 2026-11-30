"""Load-test users (T-04, NFR-SCALE): `load-001@example.com` ... `load-NNN@example.com`.

Each account takes the next persona of demo_seed.PERSONAS (round robin), so profiles,
active plans and history look like the demo users. Each account also gets its own random
streams (the persona's slug becomes `load-NNN`), so no two accounts have identical rows.
The rows come from demo_seed.generate and are written by demo_seed.write. --weeks sets the
history of the personas that have one; newbie and fresh keep their short fixed history.

The default of 7 weeks keeps every active plan running at least 7 days after the seed date
(a 56-day plan that starts 48 days before it), so GET /sessions/next always has a session
within the next week. With 8 weeks the plan ends the day after the seed date, and once that
day's session is logged the API rightly answers 404. Seed on the day of the load run.

One bcrypt hash is computed and shared by every account: 500 hashes at cost 12 would
take minutes.

Idempotent by replacement: in one transaction every app_user whose email matches
`load-%@example.com` (case-insensitive) is deleted, which cascades to everything it owns,
and the requested accounts are created again. No other user is read, changed or deleted.
The reference seed must be loaded first.

Run from backend/:
    uv run python -m app.db.load_seed [--users N] [--weeks N] [--password PW]
                                      [--today YYYY-MM-DD]
"""

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, delete, func

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.demo_seed import (
    PERSONAS,
    TIMEZONE,
    DemoRows,
    DemoSeedError,
    Persona,
    _weeks,
    generate,
    library_exercise_ids,
    write,
)
from app.db.models import AppUser
from app.db.session import create_sync_engine

EMAIL = "load-{number:03d}@example.com"
EMAIL_PATTERN = "load-%@example.com"
DEFAULT_USERS = 500
MAX_USERS = 999  # three digits in the email
DEFAULT_WEEKS = 7  # active plans end 8 days after the seed date; see the docstring
MIN_PLAN_DAYS_LEFT = 7  # what the default guarantees (tests/db/test_load_seed.py)
DEFAULT_PASSWORD = "load12345"  # local load-test databases only


def email(number: int) -> str:
    return EMAIL.format(number=number)


def persona_for(number: int) -> Persona:
    """The demo persona of account `number` (1-based), with random streams of its own."""
    base = PERSONAS[(number - 1) % len(PERSONAS)]
    return replace(base, slug=f"load-{number:03d}")


def generate_user(number: int, today: date, weeks: int) -> DemoRows:
    """Every row of one load account, without ids; pure."""
    base = PERSONAS[(number - 1) % len(PERSONAS)]
    rows = generate(persona_for(number), today, weeks)
    rows.user |= {
        "email": email(number),
        "name": "Load",
        "surname": f"{base.slug.capitalize()} {number:03d}",
    }
    return rows


@dataclass(frozen=True)
class LoadSeedResult:
    deleted: int  # load accounts removed before the new ones were written
    user_ids: list[int]  # in the order load-001, load-002, ...
    counts: Counter[str]  # rows written per table, all accounts together


def seed(
    conn: Connection,
    users: int,
    today: date,
    weeks: int = DEFAULT_WEEKS,
    password: str = DEFAULT_PASSWORD,
    bcrypt_rounds: int | None = None,
) -> LoadSeedResult:
    """Replace every load account by `users` new ones inside the caller's transaction."""
    if not 1 <= users <= MAX_USERS:
        raise ValueError(f"users must be 1 to {MAX_USERS}")
    generated = [generate_user(n, today, weeks) for n in range(1, users + 1)]
    exercise_ids = library_exercise_ids(conn, set().union(*(g.exercise_names() for g in generated)))
    rounds = get_settings().bcrypt_rounds if bcrypt_rounds is None else bcrypt_rounds
    password_hash = hash_password(password, rounds)

    deleted = conn.execute(
        delete(AppUser).where(func.lower(AppUser.email).like(EMAIL_PATTERN))
    ).rowcount
    counts: Counter[str] = Counter()
    user_ids = []
    for rows in generated:
        user_ids.append(write(conn, rows, password_hash, exercise_ids))
        counts += rows.counts()
    return LoadSeedResult(deleted, user_ids, counts)


def _users(raw: str) -> int:
    value = int(raw)
    if not 1 <= value <= MAX_USERS:
        raise argparse.ArgumentTypeError(f"must be 1 to {MAX_USERS}")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create or recreate the load-test users.")
    parser.add_argument("--users", type=_users, default=DEFAULT_USERS, help="number of accounts")
    parser.add_argument("--weeks", type=_weeks, default=DEFAULT_WEEKS, help="weeks of history")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="shared password")
    parser.add_argument("--today", type=date.fromisoformat, help="YYYY-MM-DD, default today")
    args = parser.parse_args(argv)

    today = args.today or datetime.now(ZoneInfo(TIMEZONE)).date()
    engine = create_sync_engine()
    try:
        with engine.begin() as conn:
            result = seed(conn, args.users, today, args.weeks, args.password)
    except (DemoSeedError, ValueError) as error:
        print(f"load seed error: {error}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()

    print(
        f"today {today}: {len(result.user_ids)} accounts {email(1)} .. "
        f"{email(len(result.user_ids))} ({result.deleted} replaced), "
        f"password for every account: {args.password}"
    )
    for table, n in result.counts.items():
        print(f"  {table:<22} {n:>8}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
