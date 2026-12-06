"""Diet plans: generate a draft, read, accept (B-12; FR-P4 to FR-P7); own targets and
diets and structural edits (B-30; FR-P12, FR-P16, algorithms.md 13.2 and 13.3, D28).

The plan comes from `app/domain/diet.py` (algorithms.md section 5) with the targets of
section 2 for the stored profile; this module loads the inputs and stores the result.
Every write takes the user's row lock first.
"""

from collections import Counter
from collections.abc import Callable, Collection, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Protocol

from anyio import to_thread

from app.core.errors import AppError, ErrorCode
from app.domain.constants import (
    BELOW_RECOMMENDED_MINIMUM,
    KCAL_PER_G_CARBS,
    KCAL_PER_G_FAT,
    KCAL_PER_G_PROTEIN,
    MEAL_SLOTS,
    MEALS_PER_DAY_MAX,
    PLAN_DURATION_DAYS,
    DietType,
    Goal,
    MealType,
)
from app.domain.diet import FoodInfo, GeneratedDietPlan, InsufficientFoodsError, generate_diet_plan
from app.domain.nutrition import (
    NutritionTargets,
    below_recommended_minimum,
    calculate_targets,
    macros_match,
    split_targets,
)
from app.services.profile import ProfileView
from app.services.training_plans import (
    Rejected,
    field_path,
    missing_fields,
    plan_start,
    rejected_error,
)


@dataclass(frozen=True)
class DietRequest:
    meals_per_day: int
    diet_type: DietType
    dietary_restrictions: str | None


@dataclass(frozen=True)
class MealItemView:
    food_item_id: int
    name: str
    grams: Decimal
    allergy_warning: bool = False  # 13.2: the food has an allergen of the plan's user


@dataclass(frozen=True)
class MealView:
    id: int
    day_index: int
    meal_type: str
    meal_order: int
    planned_time: time
    planned_cals: int
    planned_protein: Decimal
    planned_fat: Decimal
    planned_carbs: Decimal
    items: tuple[MealItemView, ...]


@dataclass(frozen=True)
class PlanWarning:
    code: str  # BELOW_RECOMMENDED_MINIMUM
    minimum: int  # kcal


@dataclass(frozen=True)
class DietPlanView:
    id: int
    name: str
    goal: str
    diet_type: str
    meals_per_day: int
    generated_at: datetime
    start_date: date | None
    end_date: date | None
    daily_cal_goal: int
    protein_goal: Decimal
    fat_goal: Decimal
    carbs_goal: Decimal
    status: str
    dietary_restrictions: str | None
    meals: tuple[MealView, ...]
    source: str = "generated"  # D28: "generated" or "custom" (own targets or diet, FR-P12)
    warnings: tuple[PlanWarning, ...] = ()  # 13.2, set by the service when read


# ---------------------------------------------------------------- own plans (D28, 13.2)


@dataclass(frozen=True)
class MealItemIn:
    food_item_id: int
    grams: Decimal  # rounded to 0.1 g by the store, as nutrition logs


@dataclass(frozen=True)
class PlannedMealIn:
    """One meal with final values (13.2 defaults applied); `id` names an existing meal of
    the same day (13.3 merge). Its items are always replaced as a whole."""

    day_index: int
    meal_type: MealType
    planned_time: time
    items: tuple[MealItemIn, ...]
    id: int | None = None


@dataclass(frozen=True)
class CustomDietPlanIn:
    """13.2 with the defaults and the macro split already applied by the service."""

    name: str
    goal: Goal
    diet_type: DietType
    meals_per_day: int
    daily_cal_goal: int
    protein_goal: Decimal
    fat_goal: Decimal
    carbs_goal: Decimal
    meals: tuple[PlannedMealIn, ...] = ()


class DietPlanStore(Protocol):
    """Every call of one unit of work runs in the same transaction."""

    async def lock_user(self, user_id: int) -> None: ...

    async def profile(self, user_id: int) -> ProfileView | None: ...

    async def foods(self) -> list[FoodInfo]: ...

    async def foods_by_id(self, user_id: int, food_ids: Collection[int]) -> list[FoodInfo]:
        """The given foods the user may see (database and own), active or not."""
        ...

    async def user_allergens(self, user_id: int) -> frozenset[int]: ...

    async def excluded_foods(self, user_id: int) -> frozenset[int]: ...

    async def replace_draft(
        self,
        user_id: int,
        request: DietRequest,
        goal: str,
        targets: NutritionTargets,
        plan: GeneratedDietPlan,
    ) -> int: ...

    async def get_plan(self, user_id: int, plan_id: int) -> DietPlanView | None: ...

    async def get_active(self, user_id: int) -> DietPlanView | None: ...

    async def activate(self, user_id: int, plan_id: int, start: date, end: date) -> None: ...

    # Own targets and diets, structural edits (13.2, 13.3). Call `lock_user` first. Each
    # write checks owner and status, then references, and writes nothing when it rejects
    # (`Rejected` and `PlanWriteError` of app.services.training_plans).

    async def create_custom_draft(self, user_id: int, plan: CustomDietPlanIn) -> int | Rejected:
        """The new draft's id (source custom), replacing the previous draft (4.8)."""
        ...

    async def set_plan_fields(
        self,
        user_id: int,
        plan_id: int,
        name: str,
        goal: Goal,
        daily_cal_goal: int,
        protein_goal: Decimal,
        fat_goal: Decimal,
        carbs_goal: Decimal,
    ) -> Rejected | None: ...

    async def replace_day_meals(
        self, user_id: int, plan_id: int, day_index: int, meals: Sequence[PlannedMealIn]
    ) -> Rejected | None:
        """The day's whole list of meals, merged by id (13.3)."""
        ...


DietPlanUnitOfWork = Callable[[], AbstractAsyncContextManager[DietPlanStore]]


# ---------------------------------------------------------------- own plan requests

MACRO_FIELDS = ("protein_goal", "fat_goal", "carbs_goal")


@dataclass(frozen=True)
class Macros:
    """Protein, fat and carbs as sent: all three or none (13.2)."""

    protein_goal: Decimal | None = None
    fat_goal: Decimal | None = None
    carbs_goal: Decimal | None = None


@dataclass(frozen=True)
class OwnMealRequest:
    meal_type: MealType
    planned_time: time | None  # None: the 5.1 slot (`default_times`)
    items: tuple[MealItemIn, ...]
    day_index: int = 0  # POST /diet-plans; the path gives it for PUT .../days/{day_index}
    id: int | None = None


@dataclass(frozen=True)
class OwnDietRequest:
    """13.2 as sent; None fields take the defaults."""

    name: str | None
    goal: Goal | None
    daily_cal_goal: int
    macros: Macros
    meals_per_day: int
    diet_type: DietType
    meals: tuple[OwnMealRequest, ...] = ()


@dataclass(frozen=True)
class DietPlanChanges:
    """PATCH /diet-plans/{id}: None = not sent."""

    name: str | None = None
    goal: Goal | None = None
    daily_cal_goal: int | None = None
    macros: Macros = Macros()


def default_times(meals_per_day: int, meal_types: Sequence[MealType]) -> list[time]:
    """13.2: the k-th meal of a type on a day gets that type's k-th 5.1 slot for
    `meals_per_day`. A type without a slot in that row takes the 5-meal row's slots, and a
    type used more often than it has slots takes its last one (algorithms.md 13.2)."""
    seen: Counter[MealType] = Counter()
    times = []
    for meal_type in meal_types:
        slots = _slots(meals_per_day, meal_type) or _slots(MEALS_PER_DAY_MAX, meal_type)
        times.append(slots[min(seen[meal_type], len(slots) - 1)])
        seen[meal_type] += 1
    return times


def _slots(meals_per_day: int, meal_type: MealType) -> list[time]:
    return [
        time.fromisoformat(at) for kind, _, at in MEAL_SLOTS[meals_per_day] if kind == meal_type
    ]


def _partial_macros(macros: Macros) -> AppError | None:
    """All three or none (13.2): 422 `missing` on the ones left out."""
    sent = [getattr(macros, name) is not None for name in MACRO_FIELDS]
    if any(sent) and not all(sent):
        left_out = [name for name, given in zip(MACRO_FIELDS, sent, strict=True) if not given]
        return missing_fields(left_out, "Protein, fat and carbs are sent all three or none")
    return None


def _mismatch(kcal: int, macros: Macros) -> AppError:
    from_macros = (
        KCAL_PER_G_PROTEIN * macros.protein_goal
        + KCAL_PER_G_CARBS * macros.carbs_goal
        + KCAL_PER_G_FAT * macros.fat_goal
    )
    message = f"4P + 4C + 9F = {from_macros} kcal is more than max(10 %, 50 kcal) from {kcal} kcal"
    return AppError(
        422,
        ErrorCode.VALIDATION_ERROR,
        message,
        [{"field": "body", "code": "macros_mismatch", "message": message}],
    )


def _too_many_meals(field: str, meals_per_day: int) -> AppError:
    message = f"At most {meals_per_day} meals per day (meals_per_day)"
    return AppError(
        422,
        ErrorCode.VALIDATION_ERROR,
        message,
        [{"field": field, "code": "too_long", "message": message}],
    )


class DietPlanService:
    def __init__(self, unit_of_work: DietPlanUnitOfWork) -> None:
        self._unit_of_work = unit_of_work

    async def generate(self, user_id: int, request: DietRequest) -> DietPlanView:
        """5.5: a new draft replaces the previous one; on 422 nothing is stored."""
        async with self._unit_of_work() as store:
            await store.lock_user(user_id)
            profile = await store.profile(user_id)
            if profile is None:
                raise AppError(404, ErrorCode.NOT_FOUND, "No profile yet: targets need one")
            targets = calculate_targets(
                profile.sex,
                profile.current_weight,
                Decimal(profile.height),
                profile.age,
                profile.activity_level_pal,
                profile.goal,
            )
            daily = (
                float(targets.target_kcal),
                float(targets.protein_g),
                float(targets.fat_g),
                float(targets.carbs_g),
            )
            foods = await store.foods()
            allergens = await store.user_allergens(user_id)
            excluded = await store.excluded_foods(user_id)
            try:
                # bounded least squares for 7 days of meals: off the event loop
                plan = await to_thread.run_sync(
                    lambda: generate_diet_plan(
                        profile.goal,
                        daily,
                        request.meals_per_day,
                        request.diet_type,
                        allergens,
                        excluded,
                        foods,
                    )
                )
            except InsufficientFoodsError as error:
                raise AppError(
                    422,
                    ErrorCode.INSUFFICIENT_FOODS,
                    "The diet plan cannot meet the targets with the eligible foods",
                    error.details,
                ) from None
            plan_id = await store.replace_draft(user_id, request, profile.goal.value, targets, plan)
            return await self._read(store, user_id, plan_id)

    async def get(self, user_id: int, plan_id: int) -> DietPlanView:
        async with self._unit_of_work() as store:
            plan = await store.get_plan(user_id, plan_id)
            if plan is None:
                raise AppError(404, ErrorCode.NOT_FOUND, "Not found")
            return await self._with_warnings(store, user_id, plan)

    async def get_active(self, user_id: int) -> DietPlanView:
        async with self._unit_of_work() as store:
            plan = await store.get_active(user_id)
            if plan is None:
                raise AppError(404, ErrorCode.NOT_FOUND, "No active diet plan")
            return await self._with_warnings(store, user_id, plan)

    async def accept(
        self, user_id: int, plan_id: int, start: date | None, timezone: str, now: datetime
    ) -> DietPlanView:
        """As 4.8: only a draft; archives the active plan; end = start + 56 days."""
        start = plan_start(start, timezone, now)
        async with self._unit_of_work() as store:
            await store.lock_user(user_id)
            plan = await store.get_plan(user_id, plan_id)
            if plan is None:
                raise AppError(404, ErrorCode.NOT_FOUND, "Not found")
            if plan.status != "draft":
                raise AppError(409, ErrorCode.CONFLICT, f"The plan is {plan.status}, not a draft")
            await store.activate(user_id, plan_id, start, start + timedelta(PLAN_DURATION_DAYS))
            return await self._read(store, user_id, plan_id)

    # ------------------------------------------------------------ own plans (13.2, 13.3)

    async def create_custom(self, user_id: int, request: OwnDietRequest) -> DietPlanView:
        """13.2: stored as a draft with source custom, replacing the previous draft. Goal
        defaults from the profile; macros not sent are split from the kcal with the
        profile's weight. Without a profile both must be sent (422 on each)."""
        async with self._unit_of_work() as store:
            await store.lock_user(user_id)
            profile = await store.profile(user_id)
            if error := _partial_macros(request.macros):
                raise error
            if profile is None:  # one error naming every field a profile would give
                missing = [] if request.goal else ["goal"]
                missing += list(MACRO_FIELDS) if request.macros == Macros() else []
                if missing:
                    raise missing_fields(missing, "Required without a profile")
            goal = request.goal or profile.goal
            macros = self._targets(request.daily_cal_goal, request.macros, goal, profile)
            per_day = Counter(meal.day_index for meal in request.meals)
            seen: Counter[int] = Counter()
            for i, meal in enumerate(request.meals):
                seen[meal.day_index] += 1
                if seen[meal.day_index] > request.meals_per_day:
                    raise _too_many_meals(field_path(("meals", i)), request.meals_per_day)
            times = {
                day: iter(
                    default_times(
                        request.meals_per_day,
                        [m.meal_type for m in request.meals if m.day_index == day],
                    )
                )
                for day in per_day
            }
            plan = CustomDietPlanIn(
                name=request.name or f"Custom diet, {request.daily_cal_goal} kcal",
                goal=goal,
                diet_type=request.diet_type,
                meals_per_day=request.meals_per_day,
                daily_cal_goal=request.daily_cal_goal,
                protein_goal=macros.protein_goal,
                fat_goal=macros.fat_goal,
                carbs_goal=macros.carbs_goal,
                meals=tuple(
                    # next() for every meal, so the k-th meal of a type keeps its own slot
                    _meal_in(meal, meal.day_index, next(times[meal.day_index]))
                    for meal in request.meals
                ),
            )
            created = await store.create_custom_draft(user_id, plan)
            if isinstance(created, Rejected):
                raise rejected_error(created)
            return await self._read(store, user_id, created)

    async def update_plan(
        self, user_id: int, plan_id: int, changes: DietPlanChanges
    ) -> DietPlanView:
        """13.3 with the rules of 13.2: `daily_cal_goal` without macros splits them again;
        macros without it are checked against the stored one. Meals are not changed."""
        async with self._unit_of_work() as store:
            await store.lock_user(user_id)
            plan = await store.get_plan(user_id, plan_id)
            if plan is None:
                raise AppError(404, ErrorCode.NOT_FOUND, "Not found")
            if plan.status == "archived":  # before the 422 checks, as the store would
                raise AppError(409, ErrorCode.CONFLICT, "The plan is archived")
            goal = changes.goal or Goal(plan.goal)
            kcal = changes.daily_cal_goal or plan.daily_cal_goal
            macros = Macros(plan.protein_goal, plan.fat_goal, plan.carbs_goal)
            if changes.daily_cal_goal is not None or changes.macros != Macros():
                macros = self._targets(kcal, changes.macros, goal, await store.profile(user_id))
            if rejected := await store.set_plan_fields(
                user_id,
                plan_id,
                changes.name or plan.name,
                goal,
                kcal,
                macros.protein_goal,
                macros.fat_goal,
                macros.carbs_goal,
            ):
                raise rejected_error(rejected)
            return await self._read(store, user_id, plan_id)

    async def replace_day(
        self, user_id: int, plan_id: int, day_index: int, meals: Sequence[OwnMealRequest]
    ) -> DietPlanView:
        """13.3: the day's whole list of meals, merged by id; at most `meals_per_day`."""
        async with self._unit_of_work() as store:
            await store.lock_user(user_id)
            plan = await store.get_plan(user_id, plan_id)
            if plan is None:
                raise AppError(404, ErrorCode.NOT_FOUND, "Not found")
            if plan.status == "archived":  # before the 422 checks, as update_plan
                raise AppError(409, ErrorCode.CONFLICT, "The plan is archived")
            if len(meals) > plan.meals_per_day:
                raise _too_many_meals("body.meals", plan.meals_per_day)
            times = default_times(plan.meals_per_day, [m.meal_type for m in meals])
            planned = [_meal_in(m, day_index, t) for m, t in zip(meals, times, strict=True)]
            if rejected := await store.replace_day_meals(user_id, plan_id, day_index, planned):
                raise rejected_error(rejected)
            return await self._read(store, user_id, plan_id)

    @staticmethod
    def _targets(kcal: int, sent: Macros, goal: Goal, profile: ProfileView | None) -> Macros:
        """13.2: sent macros must match the kcal; none sent are split from it."""
        if error := _partial_macros(sent):
            raise error
        if sent.protein_goal is not None:
            if not macros_match(kcal, sent.protein_goal, sent.fat_goal, sent.carbs_goal):
                raise _mismatch(kcal, sent)
            return sent
        if profile is None:
            raise missing_fields(list(MACRO_FIELDS), "Required without a profile")
        split = split_targets(profile.current_weight, goal, kcal)
        return Macros(split.protein_g, split.fat_g, split.carbs_g)

    async def _read(self, store: DietPlanStore, user_id: int, plan_id: int) -> DietPlanView:
        return await self._with_warnings(store, user_id, await store.get_plan(user_id, plan_id))

    @staticmethod
    async def _with_warnings(
        store: DietPlanStore, user_id: int, plan: DietPlanView
    ) -> DietPlanView:
        """13.2: `below_recommended_minimum` from the kcal and the profile's sex, at read."""
        profile = await store.profile(user_id)
        minimum = below_recommended_minimum(plan.daily_cal_goal, profile.sex if profile else None)
        warnings = () if minimum is None else (PlanWarning(BELOW_RECOMMENDED_MINIMUM, minimum),)
        return replace(plan, warnings=warnings)


def _meal_in(meal: OwnMealRequest, day_index: int, default_time: time) -> PlannedMealIn:
    return PlannedMealIn(
        day_index=day_index,
        meal_type=meal.meal_type,
        planned_time=meal.planned_time or default_time,
        items=meal.items,
        id=meal.id,
    )
