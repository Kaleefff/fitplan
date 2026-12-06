"""Offline sync: push and pull (B-27; NFR-OFF, D10, D27; api-rules.md "Sync").

Items are applied in array order, each in its own transaction (one `SyncUnitOfWork`), so
a rejected item never undoes another. Inside an item's transaction the row of its
`client_uuid` is looked up and locked (a tombstone too), the outcome is decided by
api-rules.md "Sync" (a)-(g) in that order, and an applied change is written through the
entity service's store methods, the ones the online endpoints use, in the same
transaction. Synced workouts update personal records but never adapt the plan.

"Unchanged" compares the item's data with the live row after both are normalized as
stored (values rounded, items sorted), never raw JSON. Workout and nutrition logs are
append-only in sync (create and delete); body metrics can also be edited.

Pull reads DB-13's change feed (`SqlSyncStore.changes_since`) after the client's opaque
cursor; a cursor the server did not make is 422 `validation_error` at `query.cursor`.
"""

import logging
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

from sqlalchemy.exc import DataError

from app.core.errors import AppError, ErrorCode, data_error
from app.db.repositories.nutrition_logs import NutritionLogIn, NutritionLogView
from app.db.repositories.sync import (
    BODY_METRICS,
    NUTRITION_LOG,
    WORKOUT,
    InvalidCursorError,
    SyncChange,
    SyncCursor,
    SyncPage,
    SyncRowState,
    decode_cursor,
    encode_cursor,
)
from app.domain.rounding import round_half_up
from app.services.body_metrics import (
    BodyMetricsService,
    BodyMetricsStore,
    MetricsIn,
    MetricsView,
)
from app.services.nutrition_logs import NutritionLogService, NutritionLogStore
from app.services.workouts import (
    ClientUuidTakenError,
    WorkoutIn,
    WorkoutService,
    WorkoutStore,
    WorkoutView,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- stores


class SyncStore(Protocol):
    async def changes_since(
        self, user_id: int, cursor: SyncCursor | None, limit: int
    ) -> SyncPage: ...

    async def lookup(
        self, user_id: int, entity: str, client_uuid: uuid.UUID
    ) -> SyncRowState | None: ...


class SyncStores(Protocol):
    """The stores of one transaction, all on the same connection."""

    @property
    def sync(self) -> SyncStore: ...

    @property
    def workouts(self) -> WorkoutStore: ...

    @property
    def nutrition_logs(self) -> NutritionLogStore: ...

    @property
    def body_metrics(self) -> BodyMetricsStore: ...


SyncUnitOfWork = Callable[[], AbstractAsyncContextManager[SyncStores]]

# ---------------------------------------------------------------- data

Data = WorkoutIn | NutritionLogIn | MetricsIn


class PushStatus(StrEnum):
    APPLIED = "applied"
    UNCHANGED = "unchanged"
    CONFLICT = "conflict"
    REJECTED = "rejected"


@dataclass(frozen=True)
class PushItem:
    """One push item as the route parsed it. `data` is the entity's Input (None for a
    delete, or when it did not parse); `invalid` is the parse error of `data`, reported
    as outcome (g); `malformed` is an error of the item's shape (data with a delete, no
    data otherwise, another `data.client_uuid`), reported before any lookup
    (api-rules.md "Sync"). Error fields are relative to the item."""

    entity: str
    client_uuid: uuid.UUID
    deleted: bool
    base_updated_at: datetime | None
    data: Data | None
    invalid: AppError | None = None
    malformed: AppError | None = None


@dataclass(frozen=True)
class Tombstone:
    deleted_at: datetime


ServerCopy = WorkoutView | NutritionLogView | MetricsView | Tombstone
LiveView = WorkoutView | NutritionLogView | MetricsView


@dataclass(frozen=True)
class PushResult:
    client_uuid: uuid.UUID
    status: PushStatus
    updated_at: datetime | None = None  # applied and unchanged only
    server_copy: ServerCopy | None = None  # conflict only
    error: AppError | None = None  # rejected only


@dataclass(frozen=True)
class PulledPage:
    changes: tuple[SyncChange, ...]  # `data` is the GET view, None for a tombstone
    next_cursor: str  # opaque
    has_more: bool


# ---------------------------------------------------------------- errors


def item_error(field: str, code: str, message: str) -> AppError:
    """A 422 validation error; for a push item `field` is relative to the item."""
    return AppError(
        422,
        ErrorCode.VALIDATION_ERROR,
        "Request validation failed",
        [{"field": field, "code": code, "message": message}],
    )


def _relative(error: AppError) -> AppError:
    """The online endpoint's error with its `body.` fields made relative to the item
    (`body.exercises.0.exercise_id` -> `data.exercises.0.exercise_id`)."""

    def field(detail: dict[str, Any]) -> dict[str, Any]:
        at = detail.get("field")
        if isinstance(at, str) and (at == "body" or at.startswith("body.")):
            return {**detail, "field": "data" + at.removeprefix("body")}
        return detail

    return AppError(error.status_code, error.code, error.message, [field(d) for d in error.details])


# ---------------------------------------------------------------- unchanged


def _sets_key(sets) -> list[tuple]:
    return sorted(
        (s.set_number, s.reps, round_half_up(Decimal(s.weight), 2), s.completed, s.rpe)
        for s in sets
    )


def same_workout(live: WorkoutView, data: WorkoutIn) -> bool:
    """Equal as stored: weights to 2 places, exercises by sort order, sets by number.
    `session_exercise_id` counts only when the item sends it (the server fills in the
    planned exercise it matched by `exercise_id`)."""
    head = (data.training_session_id, data.log_date, data.rpe_rating)
    if head != (live.training_session_id, live.log_date, live.rpe_rating):
        return False
    sent = sorted(data.exercises, key=lambda e: (e.sort_order, e.exercise_id))
    stored = sorted(live.exercises, key=lambda e: (e.sort_order, e.exercise_id))
    if len(sent) != len(stored):
        return False
    return all(
        (a.exercise_id, a.sort_order, _sets_key(a.sets))
        == (b.exercise_id, b.sort_order, _sets_key(b.sets))
        and a.session_exercise_id in (None, b.session_exercise_id)
        for a, b in zip(sent, stored, strict=True)
    )


def _custom_key(items) -> list[tuple]:
    return sorted(
        (
            c.name,
            Decimal(-1) if c.grams is None else round_half_up(c.grams, 1),
            *(round_half_up(v, 2) for v in (c.kcal, c.protein, c.fat, c.carbs)),
        )
        for c in items
    )


def same_nutrition_log(live: NutritionLogView, data: NutritionLogIn) -> bool:
    """Equal as stored: grams to 0.1, one-off values to 2 places, items sorted."""

    def head(log: NutritionLogView | NutritionLogIn) -> tuple:
        return (
            log.log_date,
            log.meal_type,
            log.planned_meal_id,
            log.hunger_level_before,
            log.hunger_level_after,
        )

    def items(log: NutritionLogView | NutritionLogIn) -> list[tuple]:
        return sorted((i.food_item_id, round_half_up(i.grams, 1)) for i in log.items)

    return (
        head(live) == head(data)
        and items(live) == items(data)
        and _custom_key(live.custom_items) == _custom_key(data.custom_items)
    )


def _same(live: LiveView, data: Data) -> bool:
    if isinstance(live, WorkoutView) and isinstance(data, WorkoutIn):
        return same_workout(live, data)
    if isinstance(live, NutritionLogView) and isinstance(data, NutritionLogIn):
        return same_nutrition_log(live, data)
    if isinstance(live, MetricsView) and isinstance(data, MetricsIn):
        return live.same_values(data)
    return False


# ---------------------------------------------------------------- service


class SyncService:
    def __init__(
        self,
        unit_of_work: SyncUnitOfWork,
        workouts: WorkoutService,
        nutrition_logs: NutritionLogService,
        body_metrics: BodyMetricsService,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._workouts = workouts
        self._nutrition_logs = nutrition_logs
        self._body_metrics = body_metrics

    async def pull(self, user_id: int, cursor: str | None, limit: int) -> PulledPage:
        """At most `limit` changes after `cursor` (None: from the beginning, tombstones
        included). The store does not check `limit`; the route takes 1-100."""
        try:
            after = None if cursor is None else decode_cursor(cursor)
        except InvalidCursorError:
            raise item_error(
                "query.cursor", "invalid_value", "Not a cursor of this server"
            ) from None
        async with self._unit_of_work() as stores:
            page = await stores.sync.changes_since(user_id, after, limit)
        return PulledPage(page.changes, encode_cursor(page.next_cursor), page.has_more)

    async def push(
        self, user_id: int, items: Sequence[PushItem], timezone: str, now: datetime
    ) -> list[PushResult]:
        """One result per item, in order; each item in its own transaction."""
        return [await self._push_one(user_id, item, timezone, now) for item in items]

    async def _push_one(
        self, user_id: int, item: PushItem, timezone: str, now: datetime
    ) -> PushResult:
        if item.malformed is not None:
            return PushResult(item.client_uuid, PushStatus.REJECTED, error=item.malformed)
        try:
            return await self._in_transaction(user_id, item, timezone, now)
        except ClientUuidTakenError:
            # an online create of the same client_uuid committed between the lookup and
            # the insert; the failed insert ended the transaction, so decide again
            return await self._in_transaction(user_id, item, timezone, now)

    async def _in_transaction(
        self, user_id: int, item: PushItem, timezone: str, now: datetime
    ) -> PushResult:
        try:
            async with self._unit_of_work() as stores:
                return await self._apply(stores, user_id, item, timezone, now)
        except AppError as error:  # the transaction is rolled back: nothing of the item
            return PushResult(item.client_uuid, PushStatus.REJECTED, error=_relative(error))
        except DataError as exc:
            # a value PostgreSQL refuses after validation (SQLSTATE class 22) rejects only
            # this item; its transaction is rolled back (api-rules.md "Sync" (g)). The
            # driver message may hold the value, so the log has the SQLSTATE only.
            logger.warning(
                "Sync push: database refused a %s item (SQLSTATE %s)",
                item.entity,
                getattr(exc.orig, "sqlstate", None),
            )
            return PushResult(item.client_uuid, PushStatus.REJECTED, error=data_error())

    async def _apply(
        self, stores: SyncStores, user_id: int, item: PushItem, timezone: str, now: datetime
    ) -> PushResult:
        if item.entity == BODY_METRICS:
            # the user lock before the row lock, in the order of the online save and delete
            await stores.body_metrics.lock_user(user_id)
        row = await stores.sync.lookup(user_id, item.entity, item.client_uuid)  # FOR UPDATE

        # (a) deleted: a delete; otherwise base_updated_at null: a create, set: an edit
        if item.deleted:
            return await self._delete(stores, user_id, item, row)
        live = None
        if row is not None and row.deleted_at is None:
            live = await self._live_view(stores, user_id, item, row)
        # (b) the data equals the live row
        if live is not None and item.data is not None and _same(live, item.data):
            return self._unchanged(item, row)
        # (d) a deleted item stays deleted
        if row is not None and row.deleted_at is not None:
            return self._conflict(item, Tombstone(row.deleted_at))
        if item.entity == BODY_METRICS:
            return await self._write_body_metrics(stores, user_id, item, row, live, timezone, now)
        # (c) workout and nutrition logs: a create of a known client_uuid, other data
        if live is not None and item.base_updated_at is None:
            return self._conflict(item, live)
        if item.base_updated_at is not None:  # append_only (api-rules.md "Sync")
            error = item_error(
                "base_updated_at",
                "append_only",
                "Workout and nutrition logs are append-only in sync: send a delete and a create",
            )
            return PushResult(item.client_uuid, PushStatus.REJECTED, error=error)
        if item.invalid is not None:  # (g)
            return PushResult(item.client_uuid, PushStatus.REJECTED, error=item.invalid)
        return await self._create_log(stores, user_id, item, timezone, now)

    async def _delete(
        self, stores: SyncStores, user_id: int, item: PushItem, row: SyncRowState | None
    ) -> PushResult:
        # (b) a delete of an unknown client_uuid or of a tombstone
        if row is None or row.deleted_at is not None:
            return self._unchanged(item, row)
        # (e) a delete of a live row needs its current updated_at
        if item.base_updated_at != row.updated_at:
            return self._conflict(item, await self._live_view(stores, user_id, item, row))
        if item.entity == WORKOUT:
            await self._workouts.delete_in(stores.workouts, user_id, row.id)
        elif item.entity == NUTRITION_LOG:
            await self._nutrition_logs.delete_in(stores.nutrition_logs, user_id, row.id)
        else:
            await self._body_metrics.delete_in(stores.body_metrics, user_id, row.id)
        return await self._applied(stores, user_id, item)

    async def _create_log(
        self, stores: SyncStores, user_id: int, item: PushItem, timezone: str, now: datetime
    ) -> PushResult:
        """(c) a workout or nutrition log create of an unknown client_uuid."""
        data = replace(item.data, client_uuid=item.client_uuid)
        stored: WorkoutView | NutritionLogView
        if isinstance(data, WorkoutIn):
            result = await self._workouts.create_synced(
                stores.workouts, user_id, timezone, data, now
            )
            stored = result.workout
        elif isinstance(data, NutritionLogIn):
            stored = await self._nutrition_logs.create_in(
                stores.nutrition_logs, user_id, data, timezone, now
            )
        else:
            raise RuntimeError("a log item without workout or nutrition log data")
        if not _same(stored, data):
            # an online create of the same client_uuid committed after the lookup and the
            # service answered with that row (its replay): the server copy wins
            return self._conflict(item, stored)
        return await self._applied(stores, user_id, item)

    async def _write_body_metrics(
        self,
        stores: SyncStores,
        user_id: int,
        item: PushItem,
        row: SyncRowState | None,
        live: LiveView | None,
        timezone: str,
        now: datetime,
    ) -> PushResult:
        """A body-metrics create or edit; the row is live (`live` its view) or unknown."""
        if row is not None and live is not None:
            if item.base_updated_at is None:  # (c) a create of a known client_uuid
                return self._conflict(item, live)
            if item.base_updated_at != row.updated_at:  # (e)
                return self._conflict(item, live)
        # an edit of an unknown client_uuid is a create (api-rules.md "Sync")
        if item.invalid is not None:  # (g)
            return PushResult(item.client_uuid, PushStatus.REJECTED, error=item.invalid)
        if not isinstance(item.data, MetricsIn):
            raise RuntimeError("a body-metrics item without metrics data")
        # (f) one live row per day; also for an edit that moves the row (api-rules.md
        # "Sync")
        day = await stores.body_metrics.live_on(user_id, item.data.measured_on)
        if day is not None and (live is None or day.id != live.id):
            return self._conflict(item, day)
        await self._body_metrics.write_in(
            stores.body_metrics,
            user_id,
            item.data,
            item.client_uuid,
            None if live is None else live.id,
            timezone,
            now,
        )
        return await self._applied(stores, user_id, item)

    # ------------------------------------------------------------ helpers

    async def _live_view(
        self, stores: SyncStores, user_id: int, item: PushItem, row: SyncRowState
    ) -> LiveView:
        """The GET view of a live row, the server copy of a conflict."""
        if item.entity == WORKOUT:
            view = await stores.workouts.find_by_client_uuid(user_id, item.client_uuid)
        elif item.entity == NUTRITION_LOG:
            view = await stores.nutrition_logs.get(user_id, row.id)
        else:
            view = await stores.body_metrics.get(user_id, row.id)
        if view is None:
            raise RuntimeError("a live row of the lookup, locked in this transaction, is gone")
        return view

    async def _applied(self, stores: SyncStores, user_id: int, item: PushItem) -> PushResult:
        """The row's updated_at after the write, read in the same transaction."""
        row = await stores.sync.lookup(user_id, item.entity, item.client_uuid)
        if row is None:
            raise RuntimeError("the row written in this transaction is gone")
        return PushResult(item.client_uuid, PushStatus.APPLIED, updated_at=row.updated_at)

    @staticmethod
    def _unchanged(item: PushItem, row: SyncRowState | None) -> PushResult:
        updated_at = None if row is None else row.updated_at
        return PushResult(item.client_uuid, PushStatus.UNCHANGED, updated_at=updated_at)

    @staticmethod
    def _conflict(item: PushItem, server_copy: ServerCopy) -> PushResult:
        return PushResult(item.client_uuid, PushStatus.CONFLICT, server_copy=server_copy)
