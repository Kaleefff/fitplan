from datetime import UTC, date, datetime, time
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, Path
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.api.deps import (
    CurrentUser,
    NoNul,
    get_current_user,
    get_diet_plan_service,
    get_user_repository,
)
from app.core.errors import VALIDATION_ERROR_RESPONSE, AppError, Error, ErrorCode
from app.domain.constants import (
    BELOW_RECOMMENDED_MINIMUM,
    DIET_PLAN_DAYS,
    MEALS_PER_DAY_MAX,
    MEALS_PER_DAY_MIN,
    OWN_ITEM_GRAMS_MAX,
    OWN_ITEM_GRAMS_MIN,
    OWN_KCAL_MAX,
    OWN_KCAL_MIN,
    OWN_MACRO_G_MAX,
    OWN_MACRO_G_MIN,
    OWN_MEAL_ITEMS_MAX,
    OWN_MEAL_ITEMS_MIN,
    OWN_PLAN_NAME_MAX,
    DietType,
    Goal,
    MealType,
)
from app.services.auth import UserRepository
from app.services.diet_plans import (
    DietPlanChanges,
    DietPlanService,
    DietPlanView,
    DietRequest,
    Macros,
    MealItemIn,
    OwnDietRequest,
    OwnMealRequest,
)

router = APIRouter(prefix="/diet-plans", tags=["diet"])

INT_MAX = 2_147_483_647
PlanId = Annotated[int, Path(ge=1, le=INT_MAX)]


class GenerateDietPlanRequest(BaseModel):
    meals_per_day: Annotated[int, Field(ge=MEALS_PER_DAY_MIN, le=MEALS_PER_DAY_MAX)]
    diet_type: DietType = DietType.OMNIVORE
    dietary_restrictions: Annotated[str, Field(max_length=500), NoNul] | None = Field(
        None, description="A free-text note; it does not filter (algorithms.md 5.2)"
    )


class AcceptPlanRequest(BaseModel):
    start_date: date | None = Field(None, description="Defaults to today; end = start + 56 days")


class MealFoodItemOut(BaseModel):
    food_item_id: int
    name: str
    grams: float


class PlannedMealItemOut(MealFoodItemOut):
    allergy_warning: bool = Field(
        description="The food has an allergen of the user (algorithms.md 13.2)"
    )


class PlanWarningCode(StrEnum):  # an enum, not a one-value Literal (a JSON schema const)
    BELOW_RECOMMENDED_MINIMUM = BELOW_RECOMMENDED_MINIMUM


class PlanWarningOut(BaseModel):
    code: PlanWarningCode
    minimum: int = Field(description="kcal")


class MealOut(BaseModel):
    id: int
    day_index: int
    meal_type: MealType
    meal_order: int
    planned_time: time
    planned_cals: int
    planned_protein: float
    planned_fat: float
    planned_carbs: float
    items: list[PlannedMealItemOut]


class DietPlanOut(BaseModel):
    id: int
    name: str
    goal: Goal
    diet_type: DietType
    meals_per_day: int
    generated_at: datetime
    start_date: date | None
    end_date: date | None
    daily_cal_goal: int
    protein_goal: float
    fat_goal: float
    carbs_goal: float
    status: Literal["draft", "active", "archived"]
    source: Literal["generated", "custom"]
    warnings: list[PlanWarningOut]
    dietary_restrictions: str | None
    meals: list[MealOut]

    @classmethod
    def of(cls, p: DietPlanView) -> "DietPlanOut":
        return cls(
            id=p.id,
            name=p.name,
            goal=p.goal,
            diet_type=p.diet_type,
            meals_per_day=p.meals_per_day,
            generated_at=p.generated_at,
            start_date=p.start_date,
            end_date=p.end_date,
            daily_cal_goal=p.daily_cal_goal,
            protein_goal=float(p.protein_goal),
            fat_goal=float(p.fat_goal),
            carbs_goal=float(p.carbs_goal),
            status=p.status,
            source=p.source,
            warnings=[PlanWarningOut(code=w.code, minimum=w.minimum) for w in p.warnings],
            dietary_restrictions=p.dietary_restrictions,
            meals=[
                MealOut(
                    id=m.id,
                    day_index=m.day_index,
                    meal_type=m.meal_type,
                    meal_order=m.meal_order,
                    planned_time=m.planned_time,
                    planned_cals=m.planned_cals,
                    planned_protein=float(m.planned_protein),
                    planned_fat=float(m.planned_fat),
                    planned_carbs=float(m.planned_carbs),
                    items=[
                        PlannedMealItemOut(
                            food_item_id=i.food_item_id,
                            name=i.name,
                            grams=float(i.grams),
                            allergy_warning=i.allergy_warning,
                        )
                        for i in m.items
                    ],
                )
                for m in p.meals
            ],
        )


def _error(description: str) -> dict:
    return {"model": Error, "description": description}


User = Annotated[CurrentUser, Depends(get_current_user)]
Service = Annotated[DietPlanService, Depends(get_diet_plan_service)]
UNAUTHORIZED = _error("Missing, expired or invalid token")
NOT_FOUND = _error("No such plan of the user")


# ---------------------------------------------------------------- own plans (B-30, 13.2)

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=OWN_PLAN_NAME_MAX),
    NoNul,
]
Kcal = Annotated[int, Field(ge=OWN_KCAL_MIN, le=OWN_KCAL_MAX)]
MacroG = Annotated[
    float, Field(ge=float(OWN_MACRO_G_MIN), le=float(OWN_MACRO_G_MAX), description="g")
]
Grams = Annotated[float, Field(ge=float(OWN_ITEM_GRAMS_MIN), le=float(OWN_ITEM_GRAMS_MAX))]
DayIndex = Annotated[int, Field(ge=1, le=DIET_PLAN_DAYS)]
RowId = Annotated[int, Field(ge=1, le=INT_MAX)]


def _decimal(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


class MealItemInput(BaseModel):
    food_item_id: RowId
    grams: Grams

    def item(self) -> MealItemIn:
        return MealItemIn(self.food_item_id, Decimal(str(self.grams)))


Items = Annotated[
    list[MealItemInput], Field(min_length=OWN_MEAL_ITEMS_MIN, max_length=OWN_MEAL_ITEMS_MAX)
]


class PlannedMealInput(BaseModel):
    day_index: DayIndex
    meal_type: MealType
    planned_time: time = Field(default=None, description="Default: the algorithms.md 5.1 slot")
    items: Items

    def request(self) -> OwnMealRequest:
        return OwnMealRequest(
            meal_type=self.meal_type,
            planned_time=self.planned_time,
            items=tuple(i.item() for i in self.items),
            day_index=self.day_index,
        )


class _MacroFields(BaseModel):
    protein_goal: MacroG = Field(default=None, description="g; all three or none")
    fat_goal: MacroG = Field(default=None)
    carbs_goal: MacroG = Field(default=None)

    def macros(self) -> Macros:
        return Macros(
            _decimal(self.protein_goal), _decimal(self.fat_goal), _decimal(self.carbs_goal)
        )


class CreateDietPlanRequest(_MacroFields):
    name: Name = Field(default=None, description='Default "Custom diet, <kcal> kcal"')
    goal: Goal = Field(default=None, description="Default: the profile's")
    daily_cal_goal: Kcal
    meals_per_day: Annotated[int, Field(ge=MEALS_PER_DAY_MIN, le=MEALS_PER_DAY_MAX)] = 3
    diet_type: DietType = DietType.OMNIVORE
    meals: list[PlannedMealInput] = Field(default_factory=list)


class DietPlanPatch(_MacroFields):
    """At least one field; a field that is sent may not be null."""

    name: Name = Field(default=None)
    goal: Goal = Field(default=None)
    daily_cal_goal: Kcal = Field(default=None)

    @model_validator(mode="after")
    def _some_field(self) -> "DietPlanPatch":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        return self


class DayMealInput(BaseModel):
    id: RowId = Field(default=None, description="A meal of this day; left out = a new meal")
    meal_type: MealType
    planned_time: time = Field(default=None, description="Default: the algorithms.md 5.1 slot")
    items: Items


class DietDayInput(BaseModel):
    meals: Annotated[list[DayMealInput], Field(max_length=MEALS_PER_DAY_MAX)]


EDIT_RESPONSES = {
    **VALIDATION_ERROR_RESPONSE,
    401: UNAUTHORIZED,
    404: NOT_FOUND,
    409: _error("The plan is archived"),
}


@router.post(
    "",
    operation_id="createDietPlan",
    summary="Create own targets and an own diet plan as a draft (FR-P12)",
    status_code=201,
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED},
)
async def create(body: CreateDietPlanRequest, user: User, service: Service) -> DietPlanOut:
    request = OwnDietRequest(
        name=body.name,
        goal=body.goal,
        daily_cal_goal=body.daily_cal_goal,
        macros=body.macros(),
        meals_per_day=body.meals_per_day,
        diet_type=body.diet_type,
        meals=tuple(m.request() for m in body.meals),
    )
    return DietPlanOut.of(await service.create_custom(user.id, request))


@router.post(
    "/generate",
    operation_id="generateDietPlan",
    summary="Generate a draft 7-day diet plan (FR-P6)",
    status_code=201,
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED, 404: _error("No profile yet")},
)
async def generate(body: GenerateDietPlanRequest, user: User, service: Service) -> DietPlanOut:
    request = DietRequest(body.meals_per_day, body.diet_type, body.dietary_restrictions)
    return DietPlanOut.of(await service.generate(user.id, request))


@router.get(
    "/active",
    operation_id="getActiveDietPlan",
    summary="The active diet plan",
    responses={401: UNAUTHORIZED, 404: _error("No active plan")},
)
async def get_active(user: User, service: Service) -> DietPlanOut:
    return DietPlanOut.of(await service.get_active(user.id))


@router.get(
    "/{plan_id:int}",
    operation_id="getDietPlan",
    summary="A diet plan of the user (draft, active or archived)",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED, 404: NOT_FOUND},
)
async def get_plan(plan_id: PlanId, user: User, service: Service) -> DietPlanOut:
    return DietPlanOut.of(await service.get(user.id, plan_id))


@router.patch(
    "/{plan_id:int}",
    operation_id="updateDietPlan",
    summary="Change name, goal or targets (FR-P16)",
    responses=EDIT_RESPONSES,
)
async def update_plan(
    plan_id: PlanId, body: DietPlanPatch, user: User, service: Service
) -> DietPlanOut:
    changes = DietPlanChanges(
        name=body.name, goal=body.goal, daily_cal_goal=body.daily_cal_goal, macros=body.macros()
    )
    return DietPlanOut.of(await service.update_plan(user.id, plan_id, changes))


@router.put(
    "/{plan_id:int}/days/{day_index:int}",
    operation_id="replaceDietDay",
    summary="Replace the meals of one day, merged by id (FR-P16)",
    responses=EDIT_RESPONSES,
)
async def replace_day(
    plan_id: PlanId,
    day_index: Annotated[int, Path(ge=1, le=DIET_PLAN_DAYS)],
    body: DietDayInput,
    user: User,
    service: Service,
) -> DietPlanOut:
    meals = [
        OwnMealRequest(
            meal_type=m.meal_type,
            planned_time=m.planned_time,
            items=tuple(i.item() for i in m.items),
            day_index=day_index,
            id=m.id,
        )
        for m in body.meals
    ]
    return DietPlanOut.of(await service.replace_day(user.id, plan_id, day_index, meals))


@router.post(
    "/{plan_id:int}/accept",
    operation_id="acceptDietPlan",
    summary="Accept a draft; archives the previous active plan (FR-P7)",
    responses={
        **VALIDATION_ERROR_RESPONSE,
        401: UNAUTHORIZED,
        404: NOT_FOUND,
        409: _error("The plan is not a draft"),
    },
)
async def accept(
    plan_id: PlanId,
    user: User,
    service: Service,
    users: Annotated[UserRepository, Depends(get_user_repository)],
    body: Annotated[AcceptPlanRequest | None, Body()] = None,
) -> DietPlanOut:
    account = await users.get_by_id(user.id)
    if account is None:
        raise AppError(401, ErrorCode.UNAUTHORIZED, "Unknown user")
    start = body.start_date if body else None
    return DietPlanOut.of(
        await service.accept(user.id, plan_id, start, account.timezone, datetime.now(UTC))
    )
