from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, Path, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.api.deps import (
    CurrentUser,
    NoNul,
    get_current_user,
    get_profile_reader,
    get_training_plan_service,
    get_user_repository,
)
from app.core.errors import VALIDATION_ERROR_RESPONSE, AppError, Error, ErrorCode
from app.domain.constants import (
    OWN_EXERCISES_MAX,
    OWN_PLAN_NAME_MAX,
    OWN_REPS_MAX,
    OWN_REPS_MIN,
    OWN_REST_SECONDS_MAX,
    OWN_REST_SECONDS_MIN,
    OWN_SESSION_NAME_MAX,
    OWN_SESSIONS_MAX,
    OWN_SESSIONS_MIN,
    OWN_SETS_MAX,
    OWN_SETS_MIN,
    OWN_WEIGHT_KG_MAX,
    OWN_WEIGHT_KG_MIN,
    TRAINING_DAYS_MAX,
    TRAINING_DAYS_MIN,
    DifficultyLevel,
    Equipment,
    Goal,
)
from app.domain.rounding import round_half_up
from app.services.auth import UserRepository
from app.services.nutrition import ProfileReader
from app.services.training_plans import (
    ExerciseEdit,
    OwnPlanRequest,
    OwnSessionRequest,
    PlannedExerciseIn,
    PlanRequest,
    PlanView,
    SessionExerciseView,
    SessionView,
    TrainingPlanService,
)

router = APIRouter(prefix="/training-plans", tags=["training"])

INT_MAX = 2_147_483_647
PlanId = Annotated[int, Path(ge=1, le=INT_MAX)]


class GenerateTrainingPlanRequest(BaseModel):
    goal: Goal
    num_training_days: Annotated[int, Field(ge=TRAINING_DAYS_MIN, le=TRAINING_DAYS_MAX)]
    experience_level: DifficultyLevel
    equipment: Equipment


class AcceptPlanRequest(BaseModel):
    start_date: date | None = Field(None, description="Defaults to today; end = start + 56 days")


class SessionExerciseOut(BaseModel):
    id: int
    exercise_id: int
    exercise_name: str
    sort_order: int
    planned_sets: int
    planned_reps: int
    planned_weight: float | None = Field(description="kg; null until the baseline workout")
    rest_seconds: int
    original_exercise_id: int | None = Field(
        description="The planned exercise when this one was swapped in (algorithms.md 4.9)"
    )
    injury_warning: bool = Field(
        description="An active injury would exclude the exercise (algorithms.md 13.1)"
    )

    @classmethod
    def of(cls, e: SessionExerciseView) -> "SessionExerciseOut":
        return cls(
            id=e.id,
            exercise_id=e.exercise_id,
            exercise_name=e.exercise_name,
            sort_order=e.sort_order,
            planned_sets=e.planned_sets,
            planned_reps=e.planned_reps,
            planned_weight=None if e.planned_weight is None else float(e.planned_weight),
            rest_seconds=e.rest_seconds,
            original_exercise_id=e.original_exercise_id,
            injury_warning=e.injury_warning,
        )


class TrainingSessionOut(BaseModel):
    id: int
    session_order: int
    session_name: str
    day_of_week: int = Field(description="1 = Monday")
    estimated_duration: int = Field(description="minutes")
    exercises: list[SessionExerciseOut]


class TrainingPlanOut(BaseModel):
    id: int
    plan_name: str
    goal: Goal
    num_training_days: int
    experience_level: DifficultyLevel
    equipment: Equipment
    generated_at: datetime
    start_date: date | None
    end_date: date | None
    status: Literal["draft", "active", "archived"]
    source: Literal["generated", "custom"]
    skipped_muscle_groups: list[str]
    sessions: list[TrainingSessionOut]

    @classmethod
    def of(cls, plan: PlanView) -> "TrainingPlanOut":
        return cls(
            id=plan.id,
            plan_name=plan.plan_name,
            goal=plan.goal,
            num_training_days=plan.num_training_days,
            experience_level=plan.experience_level,
            equipment=plan.equipment,
            generated_at=plan.generated_at,
            start_date=plan.start_date,
            end_date=plan.end_date,
            status=plan.status,
            source=plan.source,
            skipped_muscle_groups=list(plan.skipped_muscle_groups),
            sessions=[session_out(s) for s in plan.sessions],
        )


def session_out(s: SessionView) -> TrainingSessionOut:
    return TrainingSessionOut(
        id=s.id,
        session_order=s.session_order,
        session_name=s.session_name,
        day_of_week=s.day_of_week,
        estimated_duration=s.estimated_duration,
        exercises=[SessionExerciseOut.of(e) for e in s.exercises],
    )


def _error(description: str) -> dict:
    return {"model": Error, "description": description}


User = Annotated[CurrentUser, Depends(get_current_user)]
Service = Annotated[TrainingPlanService, Depends(get_training_plan_service)]
UNAUTHORIZED = _error("Missing, expired or invalid token")
NOT_FOUND = _error("No such plan of the user")


# ---------------------------------------------------------------- own plans (B-30, 13.1)

PlanName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=OWN_PLAN_NAME_MAX),
    NoNul,
]
SessionName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=OWN_SESSION_NAME_MAX),
    NoNul,
]
Weekday = Annotated[int, Field(ge=1, le=7, description="1 = Monday")]
Sets = Annotated[int, Field(ge=OWN_SETS_MIN, le=OWN_SETS_MAX)]
Reps = Annotated[int, Field(ge=OWN_REPS_MIN, le=OWN_REPS_MAX)]
Rest = Annotated[int, Field(ge=OWN_REST_SECONDS_MIN, le=OWN_REST_SECONDS_MAX)]
Weight = Annotated[
    float, Field(ge=float(OWN_WEIGHT_KG_MIN), le=float(OWN_WEIGHT_KG_MAX), description="kg")
]
RowId = Annotated[int, Field(ge=1, le=INT_MAX)]


def _kg(weight: float | None) -> Decimal | None:
    return None if weight is None else round_half_up(Decimal(str(weight)), 2)


class PlannedExerciseInput(BaseModel):
    exercise_id: RowId
    planned_sets: Sets
    planned_reps: Reps
    rest_seconds: Rest
    planned_weight: Weight = Field(default=None, description="kg; left out = null (baseline)")

    def planned(self) -> PlannedExerciseIn:
        return PlannedExerciseIn(
            exercise_id=self.exercise_id,
            sets=self.planned_sets,
            reps=self.planned_reps,
            rest_seconds=self.rest_seconds,
            weight=_kg(self.planned_weight),
        )


class PlannedSessionInput(BaseModel):
    session_name: SessionName = Field(default=None, description='Default "Day <k>"')
    day_of_week: Weekday
    # algorithms.md 0 and 13.3: 1-15, so the API never leaves a session empty
    exercises: Annotated[
        list[PlannedExerciseInput], Field(min_length=1, max_length=OWN_EXERCISES_MAX)
    ]

    def request(self) -> OwnSessionRequest:
        return OwnSessionRequest(
            day_of_week=self.day_of_week,
            session_name=self.session_name,
            exercises=tuple(e.planned() for e in self.exercises),
        )


class CreateTrainingPlanRequest(BaseModel):
    plan_name: PlanName = Field(default=None, description='Default "Custom, <n> days per week"')
    goal: Goal = Field(default=None, description="Default: the profile's")
    experience_level: DifficultyLevel = Field(default=None, description="Default: the profile's")
    equipment: Equipment = Field(default=None, description="Default: the profile's")
    sessions: Annotated[
        list[PlannedSessionInput], Field(min_length=OWN_SESSIONS_MIN, max_length=OWN_SESSIONS_MAX)
    ]


class TrainingPlanPatch(BaseModel):
    """At least one field; a field that is sent may not be null."""

    plan_name: PlanName = Field(default=None)
    goal: Goal = Field(default=None)

    @model_validator(mode="after")
    def _some_field(self) -> "TrainingPlanPatch":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        return self


EDIT_PLAN_RESPONSES = {
    **VALIDATION_ERROR_RESPONSE,
    401: UNAUTHORIZED,
    404: NOT_FOUND,
    409: _error("The plan is archived, or the weekday is taken"),
}


@router.post(
    "",
    operation_id="createTrainingPlan",
    summary="Create an own training plan as a draft (FR-P11)",
    status_code=201,
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED},
)
async def create(
    body: CreateTrainingPlanRequest,
    user: User,
    service: Service,
    profiles: Annotated[ProfileReader, Depends(get_profile_reader)],
) -> TrainingPlanOut:
    profile = await profiles.get_profile(user.id)
    request = OwnPlanRequest(
        plan_name=body.plan_name,
        goal=body.goal,
        experience_level=body.experience_level,
        equipment=body.equipment,
        sessions=tuple(s.request() for s in body.sessions),
    )
    plan = await service.create_custom(user.id, request, profile.goal if profile else None)
    return TrainingPlanOut.of(plan)


@router.post(
    "/generate",
    operation_id="generateTrainingPlan",
    summary="Generate a draft training plan (FR-P1, FR-P2, FR-P3)",
    status_code=201,
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED},
)
async def generate(
    body: GenerateTrainingPlanRequest, user: User, service: Service
) -> TrainingPlanOut:
    request = PlanRequest(body.goal, body.num_training_days, body.experience_level, body.equipment)
    return TrainingPlanOut.of(await service.generate(user.id, request))


@router.get(
    "/active",
    operation_id="getActiveTrainingPlan",
    summary="The active training plan",
    responses={401: UNAUTHORIZED, 404: _error("No active plan")},
)
async def get_active(user: User, service: Service) -> TrainingPlanOut:
    return TrainingPlanOut.of(await service.get_active(user.id))


@router.get(
    "/{plan_id:int}",
    operation_id="getTrainingPlan",
    summary="A training plan of the user (draft, active or archived)",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED, 404: NOT_FOUND},
)
async def get_plan(plan_id: PlanId, user: User, service: Service) -> TrainingPlanOut:
    return TrainingPlanOut.of(await service.get(user.id, plan_id))


@router.patch(
    "/{plan_id:int}",
    operation_id="updateTrainingPlan",
    summary="Rename a plan or change its goal (FR-P16)",
    responses=EDIT_PLAN_RESPONSES,
)
async def update_plan(
    plan_id: PlanId, body: TrainingPlanPatch, user: User, service: Service
) -> TrainingPlanOut:
    plan = await service.update_plan(user.id, plan_id, plan_name=body.plan_name, goal=body.goal)
    return TrainingPlanOut.of(plan)


@router.post(
    "/{plan_id:int}/sessions",
    operation_id="addTrainingSession",
    summary="Add a session with its exercises (FR-P16)",
    status_code=201,
    responses=EDIT_PLAN_RESPONSES,
)
async def add_session(
    plan_id: PlanId, body: PlannedSessionInput, user: User, service: Service
) -> TrainingPlanOut:
    return TrainingPlanOut.of(await service.add_session(user.id, plan_id, body.request()))


@router.post(
    "/{plan_id:int}/accept",
    operation_id="acceptTrainingPlan",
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
) -> TrainingPlanOut:
    account = await users.get_by_id(user.id)
    if account is None:
        raise AppError(401, ErrorCode.UNAUTHORIZED, "Unknown user")
    start = body.start_date if body else None
    plan = await service.accept(user.id, plan_id, start, account.timezone, datetime.now(UTC))
    return TrainingPlanOut.of(plan)


sessions_router = APIRouter(tags=["workouts"])
exercises_router = APIRouter(tags=["training"])


class NextSessionOut(BaseModel):
    training_plan_id: int
    date: date
    session: TrainingSessionOut


@sessions_router.get(
    "/sessions/next",
    operation_id="getNextSession",
    summary="Next training session of the active plan",
    responses={401: UNAUTHORIZED, 404: _error("No active plan or no session left")},
)
async def get_next_session(
    user: User,
    service: Service,
    users: Annotated[UserRepository, Depends(get_user_repository)],
) -> NextSessionOut:
    account = await users.get_by_id(user.id)
    if account is None:
        raise AppError(401, ErrorCode.UNAUTHORIZED, "Unknown user")
    plan, session, day = await service.next_session(user.id, account.timezone, datetime.now(UTC))
    return NextSessionOut(training_plan_id=plan.id, date=day, session=session_out(session))


# ---------------------------------------------------------------- plan edits (B-13, FR-A1)

SessionExerciseId = Annotated[int, Path(ge=1, le=INT_MAX)]


class SessionExercisePatchBody(BaseModel):
    """At least one field; a field that is sent may not be null. The ranges of
    algorithms.md 0 "Own plans" apply to plans of either source (B-30)."""

    planned_sets: Sets = Field(default=None)
    planned_reps: Reps = Field(default=None)
    planned_weight: Weight = Field(default=None)
    rest_seconds: Rest = Field(default=None)

    @model_validator(mode="after")
    def _some_field(self) -> "SessionExercisePatchBody":
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        return self


class SwapBody(BaseModel):
    exercise_id: int = Field(ge=1, le=INT_MAX)


class SessionExerciseMergeInput(BaseModel):
    """`planned_weight` left out keeps the stored weight of an entry with an id; null clears
    it (api-rules.md "Own plans"), hence model_fields_set."""

    id: RowId = Field(default=None, description="A planned exercise of this session")
    exercise_id: RowId
    planned_sets: Sets
    planned_reps: Reps
    rest_seconds: Rest
    planned_weight: Weight | None = None

    def edit(self) -> ExerciseEdit:
        return ExerciseEdit(
            exercise_id=self.exercise_id,
            sets=self.planned_sets,
            reps=self.planned_reps,
            rest_seconds=self.rest_seconds,
            weight=_kg(self.planned_weight),
            weight_given="planned_weight" in self.model_fields_set,
            id=self.id,
        )


class SessionExercisesInput(BaseModel):
    # algorithms.md 0 and 13.3: 1-15, so the API never leaves a session empty
    exercises: Annotated[
        list[SessionExerciseMergeInput], Field(min_length=1, max_length=OWN_EXERCISES_MAX)
    ]


EDIT_RESPONSES = {
    **VALIDATION_ERROR_RESPONSE,
    401: UNAUTHORIZED,
    404: _error("No such session exercise of the user"),
    409: _error("The plan is archived"),
}


@exercises_router.patch(
    "/session-exercises/{session_exercise_id}",
    operation_id="updateSessionExercise",
    summary="Edit sets, reps, rest or weight of a planned exercise (FR-A1)",
    responses=EDIT_RESPONSES,
)
async def update_session_exercise(
    session_exercise_id: SessionExerciseId,
    body: SessionExercisePatchBody,
    user: User,
    service: Service,
) -> SessionExerciseOut:
    changes = {f: getattr(body, f) for f in body.model_fields_set}
    if "planned_weight" in changes:
        changes["planned_weight"] = _kg(changes["planned_weight"])
    return SessionExerciseOut.of(
        await service.update_session_exercise(user.id, session_exercise_id, changes)
    )


@exercises_router.put(
    "/session-exercises/{session_exercise_id}/swap",
    operation_id="swapSessionExercise",
    summary="Swap an exercise for an alternative (FR-A1)",
    responses=EDIT_RESPONSES,
)
async def swap_session_exercise(
    session_exercise_id: SessionExerciseId, body: SwapBody, user: User, service: Service
) -> SessionExerciseOut:
    return SessionExerciseOut.of(await service.swap(user.id, session_exercise_id, body.exercise_id))


# ---------------------------------------------------------------- structural edits (B-30, 13.3)

TrainingSessionId = Annotated[int, Path(ge=1, le=INT_MAX)]
SESSION_EDIT_RESPONSES = {
    **VALIDATION_ERROR_RESPONSE,
    401: UNAUTHORIZED,
    404: _error("No such session of the user"),
    409: _error("The plan is archived, or this is its last session"),
}


@exercises_router.delete(
    "/training-sessions/{training_session_id}",
    operation_id="deleteTrainingSession",
    summary="Delete a session (FR-P16)",
    status_code=204,
    response_class=Response,
    responses=SESSION_EDIT_RESPONSES,
)
async def delete_session(
    training_session_id: TrainingSessionId, user: User, service: Service
) -> Response:
    await service.delete_session(user.id, training_session_id)
    return Response(status_code=204)


@exercises_router.put(
    "/training-sessions/{training_session_id}/exercises",
    operation_id="replaceSessionExercises",
    summary="Replace a session's exercise list, merged by id (FR-P16)",
    responses=SESSION_EDIT_RESPONSES,
)
async def replace_session_exercises(
    training_session_id: TrainingSessionId,
    body: SessionExercisesInput,
    user: User,
    service: Service,
) -> TrainingPlanOut:
    entries = [e.edit() for e in body.exercises]
    return TrainingPlanOut.of(
        await service.replace_exercises(user.id, training_session_id, entries)
    )
