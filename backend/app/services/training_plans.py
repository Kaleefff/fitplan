"""Training plans: generate a draft, read, accept (B-11; FR-P1, FR-P2, FR-P3, FR-P7).

The plan itself comes from `app/domain/training.py` (algorithms.md section 4); this
module loads its inputs and stores its result. Generation and acceptance take the
user's row lock, so two requests of one user never interleave.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Protocol
from zoneinfo import ZoneInfo

from app.core.errors import AppError, ErrorCode
from app.domain.constants import (
    PLAN_DURATION_DAYS,
    SWAP_ABOVE_LEVEL,
    SWAP_ALREADY_IN_SESSION,
    SWAP_EXCLUDED_BY_INJURY,
    SWAP_NEEDS_EQUIPMENT,
    SWAP_OTHER_MUSCLE_GROUP,
    SWAP_SAME_EXERCISE,
    SWAP_UNKNOWN_EXERCISE,
    DifficultyLevel,
    Equipment,
    Goal,
)
from app.domain.schedule import ScheduledSession, next_session
from app.domain.training import (
    ActiveInjury,
    ExerciseInfo,
    GeneratedPlan,
    InsufficientExercisesError,
    generate_training_plan,
    swap_problems,
)


@dataclass(frozen=True)
class PlanRequest:
    goal: Goal
    num_training_days: int
    experience_level: DifficultyLevel
    equipment: Equipment


@dataclass(frozen=True)
class SessionExerciseView:
    id: int
    exercise_id: int
    exercise_name: str
    sort_order: int
    planned_sets: int
    planned_reps: int
    planned_weight: Decimal | None
    rest_seconds: int
    original_exercise_id: int | None  # the planned exercise before a swap (4.9)
    injury_warning: bool = False  # 13.1: an active injury excludes it (4.3 rules 1-3)


@dataclass(frozen=True)
class SessionView:
    id: int
    session_order: int
    session_name: str
    day_of_week: int
    estimated_duration: int
    exercises: tuple[SessionExerciseView, ...]


@dataclass(frozen=True)
class PlanView:
    id: int
    plan_name: str
    goal: str
    num_training_days: int
    experience_level: str
    equipment: str
    generated_at: datetime
    start_date: date | None
    end_date: date | None
    status: str
    skipped_muscle_groups: tuple[str, ...]
    sessions: tuple[SessionView, ...]
    source: str = "generated"  # D28: "generated" or "custom" (an own plan, FR-P11)


@dataclass(frozen=True)
class SwapContext:
    """What 4.9 checks a swap of a session exercise against."""

    exercise_id: int  # the exercise now in the slot
    original_exercise_id: int | None  # the planned one, when the slot was swapped
    plan_status: str
    experience_level: DifficultyLevel  # the plan's snapshot
    equipment: Equipment  # the plan's snapshot
    session_exercise_ids: frozenset[int]  # every exercise in the session, current included


# ---------------------------------------------------------------- own plans (D28, 13)


class PlanWriteError(StrEnum):
    """Why a store write of an own plan or a structural edit stored nothing (13.1-13.3).
    The service maps them: NOT_FOUND 404; ARCHIVED, LAST_SESSION, WEEKDAY_TAKEN 409; the
    rest 422 `validation_error` with this value as `details[].code`."""

    NOT_FOUND = "not_found"  # no such plan or session of this user
    ARCHIVED = "archived"
    UNKNOWN_EXERCISE = "unknown_exercise"
    UNKNOWN_FOOD = "unknown_food"
    DUPLICATE = "duplicate"
    UNKNOWN_ID = "unknown_id"
    LAST_SESSION = "last_session"
    WEEKDAY_TAKEN = "weekday_taken"
    EMPTY_PLAN = "empty_plan"
    TOO_LARGE = "too_large"


@dataclass(frozen=True)
class Rejected:
    error: PlanWriteError
    # body path of the offending value, e.g. ("sessions", 1, "exercises", 0, "exercise_id")
    at: tuple[str | int, ...] = ()


@dataclass(frozen=True)
class PlannedExerciseIn:
    """One planned exercise with final values; `id` names an existing row (13.3 merge)."""

    exercise_id: int
    sets: int
    reps: int
    rest_seconds: int
    weight: Decimal | None  # None stores NULL (baseline, algorithms.md 6)
    id: int | None = None


@dataclass(frozen=True)
class CustomSessionIn:
    day_of_week: int
    session_name: str
    exercises: tuple[PlannedExerciseIn, ...]


@dataclass(frozen=True)
class CustomPlanIn:
    """13.1 with the defaults already applied by the service."""

    plan_name: str
    goal: Goal
    experience_level: DifficultyLevel
    equipment: Equipment
    sessions: tuple[CustomSessionIn, ...]


class TrainingPlanStore(Protocol):
    """Every call of one unit of work runs in the same transaction."""

    async def lock_user(self, user_id: int) -> None: ...

    async def catalogue(self, user_id: int, *, include_custom: bool) -> list[ExerciseInfo]:
        """Library exercises, plus the user's own custom ones when `include_custom` (D26)."""
        ...

    async def active_injuries(self, user_id: int) -> list[ActiveInjury]: ...

    async def replace_draft(
        self, user_id: int, request: PlanRequest, plan: GeneratedPlan
    ) -> int | None:
        """The new draft's id; None, with nothing written, when a planned exercise is not
        visible to the user (D26)."""
        ...

    async def get_plan(self, user_id: int, plan_id: int) -> PlanView | None: ...

    async def get_active(self, user_id: int) -> PlanView | None: ...

    async def activate(self, user_id: int, plan_id: int, start: date, end: date) -> None: ...

    async def lock_session(self, user_id: int, session_id: int) -> tuple[int, str] | None:
        """(plan id, plan status) of the user's session, locked; None if not theirs."""
        ...

    async def weekday_taken(self, plan_id: int, session_id: int, day_of_week: int) -> bool: ...

    async def set_weekday(self, session_id: int, day_of_week: int) -> None: ...

    async def workout_days(self, session_ids: list[int], since: date) -> set[tuple[int, date]]:
        """(session id, log date) of the live workouts of these sessions from `since`."""
        ...

    async def swap_context(
        self, user_id: int, session_exercise_id: int, *, lock: bool = False
    ) -> SwapContext | None:
        """The plan snapshot and session of the user's session exercise; None if not theirs.
        `lock` takes the plan's row lock, as for every change of a plan."""
        ...

    async def set_session_exercise(self, session_exercise_id: int, values: dict) -> bool:
        """Writes the given `session_exercise` columns; False, with nothing written, when
        `exercise_id` or `original_exercise_id` is not visible to the plan's owner (D26)."""
        ...

    async def session_exercise(self, session_exercise_id: int) -> SessionExerciseView: ...

    async def profile_limits(self, user_id: int) -> tuple[DifficultyLevel, Equipment] | None:
        """The profile's experience level and equipment; None without a profile."""
        ...

    # Own plans and structural edits (13.1, 13.3). Call `lock_user` first. Each write
    # checks owner and status, then references, and writes nothing when it rejects.

    async def create_custom_draft(self, user_id: int, plan: CustomPlanIn) -> int | Rejected:
        """The new draft's id (source custom), replacing the previous draft (4.8)."""
        ...

    async def add_session(
        self, user_id: int, plan_id: int, day_of_week: int, session_name: str
    ) -> int | Rejected:
        """The new, empty session's id."""
        ...

    async def delete_session(self, user_id: int, session_id: int) -> Rejected | None: ...

    async def rename_session(
        self, user_id: int, session_id: int, session_name: str
    ) -> Rejected | None: ...

    async def set_plan_fields(
        self, user_id: int, plan_id: int, plan_name: str, goal: Goal
    ) -> Rejected | None: ...

    async def replace_session_exercises(
        self, user_id: int, session_id: int, entries: Sequence[PlannedExerciseIn]
    ) -> Rejected | None:
        """The session's whole list, merged by id (13.3)."""
        ...

    async def renumber_sessions(self, plan_id: int) -> None:
        """`num_training_days`, `session_order` and `estimated_duration` from the rows,
        after a move (`set_weekday`) or a `set_session_exercise`."""
        ...


TrainingPlanUnitOfWork = Callable[[], AbstractAsyncContextManager[TrainingPlanStore]]


SWAP_MESSAGES = {
    SWAP_UNKNOWN_EXERCISE: "No such exercise",
    SWAP_SAME_EXERCISE: "The exercise is already in this slot",
    SWAP_OTHER_MUSCLE_GROUP: "The exercise trains another main muscle group",
    SWAP_ALREADY_IN_SESSION: "The exercise is already in this session",
    SWAP_ABOVE_LEVEL: "The exercise is above the plan's level",
    SWAP_NEEDS_EQUIPMENT: "The exercise needs more equipment than the plan has",
    SWAP_EXCLUDED_BY_INJURY: "The exercise is excluded by an active injury",
}


class TrainingPlanService:
    def __init__(self, unit_of_work: TrainingPlanUnitOfWork) -> None:
        self._unit_of_work = unit_of_work

    async def generate(self, user_id: int, request: PlanRequest) -> PlanView:
        """4.8: a new draft replaces the previous one; on 422 nothing is stored."""
        async with self._unit_of_work() as store:
            await store.lock_user(user_id)
            try:
                plan = generate_training_plan(
                    request.goal,
                    request.num_training_days,
                    request.experience_level,
                    request.equipment,
                    await store.active_injuries(user_id),
                    # TODO(questions.md [B-29] custom-exercise-generator): proposed default,
                    # the generator plans library exercises only
                    await store.catalogue(user_id, include_custom=False),
                )
            except InsufficientExercisesError as error:
                raise AppError(
                    422,
                    ErrorCode.INSUFFICIENT_EXERCISES,
                    "Not enough eligible exercises for this plan",
                    error.details,
                ) from None
            plan_id = await store.replace_draft(user_id, request, plan)
            if plan_id is None:  # library exercises only, so only a broken invariant
                raise AppError(409, ErrorCode.CONFLICT, "The exercise catalogue changed")
            return await store.get_plan(user_id, plan_id)

    async def get(self, user_id: int, plan_id: int) -> PlanView:
        async with self._unit_of_work() as store:
            plan = await store.get_plan(user_id, plan_id)
        if plan is None:
            raise AppError(404, ErrorCode.NOT_FOUND, "Not found")
        return plan

    async def get_active(self, user_id: int) -> PlanView:
        async with self._unit_of_work() as store:
            plan = await store.get_active(user_id)
        if plan is None:
            raise AppError(404, ErrorCode.NOT_FOUND, "No active training plan")
        return plan

    async def accept(
        self, user_id: int, plan_id: int, start: date | None, timezone: str, now: datetime
    ) -> PlanView:
        """4.8: only a draft; archives the active plan; end = start + 56 days."""
        async with self._unit_of_work() as store:
            await store.lock_user(user_id)
            plan = await store.get_plan(user_id, plan_id)
            if plan is None:
                raise AppError(404, ErrorCode.NOT_FOUND, "Not found")
            if plan.status != "draft":
                raise AppError(409, ErrorCode.CONFLICT, f"The plan is {plan.status}, not a draft")
            start = start or now.astimezone(ZoneInfo(timezone)).date()
            await store.activate(user_id, plan_id, start, start + timedelta(PLAN_DURATION_DAYS))
            return await store.get_plan(user_id, plan_id)

    async def next_session(
        self, user_id: int, timezone: str, now: datetime
    ) -> tuple[PlanView, SessionView, date]:
        """api-rules.md "Plans": GET /sessions/next; 404 without an active plan or a date."""
        today = now.astimezone(ZoneInfo(timezone)).date()
        async with self._unit_of_work() as store:
            plan = await store.get_active(user_id)
            if plan is not None:
                done = await store.workout_days([s.id for s in plan.sessions], today)
        if plan is None:
            raise AppError(404, ErrorCode.NOT_FOUND, "No active training plan")
        found = next_session(
            [ScheduledSession(s.id, s.session_order, s.day_of_week) for s in plan.sessions],
            plan.start_date,
            plan.end_date,
            today,
            done,
        )
        if found is None:
            raise AppError(404, ErrorCode.NOT_FOUND, "No session left in the active plan")
        scheduled, day = found
        return plan, next(s for s in plan.sessions if s.id == scheduled.id), day

    async def update_session_exercise(
        self, user_id: int, session_exercise_id: int, changes: dict
    ) -> SessionExerciseView:
        """api-rules.md "Plans": sets, reps, rest and weight of a draft or active plan; an
        archived plan is 409."""
        async with self._unit_of_work() as store:
            await self._editable(store, user_id, session_exercise_id)
            await store.set_session_exercise(session_exercise_id, changes)
            return await store.session_exercise(session_exercise_id)

    async def swap(
        self, user_id: int, session_exercise_id: int, exercise_id: int
    ) -> SessionExerciseView:
        """4.9: keeps sets, reps, rest and weight; stores the planned exercise in
        `original_exercise_id`, and swapping back to it clears it."""
        async with self._unit_of_work() as store:
            context = await self._editable(store, user_id, session_exercise_id)
            # 4.9 with FR-P10: the user's own custom exercises may replace a planned one
            catalogue = {e.id: e for e in await store.catalogue(user_id, include_custom=True)}
            problems = swap_problems(
                catalogue[context.exercise_id],
                catalogue.get(exercise_id),
                context.session_exercise_ids,
                context.experience_level,
                context.equipment,
                await store.active_injuries(user_id),
            )
            if problems:
                raise AppError(
                    422,
                    ErrorCode.INVALID_SWAP,
                    "The exercise cannot replace this one",
                    [
                        {"field": "body.exercise_id", "code": code, "message": SWAP_MESSAGES[code]}
                        for code in problems
                    ],
                )
            original = context.original_exercise_id or context.exercise_id
            stored = await store.set_session_exercise(
                session_exercise_id,
                {
                    "exercise_id": exercise_id,
                    "original_exercise_id": None if exercise_id == original else original,
                },
            )
            if not stored:  # a custom exercise deleted since the check (D26)
                code = SWAP_UNKNOWN_EXERCISE
                raise AppError(
                    422,
                    ErrorCode.INVALID_SWAP,
                    "The exercise cannot replace this one",
                    [{"field": "body.exercise_id", "code": code, "message": SWAP_MESSAGES[code]}],
                )
            return await store.session_exercise(session_exercise_id)

    @staticmethod
    async def _editable(
        store: TrainingPlanStore, user_id: int, session_exercise_id: int
    ) -> SwapContext:
        context = await store.swap_context(user_id, session_exercise_id, lock=True)
        if context is None:
            raise AppError(404, ErrorCode.NOT_FOUND, "Not found")
        if context.plan_status == "archived":
            raise AppError(409, ErrorCode.CONFLICT, "The plan is archived")
        return context

    async def move_session(self, user_id: int, session_id: int, day_of_week: int) -> SessionView:
        """api-rules.md "Plans": a weekday already used in the plan is 409; an archived plan
        cannot change (409, as for its exercises; questions.md, B-14)."""
        async with self._unit_of_work() as store:
            found = await store.lock_session(user_id, session_id)
            if found is None:
                raise AppError(404, ErrorCode.NOT_FOUND, "Not found")
            plan_id, status = found
            if status == "archived":
                raise AppError(409, ErrorCode.CONFLICT, "The plan is archived")
            if await store.weekday_taken(plan_id, session_id, day_of_week):
                raise AppError(
                    409,
                    ErrorCode.CONFLICT,
                    "Another session of the plan is on that weekday",
                    [
                        {
                            "field": "body.day_of_week",
                            "code": "conflict",
                            "message": "Another session of the plan is on that weekday",
                        }
                    ],
                )
            await store.set_weekday(session_id, day_of_week)
            plan = await store.get_plan(user_id, plan_id)
        return next(s for s in plan.sessions if s.id == session_id)
