"""Exercise and food libraries (B-08, B-09, B-29, B-31; FR-P8, FR-P10, FR-P13, FR-A1).

Lists are ordered by name, then id. Exercises are the library's and the user's own custom
ones (`is_custom`, D26); only the owner may change or delete a custom exercise. Foods are
the database's and the user's own ones (`is_custom`, D29), the same way.
"""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.api.deps import (
    CurrentUser,
    NoNul,
    get_current_user,
    get_custom_exercise_service,
    get_custom_food_service,
    get_library_service,
)
from app.core.errors import VALIDATION_ERROR_RESPONSE, Error
from app.db.enums import DifficultyLevel as DbLevel
from app.db.enums import EquipmentType
from app.db.repositories.custom_exercises import CustomExerciseIn, MuscleGroupsIn
from app.db.repositories.custom_foods import CustomFoodIn
from app.db.repositories.library import ExerciseRow, FoodRow
from app.domain.constants import (
    OWN_FOOD_KCAL_MAX,
    OWN_FOOD_MACRO_G_MAX,
    OWN_FOOD_NAME_MAX,
    OWN_FOOD_SERVING_G_MAX,
    OWN_FOOD_SERVING_G_MIN,
    DifficultyLevel,
    Equipment,
)
from app.domain.rounding import round_half_up
from app.services.custom_exercises import CustomExerciseService
from app.services.custom_foods import CustomFoodService
from app.services.library import LibraryService

router = APIRouter(tags=["library"])

INT_MAX = 2_147_483_647
User = Annotated[CurrentUser, Depends(get_current_user)]
Service = Annotated[LibraryService, Depends(get_library_service)]
ExerciseId = Annotated[int, Path(ge=1, le=INT_MAX)]
FoodId = Annotated[int, Path(ge=1, le=INT_MAX)]
UNAUTHORIZED = {"model": Error, "description": "Missing, expired or invalid token"}
NOT_FOUND = {"model": Error, "description": "Not found"}
Custom = Annotated[CustomExerciseService, Depends(get_custom_exercise_service)]
OwnFoods = Annotated[CustomFoodService, Depends(get_custom_food_service)]
GroupId = Annotated[int, Field(ge=1, le=INT_MAX)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), NoNul]
# custom exercises: description and instruction optional, stored as ""
# (api-rules.md "Custom exercises")
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000), NoNul]
SearchText = Annotated[str, NoNul]
MAX_SECONDARY_GROUPS = 9  # every seeded group but the primary


class ExerciseMuscleGroupOut(BaseModel):
    muscle_group_id: int
    group_name: str
    is_primary: bool


class ExerciseOut(BaseModel):
    id: int
    name: str
    difficulty_level: DifficultyLevel
    equipment: Equipment
    is_compound: bool
    is_bodyweight: bool
    description: str
    instruction: str
    is_custom: bool = Field(description="The user's own exercise (FR-P10)")
    muscle_groups: list[ExerciseMuscleGroupOut]

    @classmethod
    def of(cls, row: ExerciseRow) -> "ExerciseOut":
        return cls(
            id=row.id,
            name=row.name,
            difficulty_level=DifficultyLevel(row.difficulty_level.value),
            equipment=Equipment(row.equipment.value),
            is_compound=row.is_compound,
            is_bodyweight=row.is_bodyweight,
            description=row.description,
            instruction=row.instruction,
            is_custom=row.is_custom,
            muscle_groups=[
                ExerciseMuscleGroupOut(
                    muscle_group_id=g.muscle_group_id,
                    group_name=g.group_name,
                    is_primary=g.is_primary,
                )
                for g in row.muscle_groups
            ],
        )


DietRole = Literal["protein", "carb", "vegetable", "fruit", "dairy", "fat", "dish", "other"]
MealType = Literal["breakfast", "lunch", "dinner", "snack"]


class FoodItemOut(BaseModel):
    """Values per 100 g; portions in grams (algorithms.md 5.2)."""

    id: int
    name: str
    cals_per_100g: float
    protein_per_100g: float
    fat_per_100g: float
    carbs_per_100g: float
    diet_role: DietRole
    suitable_meal_types: list[MealType]
    is_vegetarian: bool
    is_vegan: bool
    default_portion_g: float
    min_portion_g: float
    max_portion_g: float
    portion_step_g: float
    category_ids: list[int]
    allergen_ids: list[int]
    is_custom: bool = Field(description="The user's own food (FR-P13)")

    @classmethod
    def of(cls, row: FoodRow) -> "FoodItemOut":
        return cls(
            id=row.id,
            name=row.name,
            cals_per_100g=float(row.cals_per_100g),
            protein_per_100g=float(row.protein_per_100g),
            fat_per_100g=float(row.fat_per_100g),
            carbs_per_100g=float(row.carbs_per_100g),
            diet_role=row.diet_role.value,
            suitable_meal_types=[m.value for m in row.suitable_meal_types],
            is_vegetarian=row.is_vegetarian,
            is_vegan=row.is_vegan,
            default_portion_g=float(row.default_portion_g),
            min_portion_g=float(row.min_portion_g),
            max_portion_g=float(row.max_portion_g),
            portion_step_g=float(row.portion_step_g),
            category_ids=list(row.category_ids),
            allergen_ids=list(row.allergen_ids),
            is_custom=row.is_custom,
        )


class FoodPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[FoodItemOut]


class FoodCategoryOut(BaseModel):
    id: int
    category_name: str
    description: str


class ExercisePage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ExerciseOut]


@router.get(
    "/exercises",
    operation_id="listExercises",
    summary="Exercise library with filters (FR-P8)",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED},
)
async def list_exercises(
    user: User,
    service: Service,
    custom_only: Annotated[
        bool, Query(description="Only the user's own exercises (My exercises)")
    ] = False,
    q: Annotated[SearchText | None, Query(max_length=100)] = None,
    muscle_group_id: Annotated[int | None, Query(ge=1, le=INT_MAX)] = None,
    difficulty_level: DifficultyLevel | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=INT_MAX)] = 0,
) -> ExercisePage:
    page = await service.exercises(
        user.id,
        custom_only=custom_only,
        q=q,
        muscle_group_id=muscle_group_id,
        difficulty_level=None if difficulty_level is None else DbLevel(difficulty_level.value),
        limit=limit,
        offset=offset,
    )
    return ExercisePage(
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        items=[ExerciseOut.of(e) for e in page.items],
    )


@router.get(
    "/exercises/{exercise_id}",
    operation_id="getExercise",
    summary="Exercise detail with text instruction (FR-P8)",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED, 404: NOT_FOUND},
)
async def get_exercise(exercise_id: ExerciseId, user: User, service: Service) -> ExerciseOut:
    return ExerciseOut.of(await service.exercise(user.id, exercise_id))


# ---------------------------------------------------------------- custom exercises (B-29)


def _secondary_without_primary(values: list[int], info: ValidationInfo) -> list[int]:
    if len(set(values)) != len(values):
        raise ValueError("A muscle group is listed twice")
    if info.data.get("primary_muscle_group_id") in values:
        raise ValueError("The primary muscle group cannot also be secondary")
    return values


class CustomExerciseBody(BaseModel):
    """A custom exercise has exactly one primary muscle group (api-rules.md)."""

    name: Name
    # required, as for library exercises (api-rules.md "Custom exercises")
    difficulty_level: DifficultyLevel
    equipment: Equipment
    is_compound: bool = False
    is_bodyweight: bool = False
    description: Text = ""
    instruction: Text = ""
    primary_muscle_group_id: GroupId
    secondary_muscle_group_ids: Annotated[list[GroupId], Field(max_length=MAX_SECONDARY_GROUPS)] = (
        Field(default_factory=list)
    )

    _secondary = field_validator("secondary_muscle_group_ids")(_secondary_without_primary)

    def to_input(self) -> CustomExerciseIn:
        return CustomExerciseIn(
            name=self.name,
            difficulty_level=DbLevel(self.difficulty_level.value),
            equipment=EquipmentType(self.equipment.value),
            is_compound=self.is_compound,
            is_bodyweight=self.is_bodyweight,
            muscle_groups=MuscleGroupsIn(
                self.primary_muscle_group_id, tuple(self.secondary_muscle_group_ids)
            ),
            description=self.description,
            instruction=self.instruction,
        )


class CustomExercisePatchBody(BaseModel):
    """At least one field; a field that is sent may not be null. Sending either muscle
    group field replaces the groups, the other one kept as it is."""

    name: Name = Field(default=None)
    difficulty_level: DifficultyLevel = Field(default=None)
    equipment: Equipment = Field(default=None)
    is_compound: bool = Field(default=None)
    is_bodyweight: bool = Field(default=None)
    description: Text = Field(default=None)
    instruction: Text = Field(default=None)
    primary_muscle_group_id: GroupId = Field(default=None)
    secondary_muscle_group_ids: Annotated[list[GroupId], Field(max_length=MAX_SECONDARY_GROUPS)] = (
        Field(default=None)
    )

    _secondary = field_validator("secondary_muscle_group_ids")(_secondary_without_primary)

    @model_validator(mode="after")
    def _some_field(self) -> "CustomExercisePatchBody":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        return self

    def changes(self) -> dict[str, object]:
        """The sent exercise columns, as the repository stores them."""
        values: dict[str, object] = {}
        for field in self.model_fields_set - {
            "primary_muscle_group_id",
            "secondary_muscle_group_ids",
        }:
            values[field] = getattr(self, field)
        if "difficulty_level" in values:
            values["difficulty_level"] = DbLevel(self.difficulty_level.value)
        if "equipment" in values:
            values["equipment"] = EquipmentType(self.equipment.value)
        return values


def _write_error(description: str) -> dict:
    return {"model": Error, "description": description}


@router.post(
    "/exercises",
    operation_id="createCustomExercise",
    summary="Add an own exercise (FR-P10)",
    status_code=201,
    responses={
        **VALIDATION_ERROR_RESPONSE,
        401: UNAUTHORIZED,
        409: _write_error("A custom exercise of the user has this name, or the limit is reached"),
    },
)
async def create_custom_exercise(
    body: CustomExerciseBody, user: User, service: Custom
) -> ExerciseOut:
    return ExerciseOut.of(await service.create(user.id, body.to_input()))


@router.patch(
    "/exercises/{exercise_id}",
    operation_id="updateCustomExercise",
    summary="Edit an own exercise (FR-P10)",
    responses={
        **VALIDATION_ERROR_RESPONSE,
        401: UNAUTHORIZED,
        404: _write_error("No custom exercise of the user (library exercises are read-only)"),
        409: _write_error("A custom exercise of the user has this name"),
    },
)
async def update_custom_exercise(
    exercise_id: ExerciseId, body: CustomExercisePatchBody, user: User, service: Custom
) -> ExerciseOut:
    sent = body.model_fields_set
    row = await service.update(
        user.id,
        exercise_id,
        body.changes(),
        body.primary_muscle_group_id if "primary_muscle_group_id" in sent else None,
        (tuple(body.secondary_muscle_group_ids) if "secondary_muscle_group_ids" in sent else None),
    )
    return ExerciseOut.of(row)


@router.delete(
    "/exercises/{exercise_id}",
    operation_id="deleteCustomExercise",
    summary="Delete an own exercise that no plan, workout or record uses (FR-P10)",
    status_code=204,
    response_class=Response,
    responses={
        **VALIDATION_ERROR_RESPONSE,
        401: UNAUTHORIZED,
        404: _write_error("No custom exercise of the user (library exercises are read-only)"),
        409: _write_error("Still used by a plan, a workout or a personal record"),
    },
)
async def delete_custom_exercise(exercise_id: ExerciseId, user: User, service: Custom) -> Response:
    await service.delete(user.id, exercise_id)
    return Response(status_code=204)


@router.get(
    "/exercises/{exercise_id}/alternatives",
    operation_id="listExerciseAlternatives",
    summary="Alternatives with the same main muscle group (FR-A1, algorithms.md 4.9)",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED, 404: NOT_FOUND},
)
async def list_exercise_alternatives(
    exercise_id: ExerciseId,
    user: User,
    service: Service,
    session_exercise_id: Annotated[int | None, Query(ge=1, le=INT_MAX)] = None,
) -> list[ExerciseOut]:
    rows = await service.alternatives(user.id, exercise_id, session_exercise_id)
    return [ExerciseOut.of(e) for e in rows]


@router.get(
    "/foods",
    operation_id="listFoods",
    summary="Food database with nutrition per 100 g (FR-P8)",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED},
)
async def list_foods(
    user: User,
    service: Service,
    custom_only: Annotated[
        bool, Query(description='Only the user\'s own foods ("My foods")')
    ] = False,
    q: Annotated[SearchText | None, Query(max_length=150)] = None,
    category_id: Annotated[int | None, Query(ge=1, le=INT_MAX)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=INT_MAX)] = 0,
) -> FoodPage:
    page = await service.foods(
        user.id, custom_only=custom_only, q=q, category_id=category_id, limit=limit, offset=offset
    )
    return FoodPage(
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        items=[FoodItemOut.of(f) for f in page.items],
    )


@router.get(
    "/foods/{food_id}",
    operation_id="getFood",
    summary="Food detail",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED, 404: NOT_FOUND},
)
async def get_food(food_id: FoodId, user: User, service: Service) -> FoodItemOut:
    return FoodItemOut.of(await service.food(user.id, food_id))


# ---------------------------------------------------------------- own foods (B-31)

FoodName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=OWN_FOOD_NAME_MAX),
    NoNul,
]
Kcal100g = Annotated[float, Field(ge=0, le=float(OWN_FOOD_KCAL_MAX))]
Macro100g = Annotated[float, Field(ge=0, le=float(OWN_FOOD_MACRO_G_MAX))]
Serving = Annotated[
    float, Field(ge=float(OWN_FOOD_SERVING_G_MIN), le=float(OWN_FOOD_SERVING_G_MAX))
]
AllergenId = Annotated[int, Field(ge=1, le=INT_MAX)]


def _value(number: float, places: int) -> Decimal:
    """As stored: per 100 g to 2 places, the serving to 0.1 g, half up."""
    return round_half_up(Decimal(str(number)), places)


def _unique_allergens(values: list[int] | None) -> list[int] | None:
    if values is not None and len(set(values)) != len(values):
        raise ValueError("An allergen is listed twice")
    return values


class CustomFoodBody(BaseModel):
    """Values per 100 g (algorithms.md 13.4); the app converts per-serving values."""

    name: FoodName
    cals_per_100g: Kcal100g
    protein_per_100g: Macro100g
    fat_per_100g: Macro100g
    carbs_per_100g: Macro100g
    serving_g: Serving | None = None
    is_vegetarian: bool = False
    is_vegan: bool = False
    allergen_ids: list[AllergenId] = Field(default_factory=list)

    _unique = field_validator("allergen_ids")(_unique_allergens)

    @field_validator("is_vegan")
    @classmethod
    def _vegan_is_vegetarian(cls, value: bool, info: ValidationInfo) -> bool:
        if value and not info.data.get("is_vegetarian", False):
            raise PydanticCustomError("vegan_not_vegetarian", "A vegan food is also vegetarian")
        return value

    @model_validator(mode="after")
    def _macros_at_most_100(self) -> "CustomFoodBody":
        macros = (self.protein_per_100g, self.fat_per_100g, self.carbs_per_100g)
        if sum(_value(m, 2) for m in macros) > OWN_FOOD_MACRO_G_MAX:
            raise PydanticCustomError(
                "macros_over_100", "Protein + fat + carbs must be at most 100 g per 100 g"
            )
        return self

    def to_input(self) -> CustomFoodIn:
        return CustomFoodIn(
            name=self.name,
            cals_per_100g=_value(self.cals_per_100g, 2),
            protein_per_100g=_value(self.protein_per_100g, 2),
            fat_per_100g=_value(self.fat_per_100g, 2),
            carbs_per_100g=_value(self.carbs_per_100g, 2),
            is_vegetarian=self.is_vegetarian,
            is_vegan=self.is_vegan,
            serving_g=None if self.serving_g is None else _value(self.serving_g, 1),
            allergen_ids=tuple(self.allergen_ids),
        )


class CustomFoodPatchBody(BaseModel):
    """At least one field; a field that is sent may not be null, except `serving_g`
    (null: a 100 g portion). The checks apply to the food after the change."""

    name: FoodName = Field(default=None)
    cals_per_100g: Kcal100g = Field(default=None)
    protein_per_100g: Macro100g = Field(default=None)
    fat_per_100g: Macro100g = Field(default=None)
    carbs_per_100g: Macro100g = Field(default=None)
    serving_g: Serving | None = None
    is_vegetarian: bool = Field(default=None)
    is_vegan: bool = Field(default=None)
    allergen_ids: list[AllergenId] = Field(default=None, description="Replaces the whole set")

    _unique = field_validator("allergen_ids")(_unique_allergens)

    @model_validator(mode="after")
    def _some_field(self) -> "CustomFoodPatchBody":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        return self

    def changes(self) -> dict[str, object]:
        """The sent food fields, as the repository stores them (not the allergens)."""
        values: dict[str, object] = {}
        for field in self.model_fields_set - {"allergen_ids"}:
            value = getattr(self, field)
            if field == "serving_g":
                value = None if value is None else _value(value, 1)
            elif field.endswith("_per_100g"):
                value = _value(value, 2)
            values[field] = value
        return values


@router.post(
    "/foods",
    operation_id="createCustomFood",
    summary="Add an own food (FR-P13)",
    status_code=201,
    responses={
        **VALIDATION_ERROR_RESPONSE,
        401: UNAUTHORIZED,
        409: _write_error("An active own food of the user has this name, or the limit is reached"),
    },
)
async def create_custom_food(body: CustomFoodBody, user: User, service: OwnFoods) -> FoodItemOut:
    return FoodItemOut.of(await service.create(user.id, body.to_input()))


@router.patch(
    "/foods/{food_id}",
    operation_id="updateCustomFood",
    summary="Edit an own food (FR-P13)",
    responses={
        **VALIDATION_ERROR_RESPONSE,
        401: UNAUTHORIZED,
        404: _write_error("No active own food of the user (database foods are read-only)"),
        409: _write_error("An active own food of the user has this name"),
    },
)
async def update_custom_food(
    food_id: FoodId, body: CustomFoodPatchBody, user: User, service: OwnFoods
) -> FoodItemOut:
    allergens = body.allergen_ids if "allergen_ids" in body.model_fields_set else None
    return FoodItemOut.of(await service.update(user.id, food_id, body.changes(), allergens))


@router.delete(
    "/foods/{food_id}",
    operation_id="deleteCustomFood",
    summary="Delete an own food; one in use is deactivated (FR-P13, D29)",
    status_code=204,
    response_class=Response,
    responses={
        **VALIDATION_ERROR_RESPONSE,
        401: UNAUTHORIZED,
        404: _write_error("No active own food of the user (database foods are read-only)"),
    },
)
async def delete_custom_food(food_id: FoodId, user: User, service: OwnFoods) -> Response:
    await service.delete(user.id, food_id)
    return Response(status_code=204)


@router.get(
    "/food-categories",
    operation_id="listFoodCategories",
    summary="Reference list of food categories",
    responses={401: UNAUTHORIZED},
)
async def list_food_categories(_: User, service: Service) -> list[FoodCategoryOut]:
    return [
        FoodCategoryOut(id=c.id, category_name=c.category_name, description=c.description)
        for c in await service.food_categories()
    ]
