"""Nutrition logs and the daily summary (B-21, B-31; FR-A3, FR-P14, FR-R2; api-rules.md
"Logs", "Own foods").

A log holds food items and one-off items (`custom_items`, algorithms.md 13.5), at least
one in total; the totals are the rounded food items plus the one-off items."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.api.deps import (
    CurrentUser,
    NoNul,
    get_current_user,
    get_meal_suggestion_service,
    get_nutrition_log_service,
    get_user_repository,
)
from app.api.v1.diet_plans import MealFoodItemOut
from app.core.errors import VALIDATION_ERROR_RESPONSE, AppError, Error, ErrorCode
from app.db.repositories.nutrition_logs import (
    CustomItemIn,
    ItemIn,
    Macros,
    NutritionLogIn,
    NutritionLogView,
)
from app.domain.constants import (
    ONE_OFF_GRAMS_MAX,
    ONE_OFF_GRAMS_MIN,
    ONE_OFF_ITEMS_MAX,
    ONE_OFF_KCAL_MAX,
    ONE_OFF_MACRO_G_MAX,
    OWN_FOOD_NAME_MAX,
    MealType,
)
from app.domain.rounding import round_half_up
from app.domain.suggestions import Suggestion, SuggestionKind, SuggestionStatus
from app.services.auth import UserRepository
from app.services.meal_suggestions import MealSuggestionService
from app.services.nutrition_logs import NutritionLogService, today

router = APIRouter(tags=["nutrition"])

INT_MAX = 2_147_483_647
Id = Annotated[int, Field(ge=1, le=INT_MAX)]
Hunger = Annotated[int, Field(ge=1, le=10)]


def _error(description: str) -> dict:
    return {"model": Error, "description": description}


User = Annotated[CurrentUser, Depends(get_current_user)]
Service = Annotated[NutritionLogService, Depends(get_nutrition_log_service)]
Users = Annotated[UserRepository, Depends(get_user_repository)]
LogId = Annotated[int, Path(ge=1, le=INT_MAX)]
UNAUTHORIZED = _error("Missing, expired or invalid token")
NOT_FOUND = _error("No such live log of the user")


class ItemBody(BaseModel):
    food_item_id: Id
    grams: Annotated[float, Field(gt=0, le=99999.9)]

    def to_input(self) -> ItemIn:
        return ItemIn(self.food_item_id, Decimal(str(self.grams)))


OneOffName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=OWN_FOOD_NAME_MAX),
    NoNul,
]
OneOffMacro = Annotated[float, Field(ge=0, le=float(ONE_OFF_MACRO_G_MAX))]


class CustomItemBody(BaseModel):
    """A one-off product: the values of the eaten amount (FR-P14, algorithms.md 13.5)."""

    name: OneOffName
    grams: Annotated[
        float | None, Field(ge=float(ONE_OFF_GRAMS_MIN), le=float(ONE_OFF_GRAMS_MAX))
    ] = None
    kcal: Annotated[float, Field(ge=0, le=float(ONE_OFF_KCAL_MAX))]
    protein: OneOffMacro
    fat: OneOffMacro
    carbs: OneOffMacro

    def to_input(self) -> CustomItemIn:
        """Rounded by the store, as stored (values to 2 places, grams to 0.1)."""
        return CustomItemIn(
            self.name,
            None if self.grams is None else Decimal(str(self.grams)),
            Decimal(str(self.kcal)),
            Decimal(str(self.protein)),
            Decimal(str(self.fat)),
            Decimal(str(self.carbs)),
        )


CustomItems = Annotated[list[CustomItemBody], Field(max_length=ONE_OFF_ITEMS_MAX)]


class NutritionLogBody(BaseModel):
    client_uuid: uuid.UUID | None = None
    log_date: date
    meal_type: MealType
    planned_meal_id: Id | None = None
    hunger_level_before: Hunger | None = None
    hunger_level_after: Hunger | None = None
    items: list[ItemBody] = Field(default_factory=list, description="Absent means none")
    custom_items: CustomItems = Field(
        default_factory=list, description="One-off items (FR-P14); absent means none"
    )

    def to_input(self) -> NutritionLogIn:
        return NutritionLogIn(
            client_uuid=self.client_uuid,
            log_date=self.log_date,
            meal_type=self.meal_type,
            planned_meal_id=self.planned_meal_id,
            hunger_level_before=self.hunger_level_before,
            hunger_level_after=self.hunger_level_after,
            items=tuple(i.to_input() for i in self.items),
            custom_items=tuple(i.to_input() for i in self.custom_items),
        )


class NutritionLogPatchBody(BaseModel):
    """At least one field. `log_date`, `meal_type`, `items` and `custom_items` may not
    be null; the planned meal and hunger levels may be cleared with null. Each item list
    replaces its kind when sent; the log must keep at least one item."""

    log_date: date = Field(default=None)
    meal_type: MealType = Field(default=None)
    planned_meal_id: Id | None = None
    hunger_level_before: Hunger | None = None
    hunger_level_after: Hunger | None = None
    items: list[ItemBody] = Field(default=None, description="Replaces all food items")
    custom_items: CustomItems = Field(default=None, description="Replaces all one-off items")

    @model_validator(mode="after")
    def _some_field(self) -> "NutritionLogPatchBody":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        return self


class CustomItemOut(BaseModel):
    """Stored as entered, values to 2 places and grams to 0.1 (13.5)."""

    id: int
    name: str
    grams: float | None
    kcal: float
    protein: float
    fat: float
    carbs: float


class NutritionLogOut(BaseModel):
    id: int
    client_uuid: uuid.UUID
    log_date: date
    meal_type: MealType
    planned_meal_id: int | None
    meal_photo_url: str | None
    ai_confidence: float | None
    ai_was_edited: bool | None
    actual_cals: float
    actual_protein: float
    actual_fat: float
    actual_carbs: float
    hunger_level_before: int | None
    hunger_level_after: int | None
    logged_at: datetime
    items: list[MealFoodItemOut]
    custom_items: list[CustomItemOut] = Field(description="One-off items, by id (FR-P14)")

    @classmethod
    def of(cls, log: NutritionLogView) -> "NutritionLogOut":
        return cls(
            id=log.id,
            client_uuid=log.client_uuid,
            log_date=log.log_date,
            meal_type=log.meal_type,
            planned_meal_id=log.planned_meal_id,
            meal_photo_url=log.meal_photo_url,
            ai_confidence=None if log.ai_confidence is None else float(log.ai_confidence),
            ai_was_edited=log.ai_was_edited,
            actual_cals=float(log.actual_cals),
            actual_protein=float(log.actual_protein),
            actual_fat=float(log.actual_fat),
            actual_carbs=float(log.actual_carbs),
            hunger_level_before=log.hunger_level_before,
            hunger_level_after=log.hunger_level_after,
            logged_at=log.logged_at,
            items=[
                MealFoodItemOut(food_item_id=i.food_item_id, name=i.name, grams=float(i.grams))
                for i in log.items
            ],
            custom_items=[
                CustomItemOut(
                    id=c.id,
                    name=c.name,
                    grams=None if c.grams is None else float(c.grams),
                    kcal=float(c.kcal),
                    protein=float(c.protein),
                    fat=float(c.fat),
                    carbs=float(c.carbs),
                )
                for c in log.custom_items
            ],
        )


class NutritionLogPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[NutritionLogOut]


class MacrosOut(BaseModel):
    kcal: float
    protein: float
    fat: float
    carbs: float

    @classmethod
    def of(cls, m: Macros | None) -> "MacrosOut | None":
        if m is None:
            return None
        return cls(
            kcal=float(m.kcal), protein=float(m.protein), fat=float(m.fat), carbs=float(m.carbs)
        )


class DailySummaryOut(BaseModel):
    date: date
    targets: MacrosOut | None
    totals: MacrosOut
    remaining: MacrosOut | None
    avg_hunger_before: float | None
    avg_hunger_after: float | None
    logs: list[NutritionLogOut]


def _one_decimal(value: Decimal | None) -> float | None:
    return None if value is None else float(round_half_up(value, 1))


async def _timezone(users: UserRepository, user: CurrentUser) -> str:
    account = await users.get_by_id(user.id)
    if account is None:
        raise AppError(401, ErrorCode.UNAUTHORIZED, "Unknown user")
    return account.timezone


@router.get(
    "/nutrition-logs",
    operation_id="listNutritionLogs",
    summary="Nutrition log history",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED},
)
async def list_nutrition_logs(
    user: User,
    service: Service,
    date_from: Annotated[
        date | None, Query(alias="from", description="First day, inclusive")
    ] = None,
    date_to: Annotated[date | None, Query(alias="to", description="Last day, inclusive")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=INT_MAX)] = 0,
) -> NutritionLogPage:
    total, logs = await service.list_logs(user.id, date_from, date_to, limit, offset)
    return NutritionLogPage(
        total=total, limit=limit, offset=offset, items=[NutritionLogOut.of(log) for log in logs]
    )


@router.post(
    "/nutrition-logs",
    operation_id="createNutritionLog",
    summary="Log a meal manually, with hunger levels (FR-A3)",
    status_code=201,
    responses={
        **VALIDATION_ERROR_RESPONSE,
        401: UNAUTHORIZED,
        409: _error("client_uuid of the user's deleted log"),
    },
)
async def create_nutrition_log(
    body: NutritionLogBody, user: User, service: Service, users: Users
) -> NutritionLogOut:
    timezone = await _timezone(users, user)
    log = await service.create(user.id, body.to_input(), timezone, datetime.now(UTC))
    return NutritionLogOut.of(log)


@router.patch(
    "/nutrition-logs/{nutrition_log_id}",
    operation_id="updateNutritionLog",
    summary="Correct a nutrition log (FR-A3, FR-P14)",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED, 404: NOT_FOUND},
)
async def update_nutrition_log(
    nutrition_log_id: LogId, body: NutritionLogPatchBody, user: User, service: Service, users: Users
) -> NutritionLogOut:
    timezone = await _timezone(users, user)
    lists = {"items", "custom_items"}
    changes = {f: getattr(body, f) for f in body.model_fields_set - lists}
    items = None if body.items is None else [i.to_input() for i in body.items]
    custom = None if body.custom_items is None else [i.to_input() for i in body.custom_items]
    log = await service.update(
        user.id, nutrition_log_id, changes, items, timezone, datetime.now(UTC), custom
    )
    return NutritionLogOut.of(log)


@router.delete(
    "/nutrition-logs/{nutrition_log_id}",
    operation_id="deleteNutritionLog",
    summary="Delete a nutrition log (soft)",
    status_code=204,
    response_class=Response,
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED, 404: NOT_FOUND},
)
async def delete_nutrition_log(nutrition_log_id: LogId, user: User, service: Service) -> Response:
    await service.delete(user.id, nutrition_log_id)
    return Response(status_code=204)


@router.get(
    "/nutrition/daily-summary",
    operation_id="getDailySummary",
    summary="Totals of a day against the active diet plan targets",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED},
)
async def get_daily_summary(
    user: User,
    service: Service,
    users: Users,
    day: Annotated[
        date | None,
        Query(alias="date", description="Defaults to today in the user's time zone"),
    ] = None,
) -> DailySummaryOut:
    if day is None:
        day = today(await _timezone(users, user), datetime.now(UTC))
    summary = await service.daily_summary(user.id, day)
    return DailySummaryOut(
        date=summary.date,
        targets=MacrosOut.of(summary.targets),
        totals=MacrosOut.of(summary.totals),
        remaining=MacrosOut.of(summary.remaining),
        avg_hunger_before=_one_decimal(summary.avg_hunger_before),
        avg_hunger_after=_one_decimal(summary.avg_hunger_after),
        logs=[NutritionLogOut.of(log) for log in summary.logs],
    )


# ---------------------------------------------------------------- suggestions (B-22)


def _macros(values: tuple[float, ...]) -> MacrosOut:
    """algorithms.md section 0: kcal integers, grams and macros one decimal."""
    kcal, protein, fat, carbs = (Decimal(repr(v)) for v in values)
    return MacrosOut(
        kcal=float(round_half_up(kcal)),
        protein=float(round_half_up(protein, 1)),
        fat=float(round_half_up(fat, 1)),
        carbs=float(round_half_up(carbs, 1)),
    )


class SuggestionOut(BaseModel):
    kind: SuggestionKind
    food_item_id: int | None = None
    meal_id: int | None = None
    name: str
    grams: float
    nutrition: MacrosOut

    @classmethod
    def of(cls, s: Suggestion) -> "SuggestionOut":
        return cls(
            kind=s.kind,
            food_item_id=s.food_item_id,
            meal_id=s.meal_id,
            name=s.name,
            grams=float(round_half_up(Decimal(repr(s.grams)), 1)),
            nutrition=_macros(s.nutrition),
        )


class SuggestionListOut(BaseModel):
    status: SuggestionStatus
    remaining: MacrosOut
    suggestions: list[SuggestionOut] = Field(max_length=5)


@router.get(
    "/nutrition/suggestions",
    operation_id="getMealSuggestions",
    summary="Real-time meal suggestions for the rest of today (FR-N5)",
    responses={401: UNAUTHORIZED, 404: _error("No active diet plan")},
)
async def get_meal_suggestions(
    user: User,
    users: Users,
    suggestions: Annotated[MealSuggestionService, Depends(get_meal_suggestion_service)],
) -> SuggestionListOut:
    day = today(await _timezone(users, user), datetime.now(UTC))
    result = await suggestions.suggestions(user.id, day)
    return SuggestionListOut(
        status=result.status,
        remaining=_macros(result.remaining),
        suggestions=[SuggestionOut.of(s) for s in result.suggestions],
    )
