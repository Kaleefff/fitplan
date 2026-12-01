"""Nutrition logs and the daily summary (DB-09; FR-A3, FR-R2 data; api-rules.md "Logs").

Macros come from the food database: grams to 0.1, each item's kcal and macros half up
to 2 places, the log's totals the sum of the rounded items. A log item is a database food
or one of the user's own foods (D29); the foods are locked FOR KEY SHARE while the log is
written, so deleting an own food waits and then sees the new log (custom_foods.py).
One `SqlNutritionLogStore` lives in one transaction (`SqlNutritionLogUnitOfWork`). Every
query filters by the user; deleted logs are never returned.

One-off items (FR-P14, algorithms.md 13.5, D29) are products logged without a food: a
name, optional grams, and the kcal and macros of the eaten amount, kept as entered
(values half up to 2 places, grams to 0.1). A log has food items, one-off items or both,
at least one item in total, and at most 20 one-off items. Its totals are the rounded food
items plus the one-off items; the 9999.99 limit applies to that sum.
"""

import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import MealType as DbMealType
from app.db.enums import PlanStatus
from app.db.models import (
    DietPlan,
    FoodItem,
    Meal,
    NutritionLog,
    NutritionLogCustomItem,
    NutritionLogFoodItem,
)
from app.db.repositories.library import food_visible_to
from app.domain.constants import MealType
from app.domain.rounding import round_half_up

CLIENT_UUID_CONSTRAINT = "nutrition_log_user_id_client_uuid_key"
MAX_LOG_TOTAL = Decimal("9999.99")  # nutrition_log.actual_* are NUMERIC(6, 2)
MAX_CUSTOM_ITEMS = 20  # one-off items per log (algorithms.md 0)
PATCH_FIELDS = frozenset(
    {"log_date", "meal_type", "planned_meal_id", "hunger_level_before", "hunger_level_after"}
)


# ---------------------------------------------------------------- errors


class ClientUuidDeletedError(Exception):
    """The client_uuid belongs to a deleted log of this user (409)."""


class ItemError(Exception):
    """An item of the request is invalid; `index` is its position in `items`."""

    def __init__(self, index: int) -> None:
        super().__init__(index)
        self.index = index


class DuplicateFoodError(ItemError):
    """The food of items[index] is already in the log (422 `duplicate`)."""


class UnknownFoodError(ItemError):
    """items[index] names a food that does not exist or is inactive."""


class ZeroGramsError(ItemError):
    """items[index] has grams that round to 0.0."""


class CustomItemError(Exception):
    """A one-off item of the request is invalid; `index` is its position in
    `custom_items`."""

    def __init__(self, index: int) -> None:
        super().__init__(index)
        self.index = index


class CustomItemZeroGramsError(CustomItemError):
    """custom_items[index] has grams that round to 0.0."""


class TooManyCustomItemsError(Exception):
    """More than 20 one-off items (algorithms.md 0)."""


class EmptyLogError(Exception):
    """The log would have no food item and no one-off item (algorithms.md 13.5)."""


class LogTooLargeError(Exception):
    """The log is above 9999.99 kcal, or a macro total above 9999.99 g (422 `too_large`)."""


class UnknownPlannedMealError(Exception):
    """planned_meal_id is not a meal of one of the user's diet plans."""


# ---------------------------------------------------------------- data


@dataclass(frozen=True)
class ItemIn:
    food_item_id: int
    grams: Decimal


@dataclass(frozen=True)
class CustomItemIn:
    """A one-off item: the values of the eaten amount, as entered (13.5)."""

    name: str
    grams: Decimal | None
    kcal: Decimal
    protein: Decimal
    fat: Decimal
    carbs: Decimal


@dataclass(frozen=True)
class NutritionLogIn:
    client_uuid: uuid.UUID | None
    log_date: date
    meal_type: MealType
    planned_meal_id: int | None
    hunger_level_before: int | None
    hunger_level_after: int | None
    items: tuple[ItemIn, ...]
    # set by a confirmed recognition (DB-08); the two ai_ fields are null together
    meal_photo_url: str | None = None
    ai_confidence: Decimal | None = None
    ai_was_edited: bool | None = None
    custom_items: tuple[CustomItemIn, ...] = ()

    def __post_init__(self) -> None:
        if (self.ai_confidence is None) != (self.ai_was_edited is None):
            raise ValueError("ai_confidence and ai_was_edited are both set or both None")


@dataclass(frozen=True)
class Macros:
    kcal: Decimal
    protein: Decimal
    fat: Decimal
    carbs: Decimal

    def __add__(self, other: "Macros") -> "Macros":
        return Macros(
            self.kcal + other.kcal,
            self.protein + other.protein,
            self.fat + other.fat,
            self.carbs + other.carbs,
        )

    def __sub__(self, other: "Macros") -> "Macros":
        return Macros(
            self.kcal - other.kcal,
            self.protein - other.protein,
            self.fat - other.fat,
            self.carbs - other.carbs,
        )


ZERO = Macros(Decimal(0), Decimal(0), Decimal(0), Decimal(0))


@dataclass(frozen=True)
class LogItemView:
    food_item_id: int
    name: str
    grams: Decimal


@dataclass(frozen=True)
class CustomItemView:
    id: int
    name: str
    grams: Decimal | None
    kcal: Decimal
    protein: Decimal
    fat: Decimal
    carbs: Decimal

    @property
    def macros(self) -> "Macros":
        return Macros(self.kcal, self.protein, self.fat, self.carbs)


@dataclass(frozen=True)
class NutritionLogView:
    id: int
    user_id: int
    client_uuid: uuid.UUID
    log_date: date
    meal_type: MealType
    planned_meal_id: int | None
    meal_photo_url: str | None
    ai_confidence: Decimal | None
    ai_was_edited: bool | None
    actual_cals: Decimal
    actual_protein: Decimal
    actual_fat: Decimal
    actual_carbs: Decimal
    hunger_level_before: int | None
    hunger_level_after: int | None
    logged_at: datetime
    items: tuple[LogItemView, ...]
    custom_items: tuple[CustomItemView, ...] = ()  # ordered by id

    @property
    def totals(self) -> Macros:
        return Macros(self.actual_cals, self.actual_protein, self.actual_fat, self.actual_carbs)


@dataclass(frozen=True)
class DailySummaryView:
    date: date
    targets: Macros | None  # of the active diet plan
    totals: Macros
    remaining: Macros | None  # targets - totals, may be negative
    avg_hunger_before: Decimal | None  # empty values ignored, not rounded
    avg_hunger_after: Decimal | None
    logs: tuple[NutritionLogView, ...]


def item_macros(food: FoodItem, grams: Decimal) -> Macros:
    """`grams` already at 0.1 g; each value half up to 2 places."""

    def part(per_100g: Decimal) -> Decimal:
        return round_half_up(grams * per_100g / 100, 2)

    return Macros(
        part(food.cals_per_100g),
        part(food.protein_per_100g),
        part(food.fat_per_100g),
        part(food.carbs_per_100g),
    )


# ---------------------------------------------------------------- store


class SqlNutritionLogStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, user_id: int, log: NutritionLogIn) -> NutritionLogView:
        """A repeated client_uuid returns the first log; nothing is stored twice."""
        if log.client_uuid is not None:
            existing = await self._by_client_uuid(user_id, log.client_uuid)
            if existing is not None:
                return await self._replay(existing)
        if not log.items and not log.custom_items:
            raise EmptyLogError
        grams, food_totals = await self._priced(user_id, log.items)
        custom, custom_totals = _custom_priced(log.custom_items)
        totals = _checked(food_totals + custom_totals)
        await self._check_planned_meal(user_id, log.planned_meal_id)
        row = NutritionLog(
            user_id=user_id,
            log_date=log.log_date,
            meal_type=DbMealType(log.meal_type.value),
            planned_meal_id=log.planned_meal_id,
            meal_photo_url=log.meal_photo_url,
            ai_confidence=log.ai_confidence,
            ai_was_edited=log.ai_was_edited,
            hunger_level_before=log.hunger_level_before,
            hunger_level_after=log.hunger_level_after,
        )
        _set_totals(row, totals)
        if log.client_uuid is not None:
            row.client_uuid = log.client_uuid
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError as exc:
            if getattr(exc.orig.diag, "constraint_name", None) != CLIENT_UUID_CONSTRAINT:
                raise
            # a concurrent create with the same client_uuid committed first
            return await self._replay(await self._by_client_uuid(user_id, log.client_uuid))
        await self._insert_items(row.id, grams)
        await self._insert_custom_items(row.id, custom)
        return await self.get(user_id, row.id)

    async def get(self, user_id: int, log_id: int) -> NutritionLogView | None:
        row = await self._session.scalar(
            select(NutritionLog)
            .where(
                NutritionLog.id == log_id,
                NutritionLog.user_id == user_id,
                NutritionLog.deleted_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )
        return None if row is None else (await self._views([row]))[0]

    async def list_logs(
        self, user_id: int, date_from: date | None, date_to: date | None, limit: int, offset: int
    ) -> tuple[int, list[NutritionLogView]]:
        conditions = [NutritionLog.user_id == user_id, NutritionLog.deleted_at.is_(None)]
        if date_from is not None:
            conditions.append(NutritionLog.log_date >= date_from)
        if date_to is not None:
            conditions.append(NutritionLog.log_date <= date_to)
        total = await self._session.scalar(select(func.count()).where(*conditions))
        rows = await self._session.scalars(
            select(NutritionLog)
            .where(*conditions)
            .order_by(NutritionLog.log_date.desc(), NutritionLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return total, await self._views(list(rows))

    async def update(
        self,
        user_id: int,
        log_id: int,
        changes: Mapping[str, object],
        items: Sequence[ItemIn] | None,
        custom_items: Sequence[CustomItemIn] | None = None,
    ) -> NutritionLogView | None:
        """PATCH: the fields in `changes`; `items` and `custom_items` (each when given)
        replace all items of their kind.

        The part not given keeps its stored values: stored one-off items as they are, and
        stored food items as their share of the stored totals (the totals minus the stored
        one-off items), not repriced, so editing an own food never changes a log (13.4).
        """
        unknown = set(changes) - PATCH_FIELDS
        if unknown:
            raise ValueError(f"not a nutrition log field: {sorted(unknown)}")
        row = await self._session.scalar(
            select(NutritionLog)
            .where(
                NutritionLog.id == log_id,
                NutritionLog.user_id == user_id,
                NutritionLog.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if row is None:
            return None
        if changes.get("planned_meal_id") is not None:
            await self._check_planned_meal(user_id, changes["planned_meal_id"])
        if items is not None or custom_items is not None:
            await self._replace_items(row, items, custom_items)
        for field, value in changes.items():
            setattr(row, field, DbMealType(value.value) if field == "meal_type" else value)
        # always UPDATE the parent, even when only the items change and the totals stay
        # equal: the trigger moves updated_at only on an UPDATE, sync pulls by it (DB-13)
        row.updated_at = func.now()
        await self._session.flush()
        return await self.get(user_id, log_id)

    async def soft_delete(self, user_id: int, log_id: int) -> bool:
        result = await self._session.execute(
            update(NutritionLog)
            .where(
                NutritionLog.id == log_id,
                NutritionLog.user_id == user_id,
                NutritionLog.deleted_at.is_(None),
            )
            .values(deleted_at=func.now())
        )
        return result.rowcount == 1

    async def daily_summary(self, user_id: int, day: date) -> DailySummaryView:
        rows = await self._session.scalars(
            select(NutritionLog)
            .where(
                NutritionLog.user_id == user_id,
                NutritionLog.log_date == day,
                NutritionLog.deleted_at.is_(None),
            )
            .order_by(NutritionLog.id)
        )
        logs = await self._views(list(rows))
        totals = sum((log.totals for log in logs), ZERO)
        plan = (
            await self._session.execute(
                select(
                    DietPlan.daily_cal_goal,
                    DietPlan.protein_goal,
                    DietPlan.fat_goal,
                    DietPlan.carbs_goal,
                ).where(DietPlan.user_id == user_id, DietPlan.status == PlanStatus.ACTIVE)
            )
        ).first()
        targets = None if plan is None else Macros(Decimal(plan[0]), plan[1], plan[2], plan[3])
        return DailySummaryView(
            date=day,
            targets=targets,
            totals=totals,
            remaining=None if targets is None else targets - totals,
            avg_hunger_before=_average(log.hunger_level_before for log in logs),
            avg_hunger_after=_average(log.hunger_level_after for log in logs),
            logs=tuple(logs),
        )

    # ------------------------------------------------------------ helpers

    async def _by_client_uuid(self, user_id: int, client_uuid: uuid.UUID) -> NutritionLog | None:
        return await self._session.scalar(
            select(NutritionLog)
            .where(NutritionLog.user_id == user_id, NutritionLog.client_uuid == client_uuid)
            .execution_options(populate_existing=True)
        )

    async def _replay(self, existing: NutritionLog) -> NutritionLogView:
        if existing.deleted_at is not None:
            raise ClientUuidDeletedError
        return (await self._views([existing]))[0]

    async def _priced(
        self, user_id: int, items: Sequence[ItemIn]
    ) -> tuple[list[tuple[int, Decimal]], Macros]:
        """Grams at 0.1 g per food and the log's totals; raises the first invalid item.
        Another user's own food is unknown, like a missing one (D29)."""
        seen: set[int] = set()
        for i, item in enumerate(items):
            if item.food_item_id in seen:
                raise DuplicateFoodError(i)
            seen.add(item.food_item_id)
        foods = {
            food.id: food
            for food in await self._session.scalars(
                select(FoodItem)
                .where(FoodItem.id.in_(seen), FoodItem.is_active, food_visible_to(user_id))
                .with_for_update(read=True, key_share=True)
            )
        }
        grams: list[tuple[int, Decimal]] = []
        totals = ZERO
        for i, item in enumerate(items):
            food = foods.get(item.food_item_id)
            if food is None:
                raise UnknownFoodError(i)
            quantised = round_half_up(item.grams, 1)
            if quantised <= 0:
                raise ZeroGramsError(i)
            grams.append((food.id, quantised))
            totals += item_macros(food, quantised)
        return grams, totals

    async def _replace_items(
        self,
        row: NutritionLog,
        items: Sequence[ItemIn] | None,
        custom_items: Sequence[CustomItemIn] | None,
    ) -> None:
        """update: replaces the given kinds of items and sets the totals (see update)."""
        stored_custom = await self._custom_rows([row.id])
        stored_custom_totals = sum((c.macros for c in stored_custom[row.id]), ZERO)
        if items is None:
            food_count = await self._session.scalar(
                select(func.count()).where(NutritionLogFoodItem.nutrition_log_id == row.id)
            )
            food_totals = _row_totals(row) - stored_custom_totals
        else:
            grams, food_totals = await self._priced(row.user_id, items)
            food_count = len(items)
        if custom_items is None:
            custom_count = len(stored_custom[row.id])
            custom_totals = stored_custom_totals
        else:
            custom, custom_totals = _custom_priced(custom_items)
            custom_count = len(custom)
        if food_count + custom_count == 0:
            raise EmptyLogError
        totals = _checked(food_totals + custom_totals)

        if items is not None:
            await self._session.execute(
                delete(NutritionLogFoodItem).where(NutritionLogFoodItem.nutrition_log_id == row.id)
            )
            await self._insert_items(row.id, grams)
        if custom_items is not None:
            await self._session.execute(
                delete(NutritionLogCustomItem).where(
                    NutritionLogCustomItem.nutrition_log_id == row.id
                )
            )
            await self._insert_custom_items(row.id, custom)
        _set_totals(row, totals)

    async def _check_planned_meal(self, user_id: int, meal_id: int | None) -> None:
        if meal_id is None:
            return
        found = await self._session.scalar(
            select(Meal.id)
            .join(DietPlan, DietPlan.id == Meal.diet_plan_id)
            .where(Meal.id == meal_id, DietPlan.user_id == user_id)
        )
        if found is None:
            raise UnknownPlannedMealError

    async def _insert_items(self, log_id: int, grams: list[tuple[int, Decimal]]) -> None:
        self._session.add_all(
            NutritionLogFoodItem(nutrition_log_id=log_id, food_item_id=food_id, grams=g)
            for food_id, g in grams
        )
        await self._session.flush()

    async def _insert_custom_items(self, log_id: int, custom: list[CustomItemIn]) -> None:
        self._session.add_all(
            NutritionLogCustomItem(
                nutrition_log_id=log_id,
                name=item.name,
                grams=item.grams,
                kcal=item.kcal,
                protein=item.protein,
                fat=item.fat,
                carbs=item.carbs,
            )
            for item in custom
        )
        await self._session.flush()

    async def _custom_rows(self, log_ids: list[int]) -> dict[int, list[CustomItemView]]:
        """The one-off items of the given logs, by id (one query)."""
        custom: dict[int, list[CustomItemView]] = {log_id: [] for log_id in log_ids}
        if log_ids:
            for item in await self._session.scalars(
                select(NutritionLogCustomItem)
                .where(NutritionLogCustomItem.nutrition_log_id.in_(log_ids))
                .order_by(NutritionLogCustomItem.nutrition_log_id, NutritionLogCustomItem.id)
            ):
                custom[item.nutrition_log_id].append(
                    CustomItemView(
                        item.id,
                        item.name,
                        item.grams,
                        item.kcal,
                        item.protein,
                        item.fat,
                        item.carbs,
                    )
                )
        return custom

    async def _views(self, rows: list[NutritionLog]) -> list[NutritionLogView]:
        """One query for the food items and one for the one-off items of all `rows`."""
        items: dict[int, list[LogItemView]] = {row.id: [] for row in rows}
        if rows:
            for log_id, food_id, name, grams in await self._session.execute(
                select(
                    NutritionLogFoodItem.nutrition_log_id,
                    NutritionLogFoodItem.food_item_id,
                    FoodItem.name,
                    NutritionLogFoodItem.grams,
                )
                .join(FoodItem, FoodItem.id == NutritionLogFoodItem.food_item_id)
                .where(NutritionLogFoodItem.nutrition_log_id.in_(items))
                .order_by(NutritionLogFoodItem.nutrition_log_id, NutritionLogFoodItem.food_item_id)
            ):
                items[log_id].append(LogItemView(food_id, name, grams))
        custom = await self._custom_rows(list(items))
        return [
            NutritionLogView(
                id=row.id,
                user_id=row.user_id,
                client_uuid=row.client_uuid,
                log_date=row.log_date,
                meal_type=MealType(row.meal_type.value),
                planned_meal_id=row.planned_meal_id,
                meal_photo_url=row.meal_photo_url,
                ai_confidence=row.ai_confidence,
                ai_was_edited=row.ai_was_edited,
                actual_cals=row.actual_cals,
                actual_protein=row.actual_protein,
                actual_fat=row.actual_fat,
                actual_carbs=row.actual_carbs,
                hunger_level_before=row.hunger_level_before,
                hunger_level_after=row.hunger_level_after,
                logged_at=row.logged_at,
                items=tuple(items[row.id]),
                custom_items=tuple(custom[row.id]),
            )
            for row in rows
        ]


def _custom_priced(items: Sequence[CustomItemIn]) -> tuple[list[CustomItemIn], Macros]:
    """The one-off items rounded as stored (values half up to 2 places, grams to 0.1)
    and their sum; raises for more than 20 or for grams that round to 0.0."""
    if len(items) > MAX_CUSTOM_ITEMS:
        raise TooManyCustomItemsError
    rounded: list[CustomItemIn] = []
    totals = ZERO
    for i, item in enumerate(items):
        grams = None if item.grams is None else round_half_up(item.grams, 1)
        if grams is not None and grams <= 0:
            raise CustomItemZeroGramsError(i)
        values = Macros(
            round_half_up(item.kcal, 2),
            round_half_up(item.protein, 2),
            round_half_up(item.fat, 2),
            round_half_up(item.carbs, 2),
        )
        rounded.append(
            CustomItemIn(item.name, grams, values.kcal, values.protein, values.fat, values.carbs)
        )
        totals += values
    return rounded, totals


def _checked(totals: Macros) -> Macros:
    """The 9999.99 limit on the log's totals, food and one-off items together."""
    if max(totals.kcal, totals.protein, totals.fat, totals.carbs) > MAX_LOG_TOTAL:
        raise LogTooLargeError
    return totals


def _row_totals(row: NutritionLog) -> Macros:
    return Macros(row.actual_cals, row.actual_protein, row.actual_fat, row.actual_carbs)


def _set_totals(row: NutritionLog, totals: Macros) -> None:
    row.actual_cals = totals.kcal
    row.actual_protein = totals.protein
    row.actual_fat = totals.fat
    row.actual_carbs = totals.carbs


def _average(values) -> Decimal | None:
    given = [v for v in values if v is not None]
    return None if not given else Decimal(sum(given)) / len(given)


class SqlNutritionLogUnitOfWork:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[SqlNutritionLogStore]:
        async with self._sessions.begin() as session:
            yield SqlNutritionLogStore(session)
