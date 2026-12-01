"""Own foods: create, update and delete for their owner (DB-18, FR-P13, D29,
algorithms.md 13.4).

An own food is a `food_item` row whose `user_id` is its owner. Reads go through
`SqlLibraryRepository` (database and own foods mixed, `is_custom` marks own ones); this
module writes. Every write is scoped to `user_id = owner` and to active rows: a database
food (`user_id IS NULL`), another user's own food and an inactive own food are never
changed and answer NOT_FOUND, exactly like a missing row. `user_id` itself is never
written by an update.

Values are per 100 g (the app converts per-serving values, 13.4). The fields 13.4 fixes
are set here, not by the caller: `diet_role` other, every meal type, `default_portion_g`
= `serving_g` (else 100), `min_portion_g` 1, `max_portion_g` 2000, `portion_step_g` 1,
no category, no `recognition_label`. The seed's kcal check is not applied. Vegan without
vegetarian is rejected, never fixed silently (13.4).

Deleting (D29): an own food that a nutrition log (soft-deleted ones included) or a plan
meal references is deactivated (`is_active = false`), an unreferenced one is deleted
with its allergen links. The row is locked FOR UPDATE first, and log and plan writes lock
the foods they price FOR KEY SHARE, so a log written concurrently is either seen by the
reference check or finds the food gone or inactive. The two deferred foreign keys are
also checked immediately, as for custom exercises (D26).
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import ColumnElement, and_, delete, exists, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import DietRole, MealType
from app.db.models import (
    Allergen,
    AppUser,
    FoodItem,
    FoodItemAllergen,
    MealFoodItem,
    NutritionLogFoodItem,
)
from app.db.repositories.library import FoodRow, food_rows

# The NO ACTION foreign keys to food_item.id, deferred by migration 0009 (D29).
FOOD_REFERENCES = (
    "meal_food_item_food_item_id_fkey",
    "nutrition_log_food_item_food_item_id_fkey",
)
CUSTOM_NAME_INDEX = "ux_food_item_custom_name"
CUSTOM_FOOD_LIMIT = 500  # active own foods per user (algorithms.md 0)

# algorithms.md 13.4: the fields an own food always has
DEFAULT_PORTION_G = Decimal(100)
MIN_PORTION_G = Decimal(1)
MAX_PORTION_G = Decimal(2000)
PORTION_STEP_G = Decimal(1)

# Fields an update may change; `serving_g` sets `default_portion_g`. Never `id`,
# `user_id`, the 13.4 fields or `is_active`.
UPDATABLE = frozenset(
    {
        "name",
        "cals_per_100g",
        "protein_per_100g",
        "fat_per_100g",
        "carbs_per_100g",
        "is_vegetarian",
        "is_vegan",
        "serving_g",
    }
)


class FoodWriteError(StrEnum):
    # no active own food of this owner: missing, another user's, a database food or
    # an inactive own food (api-rules.md "Own foods": 404, the name is free again)
    NOT_FOUND = "not_found"
    # the owner has an active own food of that name after lower() (D29)
    DUPLICATE_NAME = "duplicate_name"
    LIMIT_REACHED = "limit_reached"
    INVALID_ALLERGENS = "invalid_allergens"  # an unknown allergen id
    VEGAN_NOT_VEGETARIAN = "vegan_not_vegetarian"


class FoodDeleted(StrEnum):
    DELETED = "deleted"
    DEACTIVATED = "deactivated"  # referenced by a log or a plan meal (D29)


@dataclass(frozen=True)
class CustomFoodIn:
    name: str
    cals_per_100g: Decimal
    protein_per_100g: Decimal
    fat_per_100g: Decimal
    carbs_per_100g: Decimal
    is_vegetarian: bool = False
    is_vegan: bool = False
    serving_g: Decimal | None = None  # becomes default_portion_g; None: 100 g
    allergen_ids: tuple[int, ...] = ()


def _portion(serving_g: Decimal | None) -> Decimal:
    return DEFAULT_PORTION_G if serving_g is None else serving_g


class _Rejected(Exception):
    """Ends a write's transaction (rolled back) with a FoodWriteError."""

    def __init__(self, error: FoodWriteError) -> None:
        self.error = error


class CustomFoodChecks:
    """The two reads behind the limit and the delete decision, in the caller's
    transaction (also reviewed by app.db.query_review)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def active_count(self, user_id: int) -> int:
        """Active own foods of the user (the limit of algorithms.md 0)."""
        return await self._session.scalar(
            select(func.count())
            .select_from(FoodItem)
            .where(FoodItem.user_id == user_id, FoodItem.is_active)
        )

    async def referenced(self, food_id: int) -> bool:
        """A log (soft-deleted ones included) or a plan meal uses the food (D29)."""
        return await self._session.scalar(
            select(
                or_(
                    exists().where(NutritionLogFoodItem.food_item_id == food_id),
                    exists().where(MealFoodItem.food_item_id == food_id),
                )
            )
        )


class SqlCustomFoodRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def create(self, user_id: int, food: CustomFoodIn) -> FoodRow | FoodWriteError:
        try:
            async with self._sessions.begin() as session:
                # one creating writer per user, so the limit count cannot race. FOR NO KEY
                # UPDATE: the insert's own foreign key lock on the user row (FOR KEY SHARE)
                # does not conflict with it.
                owner = await session.scalar(
                    select(AppUser.id).where(AppUser.id == user_id).with_for_update(key_share=True)
                )
                if owner is None:
                    raise _Rejected(FoodWriteError.NOT_FOUND)
                if await CustomFoodChecks(session).active_count(user_id) >= CUSTOM_FOOD_LIMIT:
                    raise _Rejected(FoodWriteError.LIMIT_REACHED)
                _check_flags(food.is_vegetarian, food.is_vegan)
                await _check_allergens(session, food.allergen_ids)

                row = FoodItem(
                    user_id=user_id,
                    name=food.name,
                    cals_per_100g=food.cals_per_100g,
                    protein_per_100g=food.protein_per_100g,
                    fat_per_100g=food.fat_per_100g,
                    carbs_per_100g=food.carbs_per_100g,
                    diet_role=DietRole.OTHER,
                    suitable_meal_types=list(MealType),
                    is_vegetarian=food.is_vegetarian,
                    is_vegan=food.is_vegan,
                    default_portion_g=_portion(food.serving_g),
                    min_portion_g=MIN_PORTION_G,
                    max_portion_g=MAX_PORTION_G,
                    portion_step_g=PORTION_STEP_G,
                    recognition_label=None,
                )
                session.add(row)
                await _flush(session)
                await _replace_allergens(session, row.id, food.allergen_ids)
                return (await food_rows(session, [row]))[0]
        except _Rejected as rejected:
            return rejected.error

    async def update(
        self,
        user_id: int,
        food_id: int,
        changes: Mapping[str, object],
        allergen_ids: Collection[int] | None = None,
    ) -> FoodRow | FoodWriteError:
        """PATCH: the fields in `changes` (`serving_g` None: 100 g); `allergen_ids` (when
        given) replace the whole set. Stored log totals and meal planned values keep
        their values (13.4)."""
        unknown = set(changes) - UPDATABLE
        if unknown:
            raise ValueError(f"not an updatable food field: {sorted(unknown)}")
        try:
            async with self._sessions.begin() as session:
                # FOR NO KEY UPDATE: logs and plans may keep referencing the food (their
                # FOR KEY SHARE does not conflict); a concurrent delete waits.
                row = await session.scalar(
                    select(FoodItem)
                    .where(_own_active(user_id, food_id))
                    .with_for_update(key_share=True)
                )
                if row is None:
                    raise _Rejected(FoodWriteError.NOT_FOUND)
                _check_flags(
                    changes.get("is_vegetarian", row.is_vegetarian),
                    changes.get("is_vegan", row.is_vegan),
                )
                if allergen_ids is not None:
                    await _check_allergens(session, allergen_ids)
                for field, value in changes.items():
                    if field == "serving_g":
                        row.default_portion_g = _portion(value)
                    else:
                        setattr(row, field, value)
                await _flush(session)
                if allergen_ids is not None:
                    await _replace_allergens(session, row.id, allergen_ids)
                return (await food_rows(session, [row]))[0]
        except _Rejected as rejected:
            return rejected.error

    async def delete(self, user_id: int, food_id: int) -> FoodDeleted | FoodWriteError:
        """D29: deactivated while a log or a plan meal references it, else deleted."""
        async with self._sessions.begin() as session:
            # the deferred foreign keys would only fail at commit; checked here instead
            await session.execute(text(f"SET CONSTRAINTS {', '.join(FOOD_REFERENCES)} IMMEDIATE"))
            # FOR UPDATE: waits for a log or plan write that holds FOR KEY SHARE on it
            row = await session.scalar(
                select(FoodItem).where(_own_active(user_id, food_id)).with_for_update()
            )
            if row is None:
                return FoodWriteError.NOT_FOUND
            if await CustomFoodChecks(session).referenced(food_id):
                row.is_active = False
                await session.flush()
                return FoodDeleted.DEACTIVATED
            await session.execute(delete(FoodItem).where(FoodItem.id == food_id))
            return FoodDeleted.DELETED


def _own_active(user_id: int, food_id: int) -> ColumnElement[bool]:
    return and_(FoodItem.id == food_id, FoodItem.user_id == user_id, FoodItem.is_active)


def _check_flags(is_vegetarian: object, is_vegan: object) -> None:
    if is_vegan and not is_vegetarian:
        raise _Rejected(FoodWriteError.VEGAN_NOT_VEGETARIAN)


async def _check_allergens(session: AsyncSession, allergen_ids: Collection[int]) -> None:
    wanted = set(allergen_ids)
    if not wanted:
        return
    found = set(await session.scalars(select(Allergen.id).where(Allergen.id.in_(wanted))))
    if found != wanted:
        raise _Rejected(FoodWriteError.INVALID_ALLERGENS)


async def _replace_allergens(
    session: AsyncSession, food_id: int, allergen_ids: Collection[int]
) -> None:
    """The whole set; an id listed twice counts once."""
    await session.execute(delete(FoodItemAllergen).where(FoodItemAllergen.food_item_id == food_id))
    session.add_all(
        FoodItemAllergen(food_item_id=food_id, allergen_id=allergen_id)
        for allergen_id in sorted(set(allergen_ids))
    )
    await session.flush()


async def _flush(session: AsyncSession) -> None:
    try:
        await session.flush()
    except IntegrityError as exc:
        if getattr(exc.orig.diag, "constraint_name", None) == CUSTOM_NAME_INDEX:
            raise _Rejected(FoodWriteError.DUPLICATE_NAME) from None
        raise
