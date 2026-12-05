"""In-memory stand-ins for the repositories of `app/db/repositories/`."""

import dataclasses
import uuid
from datetime import date, datetime

from app.db.repositories.users import EmailTakenError, UserRecord
from app.services.nutrition import ProfileRecord
from app.services.repositories import Repositories
from app.services.tokens import RefreshTokenRecord


class InMemoryRefreshTokenRepository:
    def __init__(self) -> None:
        self.rows: dict[int, RefreshTokenRecord] = {}
        self.replace_conflict = False  # simulates a concurrent refresh that won the race

    async def add(
        self,
        *,
        user_id: int,
        family_id: uuid.UUID,
        token_hash: str,
        issued_at: datetime,
        expires_at: datetime,
    ) -> RefreshTokenRecord:
        record = RefreshTokenRecord(
            id=len(self.rows) + 1,
            user_id=user_id,
            family_id=family_id,
            token_hash=token_hash,
            issued_at=issued_at,
            expires_at=expires_at,
            revoked_at=None,
            replaced_by_id=None,
        )
        self.rows[record.id] = record
        return record

    async def get_by_hash(self, token_hash: str) -> RefreshTokenRecord | None:
        return next((row for row in self.rows.values() if row.token_hash == token_hash), None)

    async def replace(self, token_id: int, *, replaced_by_id: int, revoked_at: datetime) -> bool:
        row = self.rows[token_id]
        if self.replace_conflict or row.revoked_at is not None:
            return False
        self.rows[token_id] = dataclasses.replace(
            row, revoked_at=revoked_at, replaced_by_id=replaced_by_id
        )
        return True

    async def revoke_family(self, family_id: uuid.UUID, revoked_at: datetime) -> None:
        self._revoke(lambda row: row.family_id == family_id, revoked_at)

    async def revoke_user(self, user_id: int, revoked_at: datetime) -> None:
        self._revoke(lambda row: row.user_id == user_id, revoked_at)

    def _revoke(self, match, revoked_at: datetime) -> None:
        for row_id, row in self.rows.items():
            if match(row) and row.revoked_at is None:
                self.rows[row_id] = dataclasses.replace(row, revoked_at=revoked_at)

    def live(self) -> list[RefreshTokenRecord]:
        return [row for row in self.rows.values() if row.revoked_at is None]


class InMemoryProfileReader:
    def __init__(self, profiles: dict[int, ProfileRecord] | None = None) -> None:
        self.profiles = profiles or {}

    async def get_profile(self, user_id: int) -> ProfileRecord | None:
        return self.profiles.get(user_id)


class InMemoryUserRepository:
    def __init__(self) -> None:
        self.rows: dict[int, UserRecord] = {}
        # every INSERT (add) and email UPDATE (set_email) tried, rejected ones included
        self.email_writes: list[tuple[str, str]] = []

    async def add(
        self, *, email: str, password_hash: str | None, name: str, surname: str
    ) -> UserRecord:
        self.email_writes.append(("add", email))
        if any(row.email.lower() == email.lower() for row in self.rows.values()):
            raise EmailTakenError
        record = UserRecord(
            id=len(self.rows) + 1,
            email=email,
            password_hash=password_hash,
            name=name,
            surname=surname,
            timezone="Europe/Warsaw",
            registration_date=date(2026, 10, 25),
        )
        self.rows[record.id] = record
        return record

    async def get_by_email(self, email: str) -> UserRecord | None:
        return next((row for row in self.rows.values() if row.email.lower() == email.lower()), None)

    async def get_by_id(self, user_id: int) -> UserRecord | None:
        return self.rows.get(user_id)

    async def update(self, user_id: int, **fields: str) -> UserRecord | None:
        if user_id not in self.rows:
            return None
        self.rows[user_id] = dataclasses.replace(self.rows[user_id], **fields)
        return self.rows[user_id]

    async def set_email(self, user_id: int, email: str) -> None:
        self.email_writes.append(("set_email", email))
        if any(
            row.email.lower() == email.lower() and row.id != user_id for row in self.rows.values()
        ):
            raise EmailTakenError
        self.rows[user_id] = dataclasses.replace(self.rows[user_id], email=email)

    async def set_password(self, user_id: int, password_hash: str) -> None:
        self.rows[user_id] = dataclasses.replace(self.rows[user_id], password_hash=password_hash)

    async def delete(self, user_id: int) -> None:
        self.rows.pop(user_id, None)


class InMemoryPasswordResetRepository:
    """Tokens only; the password change and session revocation are tested on PostgreSQL."""

    def __init__(self) -> None:
        self.tokens: dict[str, list] = {}  # hash -> [user_id, expires_at, used]

    async def add(self, user_id: int, token_hash: str, expires_at: datetime) -> None:
        self.tokens[token_hash] = [user_id, expires_at, False]

    async def is_live(self, token_hash: str, now: datetime) -> bool:
        token = self.tokens.get(token_hash)
        return token is not None and not token[2] and token[1] > now

    async def reset(self, token_hash: str, now: datetime, password_hash: str) -> int | None:
        token = self.tokens.get(token_hash)
        if token is None or token[2] or token[1] <= now:
            return None
        token[2] = True
        return token[0]


class InMemoryRecognitionBuffer:
    """`purge_user` of the MongoDB buffer (DB-07); `fail` simulates MongoDB being down."""

    def __init__(self, fail: bool = False) -> None:
        self.purged: list[int] = []
        self.fail = fail

    async def purge_user(self, user_id: int) -> int:
        if self.fail:
            raise ConnectionError("MongoDB is down")
        self.purged.append(user_id)
        return 0


def _no_workout_store():
    raise AssertionError("this store needs PostgreSQL: see tests/db/")


def fake_repositories(**overrides: object) -> Repositories:
    values = {
        "users": InMemoryUserRepository(),
        "reports": _no_workout_store,
        "refresh_tokens": InMemoryRefreshTokenRepository(),
        "profiles": InMemoryProfileReader(),
        "recognition": _no_workout_store,
        "workouts": _no_workout_store,
        "training_plans": _no_workout_store,
        "profile_data": _no_workout_store,
        "password_resets": InMemoryPasswordResetRepository(),
        "body_metrics": _no_workout_store,
        "schedule": _no_workout_store,
        "diet_plans": _no_workout_store,
        "analytics": _no_workout_store,
        "library": _no_workout_store,
        "nutrition_logs": _no_workout_store,
        "custom_exercises": _no_workout_store,
        "custom_foods": _no_workout_store,
        "sync": _no_workout_store,
        **overrides,
    }
    return Repositories(**values)
