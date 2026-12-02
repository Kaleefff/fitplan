"""Diet plans and the food catalogue: `app.services.diet_plans.DietPlanStore` (B-12).

Own targets and diets and the meals of a day (DB-17; algorithms.md 13.2, 13.3, D28): a
meal's planned values are the sum of its items, each priced as a nutrition log prices it
(`item_macros`: grams to 0.1, values half up to 2 places); `planned_cals` is that sum
half up to an integer. `meal_order` follows the list within the day; it is rewritten as
the training store rewrites its orders (ORDER_OFFSET, see training_plans.py).
"""

from collections import defaultdict
from collections.abc import AsyncIterator, Collection, Sequence
from contextlib import asynccontextmanager
from datetime import date, time
from decimal import Decimal

from sqlalchemy import ColumnElement, delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import DietType as DbDietType
from app.db.enums import GoalType, PlanSource, PlanStatus
from app.db.enums import MealType as DbMealType
from app.db.models import (
    AppUser,
    DietPlan,
    FoodItem,
    FoodItemAllergen,
    Meal,
    MealFoodItem,
    UserAllergen,
    UserExcludedFood,
)
from app.db.repositories.library import database_food, food_visible_to
from app.db.repositories.nutrition_logs import MAX_LOG_TOTAL, ZERO, Macros, item_macros
from app.db.repositories.profile_data import SqlProfileStore
from app.db.repositories.training_plans import ORDER_OFFSET
from app.domain.constants import DietRole, Goal, MealType
from app.domain.diet import FoodInfo, GeneratedDietPlan
from app.domain.nutrition import NutritionTargets
from app.domain.rounding import round_half_up, round_int
from app.services.diet_plans import (
    CustomDietPlanIn,
    DietPlanView,
    DietRequest,
    MealItemView,
    MealView,
    PlannedMealIn,
)
from app.services.profile import ProfileView
from app.services.training_plans import PlanWriteError, Rejected

Priced = list[tuple[list[tuple[int, Decimal]], Macros]]  # per meal: (food id, grams), totals


class SqlDietPlanStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_user(self, user_id: int) -> None:
        await self._session.execute(
            select(AppUser.id).where(AppUser.id == user_id).with_for_update()
        )

    async def profile(self, user_id: int) -> ProfileView | None:
        return await SqlProfileStore(self._session).get_profile(user_id)

    async def foods(self) -> list[FoodInfo]:
        """Database foods only (D29): the generator (5.2) and single-food suggestions (10)
        never use an own food. The meals of an own plan read theirs with `foods_by_id`
        (10 step 1)."""
        return await self._food_infos(database_food())

    async def foods_by_id(self, user_id: int, food_ids: Collection[int]) -> list[FoodInfo]:
        """The given foods that the user may see: database foods and the user's own,
        active or not (D29; meal suggestions of an own plan, 10 step 1). Another user's
        own food is left out, like a missing one."""
        if not food_ids:
            return []
        return await self._food_infos(FoodItem.id.in_(list(food_ids)), food_visible_to(user_id))

    async def _food_infos(self, *where: ColumnElement[bool]) -> list[FoodInfo]:
        """Foods with their allergens, by id: one query for each."""
        allergens = defaultdict(set)
        for food_id, allergen_id in await self._session.execute(
            select(FoodItemAllergen.food_item_id, FoodItemAllergen.allergen_id)
            .join(FoodItem, FoodItem.id == FoodItemAllergen.food_item_id)
            .where(*where)
        ):
            allergens[food_id].add(allergen_id)
        rows = await self._session.scalars(select(FoodItem).where(*where).order_by(FoodItem.id))
        return [
            FoodInfo(
                id=f.id,
                diet_role=DietRole(f.diet_role.value),
                suitable_meal_types=frozenset(MealType(m.value) for m in f.suitable_meal_types),
                per_100g=(
                    float(f.cals_per_100g),
                    float(f.protein_per_100g),
                    float(f.fat_per_100g),
                    float(f.carbs_per_100g),
                ),
                min_portion_g=float(f.min_portion_g),
                max_portion_g=float(f.max_portion_g),
                portion_step_g=float(f.portion_step_g),
                is_active=f.is_active,
                is_vegetarian=f.is_vegetarian,
                is_vegan=f.is_vegan,
                allergen_ids=frozenset(allergens[f.id]),
                name=f.name,
            )
            for f in rows
        ]

    async def user_allergens(self, user_id: int) -> frozenset[int]:
        rows = await self._session.scalars(
            select(UserAllergen.allergen_id).where(UserAllergen.user_id == user_id)
        )
        return frozenset(rows)

    async def excluded_foods(self, user_id: int) -> frozenset[int]:
        rows = await self._session.scalars(
            select(UserExcludedFood.food_item_id).where(UserExcludedFood.user_id == user_id)
        )
        return frozenset(rows)

    async def replace_draft(
        self,
        user_id: int,
        request: DietRequest,
        goal: str,
        targets: NutritionTargets,
        plan: GeneratedDietPlan,
    ) -> int:
        await self._session.execute(
            delete(DietPlan).where(DietPlan.user_id == user_id, DietPlan.status == PlanStatus.DRAFT)
        )
        row = DietPlan(
            user_id=user_id,
            name=plan.name,
            goal=GoalType(goal),
            diet_type=DbDietType(request.diet_type.value),
            meals_per_day=request.meals_per_day,
            daily_cal_goal=targets.target_kcal,
            protein_goal=targets.protein_g,
            fat_goal=targets.fat_g,
            carbs_goal=targets.carbs_g,
            status=PlanStatus.DRAFT,
            dietary_restrictions=request.dietary_restrictions,
        )
        self._session.add(row)
        await self._session.flush()
        for planned in plan.meals:
            meal = Meal(
                diet_plan_id=row.id,
                day_index=planned.day_index,
                meal_type=DbMealType(planned.meal_type.value),
                meal_order=planned.meal_order,
                planned_time=time.fromisoformat(planned.planned_time),
                planned_cals=planned.kcal,
                planned_protein=Decimal(str(planned.protein)),
                planned_fat=Decimal(str(planned.fat)),
                planned_carbs=Decimal(str(planned.carbs)),
            )
            self._session.add(meal)
            await self._session.flush()
            self._session.add_all(
                MealFoodItem(
                    meal_id=meal.id, food_item_id=item.food_item_id, grams=Decimal(str(item.grams))
                )
                for item in planned.items
            )
        await self._session.flush()
        return row.id

    async def get_plan(self, user_id: int, plan_id: int) -> DietPlanView | None:
        plan = await self._session.scalar(
            select(DietPlan).where(DietPlan.id == plan_id, DietPlan.user_id == user_id)
        )
        return None if plan is None else await self._view(plan)

    async def get_active(self, user_id: int) -> DietPlanView | None:
        plan = await self._session.scalar(
            select(DietPlan).where(
                DietPlan.user_id == user_id, DietPlan.status == PlanStatus.ACTIVE
            )
        )
        return None if plan is None else await self._view(plan)

    async def activate(self, user_id: int, plan_id: int, start: date, end: date) -> None:
        # archive first: at most one active plan per user
        await self._session.execute(
            update(DietPlan)
            .where(DietPlan.user_id == user_id, DietPlan.status == PlanStatus.ACTIVE)
            .values(status=PlanStatus.ARCHIVED)
        )
        await self._session.execute(
            update(DietPlan)
            .where(DietPlan.id == plan_id)
            .values(status=PlanStatus.ACTIVE, start_date=start, end_date=end)
        )

    # ------------------------------------------------------------ own plans (13.2, 13.3)

    async def create_custom_draft(self, user_id: int, plan: CustomDietPlanIn) -> int | Rejected:
        """13.2: the new draft's id, source custom, replacing the previous draft of either
        source (4.8). No meals is valid (own targets only). Items: active foods
        (UNKNOWN_FOOD), each at most once per meal (DUPLICATE); a meal total above
        NUMERIC(6, 2) is TOO_LARGE. Nothing is written when it rejects."""
        priced = await self._price(user_id, plan.meals)
        if isinstance(priced, Rejected):
            return priced
        await self._session.execute(
            delete(DietPlan).where(DietPlan.user_id == user_id, DietPlan.status == PlanStatus.DRAFT)
        )
        row = DietPlan(
            user_id=user_id,
            name=plan.name,
            goal=GoalType(plan.goal.value),
            diet_type=DbDietType(plan.diet_type.value),
            meals_per_day=plan.meals_per_day,
            daily_cal_goal=plan.daily_cal_goal,
            protein_goal=plan.protein_goal,
            fat_goal=plan.fat_goal,
            carbs_goal=plan.carbs_goal,
            status=PlanStatus.DRAFT,
            source=PlanSource.CUSTOM,
        )
        self._session.add(row)
        await self._session.flush()
        orders: dict[int, int] = defaultdict(int)
        for meal, (grams, totals) in zip(plan.meals, priced, strict=True):
            orders[meal.day_index] += 1  # list order within the day (13.2)
            meal_id = await self._insert_meal(
                row.id, meal.day_index, orders[meal.day_index], meal, totals
            )
            self._add_items(meal_id, grams)
        await self._session.flush()
        return row.id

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
    ) -> Rejected | None:
        """13.3: name, goal and targets; the service checks them (13.2)."""
        if rejected := await self._lock_plan(user_id, plan_id):
            return rejected
        await self._session.execute(
            update(DietPlan)
            .where(DietPlan.id == plan_id)
            .values(
                name=name,
                goal=GoalType(goal.value),
                daily_cal_goal=daily_cal_goal,
                protein_goal=protein_goal,
                fat_goal=fat_goal,
                carbs_goal=carbs_goal,
            )
        )
        return None

    async def replace_day_meals(
        self, user_id: int, plan_id: int, day_index: int, meals: Sequence[PlannedMealIn]
    ) -> Rejected | None:
        """13.3: the day's whole list, merged by id. A meal with an id updates that meal of
        this plan and day (UNKNOWN_ID for any other id) and keeps its id and log links; its
        items are replaced as a whole. A meal without an id is new. A meal missing from
        the list is deleted, and `nutrition_log.planned_meal_id` becomes NULL (foreign
        key). `day_index` of the entries is ignored: every meal is on `day_index`."""
        if rejected := await self._lock_plan(user_id, plan_id):
            return rejected
        seen: set[int] = set()
        for i, meal in enumerate(meals):
            if meal.id is not None:
                if meal.id in seen:  # 13.3: the same id twice is a duplicate
                    return Rejected(PlanWriteError.DUPLICATE, ("meals", i, "id"))
                seen.add(meal.id)
        current = set(
            await self._session.scalars(
                select(Meal.id).where(Meal.diet_plan_id == plan_id, Meal.day_index == day_index)
            )
        )
        for i, meal in enumerate(meals):
            if meal.id is not None and meal.id not in current:
                return Rejected(PlanWriteError.UNKNOWN_ID, ("meals", i, "id"))
        priced = await self._price(user_id, meals)
        if isinstance(priced, Rejected):
            return priced

        await self._session.execute(
            delete(Meal).where(
                Meal.diet_plan_id == plan_id, Meal.day_index == day_index, Meal.id.not_in(seen)
            )
        )
        if seen:  # out of the way of the final orders (module docstring)
            await self._session.execute(
                update(Meal)
                .where(Meal.id.in_(seen))
                .values(meal_order=Meal.meal_order + ORDER_OFFSET)
            )
            await self._session.execute(delete(MealFoodItem).where(MealFoodItem.meal_id.in_(seen)))
        for k, (meal, (grams, totals)) in enumerate(zip(meals, priced, strict=True), start=1):
            if meal.id is None:
                meal_id = await self._insert_meal(plan_id, day_index, k, meal, totals)
            else:
                await self._session.execute(
                    update(Meal).where(Meal.id == meal.id).values(**_meal_values(k, meal, totals))
                )
                meal_id = meal.id
            self._add_items(meal_id, grams)
        await self._session.flush()
        return None

    async def _lock_plan(self, user_id: int, plan_id: int) -> Rejected | None:
        """Locks the user's plan for an edit; NOT_FOUND or ARCHIVED otherwise."""
        status = await self._session.scalar(
            select(DietPlan.status)
            .where(DietPlan.id == plan_id, DietPlan.user_id == user_id)
            .with_for_update()
        )
        if status is None:
            return Rejected(PlanWriteError.NOT_FOUND)
        if status == PlanStatus.ARCHIVED:
            return Rejected(PlanWriteError.ARCHIVED)
        return None

    async def _price(self, user_id: int, meals: Sequence[PlannedMealIn]) -> Priced | Rejected:
        """Grams at 0.1 g and the totals of each meal, as nutrition logs price them.
        Active database foods and the user's own (13.2, D29), locked FOR KEY SHARE as in
        nutrition logs, so deleting an own food waits for the plan write."""
        for i, meal in enumerate(meals):
            seen: set[int] = set()
            for k, item in enumerate(meal.items):
                if item.food_item_id in seen:
                    at = ("meals", i, "items", k, "food_item_id")
                    return Rejected(PlanWriteError.DUPLICATE, at)
                seen.add(item.food_item_id)
        wanted = {item.food_item_id for meal in meals for item in meal.items}
        foods = {
            food.id: food
            for food in await self._session.scalars(
                select(FoodItem)
                .where(FoodItem.id.in_(wanted), FoodItem.is_active, food_visible_to(user_id))
                .with_for_update(read=True, key_share=True)
            )
        }
        priced: Priced = []
        for i, meal in enumerate(meals):
            grams: list[tuple[int, Decimal]] = []
            totals = ZERO
            for k, item in enumerate(meal.items):
                food = foods.get(item.food_item_id)
                if food is None:
                    at = ("meals", i, "items", k, "food_item_id")
                    return Rejected(PlanWriteError.UNKNOWN_FOOD, at)
                quantised = round_half_up(item.grams, 1)
                grams.append((food.id, quantised))
                totals += item_macros(food, quantised)
            # meal.planned_* are NUMERIC(6, 2): api-rules.md "Own plans" `too_large`
            if max(totals.protein, totals.fat, totals.carbs) > MAX_LOG_TOTAL:
                return Rejected(PlanWriteError.TOO_LARGE, ("meals", i, "items"))
            priced.append((grams, totals))
        return priced

    async def _insert_meal(
        self, plan_id: int, day_index: int, meal_order: int, meal: PlannedMealIn, totals: Macros
    ) -> int:
        row = Meal(
            diet_plan_id=plan_id, day_index=day_index, **_meal_values(meal_order, meal, totals)
        )
        self._session.add(row)
        await self._session.flush()
        return row.id

    def _add_items(self, meal_id: int, grams: list[tuple[int, Decimal]]) -> None:
        self._session.add_all(
            MealFoodItem(meal_id=meal_id, food_item_id=food_id, grams=quantised)
            for food_id, quantised in grams
        )

    async def _view(self, plan: DietPlan) -> DietPlanView:
        await self._session.refresh(plan)
        # populate_existing: the edits above write with UPDATE statements
        meals = (
            await self._session.scalars(
                select(Meal)
                .where(Meal.diet_plan_id == plan.id)
                .order_by(Meal.day_index, Meal.meal_order)
                .execution_options(populate_existing=True)
            )
        ).all()
        allergy_warning = (  # 13.2: the food has an allergen of the plan's user
            exists()
            .where(
                FoodItemAllergen.food_item_id == MealFoodItem.food_item_id,
                UserAllergen.allergen_id == FoodItemAllergen.allergen_id,
                UserAllergen.user_id == plan.user_id,
            )
            .correlate(MealFoodItem)
        )
        items = defaultdict(list)
        for meal_id, food_id, name, grams, warning in await self._session.execute(
            select(
                MealFoodItem.meal_id,
                MealFoodItem.food_item_id,
                FoodItem.name,
                MealFoodItem.grams,
                allergy_warning.label("allergy_warning"),
            )
            .join(FoodItem, FoodItem.id == MealFoodItem.food_item_id)
            .where(MealFoodItem.meal_id.in_([m.id for m in meals]))
        ):
            items[meal_id].append(MealItemView(food_id, name, grams, allergy_warning=warning))
        return DietPlanView(
            id=plan.id,
            name=plan.name,
            goal=plan.goal.value,
            diet_type=plan.diet_type.value,
            meals_per_day=plan.meals_per_day,
            generated_at=plan.generated_at,
            start_date=plan.start_date,
            end_date=plan.end_date,
            daily_cal_goal=plan.daily_cal_goal,
            protein_goal=plan.protein_goal,
            fat_goal=plan.fat_goal,
            carbs_goal=plan.carbs_goal,
            status=plan.status.value,
            dietary_restrictions=plan.dietary_restrictions,
            meals=tuple(
                MealView(
                    id=m.id,
                    day_index=m.day_index,
                    meal_type=m.meal_type.value,
                    meal_order=m.meal_order,
                    planned_time=m.planned_time,
                    planned_cals=m.planned_cals,
                    planned_protein=m.planned_protein,
                    planned_fat=m.planned_fat,
                    planned_carbs=m.planned_carbs,
                    items=tuple(items[m.id]),
                )
                for m in meals
            ),
            source=plan.source.value,
        )


def _meal_values(meal_order: int, meal: PlannedMealIn, totals: Macros) -> dict:
    return {
        "meal_type": DbMealType(meal.meal_type.value),
        "meal_order": meal_order,
        "planned_time": meal.planned_time,
        "planned_cals": round_int(totals.kcal),
        "planned_protein": totals.protein,
        "planned_fat": totals.fat,
        "planned_carbs": totals.carbs,
    }


class SqlDietPlanUnitOfWork:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[SqlDietPlanStore]:
        async with self._sessions.begin() as session:
            yield SqlDietPlanStore(session)
