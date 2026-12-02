"""Exercise and food libraries (DB-06): filters, text search, pagination, eligibility.

Eligibility (algorithms.md 4.2, 4.3, 5.2) is filtered in SQL, so an exercise excluded
by an injury or a food with one of the user's allergens never leaves the database.
The domain functions (`app.domain.training.is_eligible`, `app.domain.diet.
food_is_eligible`) state the same rules; tests/db/test_library.py checks they agree.

Lists follow api-rules.md: ordered by name, then id, and paginated with `limit` and
`offset`; `total` counts every row that matches the filters. Names are compared
case-insensitively in byte order (`_by_name`), so the order does not depend on the
database's locale (`postgres:17` defaults to en_US.utf8, a plain cluster to C).

Custom exercises (D26, FR-P10, api-rules.md "Custom exercises"): every exercise read
takes the current user's id as a required argument and returns library exercises
(`user_id IS NULL`) and the user's own only (`visible_to`); there is no unscoped
variant. Another user's custom exercise is indistinguishable from a missing row.
`lock_visible_exercises` is the check every write of an `exercise_id` runs first.

Own foods (D29, FR-P13, api-rules.md "Own foods") follow the same rule: every food read
that a user sees takes the user's id and returns database foods (`user_id IS NULL`) and
the user's own only (`food_visible_to`). The generator's eligibility (5.2) reads database
foods only (`database_food`), as do single-food suggestions (10) and recognition (11).
"""

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import ColumnElement, Select, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import (
    DietRole,
    DietType,
    DifficultyLevel,
    EquipmentType,
    InjurySeverity,
    MealType,
)
from app.db.models import (
    Exercise,
    ExerciseMuscleGroup,
    FoodCategory,
    FoodItem,
    FoodItemAllergen,
    FoodItemCategory,
    Injury,
    InjuryTypeExcludedExercise,
    MuscleGroup,
    UserAllergen,
    UserExcludedFood,
)

SEVERE_INJURY = (InjurySeverity.MODERATE, InjurySeverity.SEVERE)


@dataclass(frozen=True)
class Page[T]:
    items: tuple[T, ...]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True)
class MuscleGroupRow:
    id: int
    group_name: str
    description: str
    image_url: str | None


@dataclass(frozen=True)
class ExerciseGroupRow:
    muscle_group_id: int
    group_name: str
    is_primary: bool


@dataclass(frozen=True)
class ExerciseRow:
    id: int
    name: str
    difficulty_level: DifficultyLevel
    equipment: EquipmentType
    is_compound: bool
    is_bodyweight: bool
    description: str
    instruction: str
    is_custom: bool  # the user's own exercise (user_id IS NOT NULL), not a library one
    muscle_groups: tuple[ExerciseGroupRow, ...]  # primary first, then by name


@dataclass(frozen=True)
class FoodCategoryRow:
    id: int
    category_name: str
    description: str


@dataclass(frozen=True)
class FoodRow:
    id: int
    name: str
    cals_per_100g: Decimal
    protein_per_100g: Decimal
    fat_per_100g: Decimal
    carbs_per_100g: Decimal
    diet_role: DietRole
    suitable_meal_types: tuple[MealType, ...]
    is_vegetarian: bool
    is_vegan: bool
    default_portion_g: Decimal
    min_portion_g: Decimal
    max_portion_g: Decimal
    portion_step_g: Decimal
    category_ids: tuple[int, ...]  # ascending
    allergen_ids: tuple[int, ...]  # ascending
    is_custom: bool = False  # the user's own food (user_id IS NOT NULL, D29)


class SqlLibraryRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    # ------------------------------------------------------------ muscle groups

    async def muscle_groups(self) -> list[MuscleGroupRow]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(MuscleGroup).order_by(*_by_name(MuscleGroup.group_name, MuscleGroup.id))
            )
            return [MuscleGroupRow(g.id, g.group_name, g.description, g.image_url) for g in rows]

    # ------------------------------------------------------------ exercises

    async def list_exercises(
        self,
        user_id: int,
        *,
        custom_only: bool,
        q: str | None = None,
        muscle_group_id: int | None = None,
        difficulty_level: DifficultyLevel | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Page[ExerciseRow]:
        """Library exercises and the user's own, mixed in one order; `custom_only` keeps
        the user's own only ("My exercises", M-24). `muscle_group_id` matches an exercise
        that trains the group, primary or not."""
        query = select(Exercise).where(
            Exercise.user_id == user_id if custom_only else visible_to(user_id)
        )
        if q:
            query = query.where(Exercise.name.icontains(q.strip(), autoescape=True))
        if muscle_group_id is not None:
            query = query.where(
                exists().where(
                    ExerciseMuscleGroup.exercise_id == Exercise.id,
                    ExerciseMuscleGroup.muscle_group_id == muscle_group_id,
                )
            )
        if difficulty_level is not None:
            query = query.where(Exercise.difficulty_level == difficulty_level)

        async with self._sessions() as session:
            total = await _count(session, query)
            exercises = list(
                await session.scalars(
                    query.order_by(*_by_name(Exercise.name, Exercise.id))
                    .limit(limit)
                    .offset(offset)
                )
            )
            groups = await exercise_groups(session, [e.id for e in exercises])
        return Page(
            items=tuple(exercise_row(e, groups[e.id]) for e in exercises),
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_exercise(self, user_id: int, exercise_id: int) -> ExerciseRow | None:
        """None for an unknown exercise and for another user's custom one (both 404)."""
        async with self._sessions() as session:
            exercise = await session.scalar(
                select(Exercise).where(Exercise.id == exercise_id, visible_to(user_id))
            )
            if exercise is None:
                return None
            groups = await exercise_groups(session, [exercise_id])
        return exercise_row(exercise, groups[exercise_id])

    # ------------------------------------------------------------ foods

    async def food_categories(self) -> list[FoodCategoryRow]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(FoodCategory).order_by(
                    *_by_name(FoodCategory.category_name, FoodCategory.id)
                )
            )
            return [FoodCategoryRow(c.id, c.category_name, c.description) for c in rows]

    async def list_foods(
        self,
        user_id: int,
        *,
        custom_only: bool = False,
        q: str | None = None,
        category_id: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Page[FoodRow]:
        """Active database foods and the user's active own foods (`custom_only`: own
        foods only); inactive foods are hidden (api-rules.md Conventions)."""
        query = select(FoodItem).where(
            FoodItem.is_active,
            FoodItem.user_id == user_id if custom_only else food_visible_to(user_id),
        )
        if q:
            query = query.where(FoodItem.name.icontains(q.strip(), autoescape=True))
        if category_id is not None:
            query = query.where(
                exists().where(
                    FoodItemCategory.food_item_id == FoodItem.id,
                    FoodItemCategory.food_category_id == category_id,
                )
            )

        async with self._sessions() as session:
            total = await _count(session, query)
            foods = list(
                await session.scalars(
                    query.order_by(*_by_name(FoodItem.name, FoodItem.id))
                    .limit(limit)
                    .offset(offset)
                )
            )
            rows = await food_rows(session, foods)
        return Page(items=tuple(rows), total=total, limit=limit, offset=offset)

    async def get_food(self, user_id: int, food_id: int) -> FoodRow | None:
        """None for an unknown or inactive food and for another user's own food (the
        detail is 404 for all three, D29)."""
        async with self._sessions() as session:
            food = await session.scalar(
                select(FoodItem).where(
                    FoodItem.id == food_id, FoodItem.is_active, food_visible_to(user_id)
                )
            )
            if food is None:
                return None
            return (await food_rows(session, [food]))[0]

    # ------------------------------------------------------------ eligibility

    async def eligible_exercises(
        self,
        user_id: int,
        *,
        level: DifficultyLevel | None = None,
        equipment: EquipmentType | None = None,
        primary_group_id: int | None = None,
        exclude_ids: Collection[int] = (),
    ) -> list[ExerciseRow]:
        """Exercises the user may do (4.2, 4.3), compound first, then by name (4.9):
        library exercises and the user's own custom ones.

        `level` and `equipment` None mean no limit (4.9 without a profile); the user's
        active injuries always apply. `primary_group_id` and `exclude_ids` serve the
        alternatives of 4.9 (same primary group, not the current exercise and not one
        already in the session). The generator sorts by its own rule (4.6) and reads
        `SqlTrainingPlanStore.catalogue` instead.
        """
        query = select(Exercise).where(visible_to(user_id), ~excluded_by_injury(user_id))
        if level is not None:
            query = query.where(Exercise.difficulty_level <= level)  # enum order
        if equipment is not None:
            query = query.where(Exercise.equipment <= equipment)  # enum order
        if primary_group_id is not None:
            query = query.where(
                exists().where(
                    ExerciseMuscleGroup.exercise_id == Exercise.id,
                    ExerciseMuscleGroup.muscle_group_id == primary_group_id,
                    ExerciseMuscleGroup.is_primary,
                )
            )
        if exclude_ids:
            query = query.where(Exercise.id.not_in(list(exclude_ids)))

        async with self._sessions() as session:
            exercises = list(
                await session.scalars(
                    query.order_by(
                        Exercise.is_compound.desc(), *_by_name(Exercise.name, Exercise.id)
                    )
                )
            )
            groups = await exercise_groups(session, [e.id for e in exercises])
        return [exercise_row(e, groups[e.id]) for e in exercises]

    async def eligible_foods(
        self,
        user_id: int,
        *,
        meal_type: MealType | None = None,
        diet_type: DietType = DietType.OMNIVORE,
    ) -> list[FoodRow]:
        """Foods the user may be planned (5.2), by id (the order of 5.3).

        Database foods only (D29); active; suitable for `meal_type` (None: any meal type,
        for loading every slot at once); vegetarian or vegan when `diet_type` asks; no
        allergen of the user; not in the user's excluded foods.
        """
        query = select(FoodItem).where(
            database_food(),
            FoodItem.is_active,
            ~exists().where(
                FoodItemAllergen.food_item_id == FoodItem.id,
                UserAllergen.allergen_id == FoodItemAllergen.allergen_id,
                UserAllergen.user_id == user_id,
            ),
            ~exists().where(
                UserExcludedFood.food_item_id == FoodItem.id,
                UserExcludedFood.user_id == user_id,
            ),
        )
        if meal_type is not None:
            query = query.where(FoodItem.suitable_meal_types.contains([meal_type]))
        if diet_type == DietType.VEGETARIAN:
            query = query.where(FoodItem.is_vegetarian)
        elif diet_type == DietType.VEGAN:
            query = query.where(FoodItem.is_vegan)

        async with self._sessions() as session:
            foods = list(await session.scalars(query.order_by(FoodItem.id)))
            return await food_rows(session, foods)


# ---------------------------------------------------------------- ownership (D26)


def visible_to(user_id: int) -> ColumnElement[bool]:
    """A library exercise or one of the user's custom exercises."""
    return or_(Exercise.user_id.is_(None), Exercise.user_id == user_id)


def food_visible_to(user_id: int) -> ColumnElement[bool]:
    """A database food or one of the user's own foods (D29)."""
    return or_(FoodItem.user_id.is_(None), FoodItem.user_id == user_id)


def database_food() -> ColumnElement[bool]:
    """A database food, never an own one (D29: generator, suggestions, recognition)."""
    return FoodItem.user_id.is_(None)


async def lock_visible_exercises(
    session: AsyncSession, user_id: int, exercise_ids: Collection[int]
) -> bool:
    """D26: True when every id is a library exercise or one of the user's own.

    Run before every write that stores an `exercise_id`, in the same transaction. The
    rows are read FOR KEY SHARE and stay locked until commit: a concurrent delete of a
    custom exercise waits, then finds the new reference and answers "in use", instead
    of this write failing at commit on the deferred foreign key (or the delete winning,
    after which this read finds no row and the write answers "not found").
    """
    ids = set(exercise_ids)
    return await lock_visible_exercise_ids(session, user_id, ids) == ids


async def lock_visible_exercise_ids(
    session: AsyncSession, user_id: int, exercise_ids: Collection[int]
) -> set[int]:
    """The ids among `exercise_ids` that are visible to the user, locked as in
    `lock_visible_exercises`; for writes that name the first invisible one (13.1)."""
    ids = set(exercise_ids)
    if not ids:
        return set()
    found = await session.scalars(
        select(Exercise.id)
        .where(Exercise.id.in_(ids), visible_to(user_id))
        .order_by(Exercise.id)
        .with_for_update(read=True, key_share=True)
    )
    return set(found)


# ---------------------------------------------------------------- helpers


def excluded_by_injury(user_id: int) -> ColumnElement[bool]:
    """4.3: an active injury of the user excludes the exercise when (1) the injury type
    lists it, (2) its primary group is the affected group, or (3) the injury is moderate
    or severe and the affected group is one of its secondary groups. Eligibility filters
    on it; a plan view selects it as `injury_warning` (algorithms.md 13.1).

    TODO(questions.md [B-29] custom-exercise-injuries): a custom exercise has no
    `injury_type_excluded_exercise` rows, so rule 1 never matches it; rules 2 and 3 work
    on its muscle groups as for a library exercise, and no extra rule is added.

    The inner subqueries name `exercise` two levels down, where SQLAlchemy does not
    correlate on its own, hence `correlate(Exercise, Injury)`.
    """
    listed = (
        exists()
        .where(
            InjuryTypeExcludedExercise.injury_type_id == Injury.injury_type_id,
            InjuryTypeExcludedExercise.exercise_id == Exercise.id,
        )
        .correlate(Exercise, Injury)
    )
    trains_affected_group = (
        exists()
        .where(
            ExerciseMuscleGroup.exercise_id == Exercise.id,
            ExerciseMuscleGroup.muscle_group_id == Injury.affected_muscle_group_id,
            or_(ExerciseMuscleGroup.is_primary, Injury.severity.in_(SEVERE_INJURY)),
        )
        .correlate(Exercise, Injury)
    )
    return (
        exists()
        .where(Injury.user_id == user_id, Injury.is_active, or_(listed, trains_affected_group))
        .correlate(Exercise)
    )


def _by_name(name: ColumnElement[str], id_: ColumnElement[int]) -> tuple[ColumnElement, ...]:
    """Case-insensitive name, then the exact name (capitals first), then id."""
    return func.lower(name).collate("C"), name.collate("C"), id_


async def _count(session: AsyncSession, query: Select) -> int:
    return await session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))


async def exercise_groups(
    session: AsyncSession, exercise_ids: list[int]
) -> dict[int, tuple[ExerciseGroupRow, ...]]:
    groups: dict[int, list[ExerciseGroupRow]] = defaultdict(list)
    if exercise_ids:
        rows = await session.execute(
            select(
                ExerciseMuscleGroup.exercise_id,
                MuscleGroup.id,
                MuscleGroup.group_name,
                ExerciseMuscleGroup.is_primary,
            )
            .join(MuscleGroup, MuscleGroup.id == ExerciseMuscleGroup.muscle_group_id)
            .where(ExerciseMuscleGroup.exercise_id.in_(exercise_ids))
            .order_by(
                ExerciseMuscleGroup.exercise_id,
                ExerciseMuscleGroup.is_primary.desc(),
                MuscleGroup.group_name,
            )
        )
        for exercise_id, group_id, name, is_primary in rows:
            groups[exercise_id].append(ExerciseGroupRow(group_id, name, is_primary))
    return {exercise_id: tuple(rows) for exercise_id, rows in groups.items()} | {
        exercise_id: () for exercise_id in exercise_ids if exercise_id not in groups
    }


def exercise_row(exercise: Exercise, groups: tuple[ExerciseGroupRow, ...]) -> ExerciseRow:
    """The one place an `ExerciseRow` is built (list, detail, alternatives, custom writes)."""
    return ExerciseRow(
        id=exercise.id,
        name=exercise.name,
        difficulty_level=exercise.difficulty_level,
        equipment=exercise.equipment,
        is_compound=exercise.is_compound,
        is_bodyweight=exercise.is_bodyweight,
        description=exercise.description,
        instruction=exercise.instruction,
        is_custom=exercise.user_id is not None,
        muscle_groups=groups,
    )


async def food_rows(session: AsyncSession, foods: list[FoodItem]) -> list[FoodRow]:
    """Foods with their categories and allergens; also used for excluded foods (B-06)."""
    ids = [f.id for f in foods]
    categories = await _links(
        session, FoodItemCategory.food_item_id, FoodItemCategory.food_category_id, ids
    )
    allergens = await _links(
        session, FoodItemAllergen.food_item_id, FoodItemAllergen.allergen_id, ids
    )
    return [
        FoodRow(
            id=f.id,
            name=f.name,
            cals_per_100g=f.cals_per_100g,
            protein_per_100g=f.protein_per_100g,
            fat_per_100g=f.fat_per_100g,
            carbs_per_100g=f.carbs_per_100g,
            diet_role=f.diet_role,
            suitable_meal_types=tuple(f.suitable_meal_types),
            is_vegetarian=f.is_vegetarian,
            is_vegan=f.is_vegan,
            default_portion_g=f.default_portion_g,
            min_portion_g=f.min_portion_g,
            max_portion_g=f.max_portion_g,
            portion_step_g=f.portion_step_g,
            category_ids=categories.get(f.id, ()),
            allergen_ids=allergens.get(f.id, ()),
            is_custom=f.user_id is not None,
        )
        for f in foods
    ]


async def _links(
    session: AsyncSession, owner: ColumnElement[int], target: ColumnElement[int], ids: list[int]
) -> dict[int, tuple[int, ...]]:
    """`owner id -> (target ids ascending)` of a link table, for the given owners."""
    links: dict[int, list[int]] = defaultdict(list)
    if ids:
        rows = await session.execute(
            select(owner, target).where(owner.in_(ids)).order_by(owner, target)
        )
        for owner_id, target_id in rows:
            links[owner_id].append(target_id)
    return {owner_id: tuple(targets) for owner_id, targets in links.items()}
