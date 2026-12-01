"""Training plans and the exercise catalogue: `app.services.training_plans.TrainingPlanStore`.

Own plans and structural edits (DB-17; algorithms.md 13.1, 13.3, D28) keep the derived
values in one place, `_derive`: `num_training_days`, `session_order` (weekday order) and
`estimated_duration` (4.7) are recomputed from the rows after every structural write.

Order columns are rewritten without a unique violation on the way: UNIQUE
(training_plan_id, session_order) and (training_session_id, sort_order) are checked row by
row, and CHECK (> 0) rules out negative placeholders, so the rows that keep their place in
the list are first moved above every final value (+ORDER_OFFSET, one statement), then
written with their final values, and new rows are inserted with theirs.
"""

from collections import defaultdict
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import date

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.enums import DifficultyLevel as DbLevel
from app.db.enums import EquipmentType, GoalType, PlanSource, PlanStatus
from app.db.models import (
    AppUser,
    Exercise,
    ExerciseMuscleGroup,
    Injury,
    InjuryTypeExcludedExercise,
    MuscleGroup,
    SessionExercise,
    TrainingPlan,
    TrainingSession,
    UserProfile,
    WorkoutLog,
)
from app.db.repositories.library import (
    excluded_by_injury,
    lock_visible_exercise_ids,
    lock_visible_exercises,
    visible_to,
)
from app.domain.constants import (
    DURATION_STEP_MINUTES,
    SECONDS_PER_SET,
    SESSION_BASE_SECONDS,
    DifficultyLevel,
    Equipment,
    Goal,
    InjurySeverity,
)
from app.domain.training import ActiveInjury, ExerciseInfo, GeneratedPlan
from app.services.training_plans import (
    CustomPlanIn,
    PlannedExerciseIn,
    PlanRequest,
    PlanView,
    PlanWriteError,
    Rejected,
    SessionExerciseView,
    SessionView,
    SwapContext,
)

# above every stored order: a plan has at most 7 sessions, an own session at most 15
# exercises (algorithms.md 0) and a generated one at most 10, one per main group (4.6)
ORDER_OFFSET = 1000


class SqlTrainingPlanStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_user(self, user_id: int) -> None:
        await self._session.execute(
            select(AppUser.id).where(AppUser.id == user_id).with_for_update()
        )

    async def catalogue(self, user_id: int, *, include_custom: bool) -> list[ExerciseInfo]:
        """Exercises for the generator and the swap check (D26): library exercises, plus
        the user's own custom ones when `include_custom`; never another user's.

        TODO(questions.md [B-29] custom-exercise-generator): the proposed default is that
        the generator passes include_custom=False (custom exercises reach a plan only
        through a manual swap) and the swap passes include_custom=True.
        """
        scope = visible_to(user_id) if include_custom else Exercise.user_id.is_(None)
        groups = defaultdict(lambda: (None, set()))
        rows = await self._session.execute(
            select(
                ExerciseMuscleGroup.exercise_id,
                MuscleGroup.group_name,
                ExerciseMuscleGroup.is_primary,
            )
            .join(MuscleGroup, MuscleGroup.id == ExerciseMuscleGroup.muscle_group_id)
            .join(Exercise, Exercise.id == ExerciseMuscleGroup.exercise_id)
            .where(scope)
        )
        for exercise_id, group, is_primary in rows:
            primary, secondary = groups[exercise_id]
            groups[exercise_id] = (
                (group, secondary) if is_primary else (primary, secondary | {group})
            )
        excluded = defaultdict(set)
        for injury_type_id, exercise_id in await self._session.execute(
            select(
                InjuryTypeExcludedExercise.injury_type_id, InjuryTypeExcludedExercise.exercise_id
            )
            .join(Exercise, Exercise.id == InjuryTypeExcludedExercise.exercise_id)
            .where(scope)
        ):
            excluded[exercise_id].add(injury_type_id)
        exercises = await self._session.scalars(select(Exercise).where(scope).order_by(Exercise.id))
        return [
            ExerciseInfo(
                id=e.id,
                difficulty_level=DifficultyLevel(e.difficulty_level.value),
                equipment=Equipment(e.equipment.value),
                is_compound=e.is_compound,
                primary_group=groups[e.id][0],
                secondary_groups=frozenset(groups[e.id][1]),
                excluded_for_injury_types=frozenset(excluded[e.id]),
            )
            for e in exercises
            if groups[e.id][0] is not None  # an exercise without a primary group is unusable
        ]

    async def active_injuries(self, user_id: int) -> list[ActiveInjury]:
        rows = await self._session.execute(
            select(Injury.injury_type_id, MuscleGroup.group_name, Injury.severity)
            .join(MuscleGroup, MuscleGroup.id == Injury.affected_muscle_group_id)
            .where(Injury.user_id == user_id, Injury.is_active)
        )
        return [
            ActiveInjury(type_id, group, InjurySeverity(severity.value))
            for type_id, group, severity in rows
        ]

    async def replace_draft(
        self, user_id: int, request: PlanRequest, plan: GeneratedPlan
    ) -> int | None:
        """The new draft's id; None, with nothing written, when a planned exercise is not
        visible to the user (D26)."""
        planned_ids = {e.exercise_id for s in plan.sessions for e in s.exercises}
        if not await lock_visible_exercises(self._session, user_id, planned_ids):
            return None
        await self._session.execute(
            delete(TrainingPlan).where(
                TrainingPlan.user_id == user_id, TrainingPlan.status == PlanStatus.DRAFT
            )
        )
        group_ids = dict(
            (
                await self._session.execute(
                    select(MuscleGroup.group_name, MuscleGroup.id).where(
                        MuscleGroup.group_name.in_(plan.skipped_groups)
                    )
                )
            ).all()
        )
        row = TrainingPlan(
            user_id=user_id,
            plan_name=plan.plan_name,
            goal=GoalType(request.goal.value),
            num_training_days=request.num_training_days,
            experience_level=DbLevel(request.experience_level.value),
            equipment=EquipmentType(request.equipment.value),
            skipped_muscle_group_ids=[group_ids[name] for name in plan.skipped_groups],
            status=PlanStatus.DRAFT,
        )
        self._session.add(row)
        await self._session.flush()
        for planned in plan.sessions:
            session = TrainingSession(
                training_plan_id=row.id,
                session_order=planned.session_order,
                session_name=planned.session_name,
                day_of_week=planned.day_of_week,
                estimated_duration=planned.estimated_duration,
            )
            self._session.add(session)
            await self._session.flush()
            self._session.add_all(
                SessionExercise(
                    training_session_id=session.id,
                    exercise_id=e.exercise_id,
                    sort_order=e.sort_order,
                    planned_sets=e.sets,
                    planned_reps=e.reps,
                    planned_weight=None,  # set by the baseline workout (algorithms.md 6)
                    rest_seconds=e.rest_seconds,
                )
                for e in planned.exercises
            )
        await self._session.flush()
        return row.id

    async def get_plan(self, user_id: int, plan_id: int) -> PlanView | None:
        plan = await self._session.scalar(
            select(TrainingPlan).where(TrainingPlan.id == plan_id, TrainingPlan.user_id == user_id)
        )
        return None if plan is None else await self._view(plan)

    async def get_active(self, user_id: int) -> PlanView | None:
        plan = await self._session.scalar(
            select(TrainingPlan).where(
                TrainingPlan.user_id == user_id, TrainingPlan.status == PlanStatus.ACTIVE
            )
        )
        return None if plan is None else await self._view(plan)

    async def activate(self, user_id: int, plan_id: int, start: date, end: date) -> None:
        # archive first: at most one active plan per user (ux_training_plan_one_active)
        await self._session.execute(
            update(TrainingPlan)
            .where(TrainingPlan.user_id == user_id, TrainingPlan.status == PlanStatus.ACTIVE)
            .values(status=PlanStatus.ARCHIVED)
        )
        await self._session.execute(
            update(TrainingPlan)
            .where(TrainingPlan.id == plan_id)
            .values(status=PlanStatus.ACTIVE, start_date=start, end_date=end)
        )

    async def lock_session(self, user_id: int, session_id: int) -> tuple[int, str] | None:
        row = (
            await self._session.execute(
                select(TrainingPlan.id, TrainingPlan.status)
                .join(TrainingSession, TrainingSession.training_plan_id == TrainingPlan.id)
                .where(TrainingSession.id == session_id, TrainingPlan.user_id == user_id)
                .with_for_update(of=TrainingPlan)
            )
        ).first()
        return None if row is None else (row.id, row.status.value)

    async def weekday_taken(self, plan_id: int, session_id: int, day_of_week: int) -> bool:
        other = await self._session.scalar(
            select(TrainingSession.id).where(
                TrainingSession.training_plan_id == plan_id,
                TrainingSession.day_of_week == day_of_week,
                TrainingSession.id != session_id,
            )
        )
        return other is not None

    async def set_weekday(self, session_id: int, day_of_week: int) -> None:
        await self._session.execute(
            update(TrainingSession)
            .where(TrainingSession.id == session_id)
            .values(day_of_week=day_of_week)
        )

    async def workout_days(self, session_ids: list[int], since: date) -> set[tuple[int, date]]:
        rows = await self._session.execute(
            select(WorkoutLog.training_session_id, WorkoutLog.log_date).where(
                WorkoutLog.training_session_id.in_(session_ids),
                WorkoutLog.log_date >= since,
                WorkoutLog.deleted_at.is_(None),
            )
        )
        return {(session_id, day) for session_id, day in rows}

    async def swap_context(
        self, user_id: int, session_exercise_id: int, *, lock: bool = False
    ) -> SwapContext | None:
        query = (
            select(
                SessionExercise.exercise_id,
                SessionExercise.original_exercise_id,
                SessionExercise.training_session_id,
                TrainingPlan.status,
                TrainingPlan.experience_level,
                TrainingPlan.equipment,
            )
            .join(TrainingSession, TrainingSession.id == SessionExercise.training_session_id)
            .join(TrainingPlan, TrainingPlan.id == TrainingSession.training_plan_id)
            .where(SessionExercise.id == session_exercise_id, TrainingPlan.user_id == user_id)
        )
        if lock:
            query = query.with_for_update(of=TrainingPlan)
        row = (await self._session.execute(query)).first()
        if row is None:
            return None
        in_session = await self._session.scalars(
            select(SessionExercise.exercise_id).where(
                SessionExercise.training_session_id == row.training_session_id
            )
        )
        return SwapContext(
            exercise_id=row.exercise_id,
            original_exercise_id=row.original_exercise_id,
            plan_status=row.status.value,
            experience_level=DifficultyLevel(row.experience_level.value),
            equipment=Equipment(row.equipment.value),
            session_exercise_ids=frozenset(in_session),
        )

    async def set_session_exercise(self, session_exercise_id: int, values: dict) -> bool:
        """Writes the given `session_exercise` columns. False, with nothing written, when
        the row does not exist or `exercise_id` / `original_exercise_id` is not visible
        to the plan's owner (D26: the swap stores both)."""
        owner = await self._session.scalar(
            select(TrainingPlan.user_id)
            .join(TrainingSession, TrainingSession.training_plan_id == TrainingPlan.id)
            .join(SessionExercise, SessionExercise.training_session_id == TrainingSession.id)
            .where(SessionExercise.id == session_exercise_id)
        )
        if owner is None:
            return False
        referenced = {
            values[column]
            for column in ("exercise_id", "original_exercise_id")
            if values.get(column) is not None
        }
        if not await lock_visible_exercises(self._session, owner, referenced):
            return False
        result = await self._session.execute(
            update(SessionExercise)
            .where(SessionExercise.id == session_exercise_id)
            .values(**values)
        )
        return result.rowcount == 1

    async def session_exercise(self, session_exercise_id: int) -> SessionExerciseView:
        row, name, owner = (
            await self._session.execute(
                select(SessionExercise, Exercise.name, TrainingPlan.user_id)
                .join(Exercise, Exercise.id == SessionExercise.exercise_id)
                .join(TrainingSession, TrainingSession.id == SessionExercise.training_session_id)
                .join(TrainingPlan, TrainingPlan.id == TrainingSession.training_plan_id)
                .where(SessionExercise.id == session_exercise_id)
                .execution_options(populate_existing=True)
            )
        ).one()
        injury_warning = await self._session.scalar(
            select(excluded_by_injury(owner)).where(Exercise.id == row.exercise_id)
        )
        return _exercise_view(row, name, injury_warning)

    async def profile_limits(self, user_id: int) -> tuple[DifficultyLevel, Equipment] | None:
        row = (
            await self._session.execute(
                select(UserProfile.experience_level, UserProfile.equipment).where(
                    UserProfile.user_id == user_id
                )
            )
        ).first()
        if row is None:
            return None
        return DifficultyLevel(row.experience_level.value), Equipment(row.equipment.value)

    # ------------------------------------------------------------ own plans (13.1, 13.3)

    async def create_custom_draft(self, user_id: int, plan: CustomPlanIn) -> int | Rejected:
        """13.1: the new draft's id, source custom, replacing the previous draft of either
        source (4.8). Weekdays unique and an exercise at most once per session (DUPLICATE),
        every exercise visible to the user (UNKNOWN_EXERCISE, D26); else nothing written."""
        for i, session in enumerate(plan.sessions):
            if session.day_of_week in {s.day_of_week for s in plan.sessions[:i]}:
                return Rejected(PlanWriteError.DUPLICATE, ("sessions", i, "day_of_week"))
            if rejected := _duplicate(session.exercises, ("sessions", i, "exercises")):
                return rejected
        visible = await lock_visible_exercise_ids(
            self._session, user_id, {e.exercise_id for s in plan.sessions for e in s.exercises}
        )
        for i, session in enumerate(plan.sessions):
            for j, entry in enumerate(session.exercises):
                if entry.exercise_id not in visible:
                    at = ("sessions", i, "exercises", j, "exercise_id")
                    return Rejected(PlanWriteError.UNKNOWN_EXERCISE, at)
        await self._session.execute(
            delete(TrainingPlan).where(
                TrainingPlan.user_id == user_id, TrainingPlan.status == PlanStatus.DRAFT
            )
        )
        row = TrainingPlan(
            user_id=user_id,
            plan_name=plan.plan_name,
            goal=GoalType(plan.goal.value),
            num_training_days=len(plan.sessions),
            experience_level=DbLevel(plan.experience_level.value),
            equipment=EquipmentType(plan.equipment.value),
            skipped_muscle_group_ids=[],
            status=PlanStatus.DRAFT,
            source=PlanSource.CUSTOM,
        )
        self._session.add(row)
        await self._session.flush()
        for i, planned in enumerate(plan.sessions, start=1):
            session = TrainingSession(
                training_plan_id=row.id,
                session_order=ORDER_OFFSET + i,  # final values by _derive
                session_name=planned.session_name,
                day_of_week=planned.day_of_week,
                estimated_duration=DURATION_STEP_MINUTES,
            )
            self._session.add(session)
            await self._session.flush()
            self._session.add_all(
                _new_exercise(session.id, k, entry)
                for k, entry in enumerate(planned.exercises, start=1)
            )
        await self._session.flush()
        await self._derive(row.id)
        return row.id

    async def add_session(
        self, user_id: int, plan_id: int, day_of_week: int, session_name: str
    ) -> int | Rejected:
        """13.3: a new, empty session on a free weekday (WEEKDAY_TAKEN otherwise)."""
        if rejected := await self._lock_plan(user_id, plan_id):
            return rejected
        taken = await self._session.scalar(
            select(TrainingSession.id).where(
                TrainingSession.training_plan_id == plan_id,
                TrainingSession.day_of_week == day_of_week,
            )
        )
        if taken is not None:
            return Rejected(PlanWriteError.WEEKDAY_TAKEN, ("day_of_week",))
        last = await self._session.scalar(
            select(func.max(TrainingSession.session_order)).where(
                TrainingSession.training_plan_id == plan_id
            )
        )
        session = TrainingSession(
            training_plan_id=plan_id,
            session_order=(last or 0) + 1,  # free; final value by _derive
            session_name=session_name,
            day_of_week=day_of_week,
            estimated_duration=DURATION_STEP_MINUTES,
        )
        self._session.add(session)
        await self._session.flush()
        await self._derive(plan_id)
        return session.id

    async def delete_session(self, user_id: int, session_id: int) -> Rejected | None:
        """13.3: never the plan's last session (LAST_SESSION). Its exercises go with it:
        their adjustments cascade, workout links become NULL (foreign keys)."""
        found = await self._lock_session(user_id, session_id)
        if isinstance(found, Rejected):
            return found
        plan_id, _ = found
        count = await self._session.scalar(
            select(func.count())
            .select_from(TrainingSession)
            .where(TrainingSession.training_plan_id == plan_id)
        )
        if count == 1:
            return Rejected(PlanWriteError.LAST_SESSION)
        await self._session.execute(delete(TrainingSession).where(TrainingSession.id == session_id))
        await self._derive(plan_id)
        return None

    async def rename_session(
        self, user_id: int, session_id: int, session_name: str
    ) -> Rejected | None:
        found = await self._lock_session(user_id, session_id)
        if isinstance(found, Rejected):
            return found
        await self._session.execute(
            update(TrainingSession)
            .where(TrainingSession.id == session_id)
            .values(session_name=session_name)
        )
        return None

    async def set_plan_fields(
        self, user_id: int, plan_id: int, plan_name: str, goal: Goal
    ) -> Rejected | None:
        if rejected := await self._lock_plan(user_id, plan_id):
            return rejected
        await self._session.execute(
            update(TrainingPlan)
            .where(TrainingPlan.id == plan_id)
            .values(plan_name=plan_name, goal=GoalType(goal.value))
        )
        return None

    async def replace_session_exercises(
        self, user_id: int, session_id: int, entries: Sequence[PlannedExerciseIn]
    ) -> Rejected | None:
        """13.3: the session's whole list, merged by id. An entry with an id updates that
        row of the session (UNKNOWN_ID for any other id) and keeps its id, adjustments and
        workout links; changing its exercise clears `original_exercise_id`. An entry
        without an id is a new row. A row missing from the list is deleted: its
        adjustments cascade, workout links become NULL. A session of an active plan
        cannot become empty (EMPTY_PLAN). `sort_order` follows the list."""
        found = await self._lock_session(user_id, session_id)
        if isinstance(found, Rejected):
            return found
        plan_id, status = found
        if rejected := _duplicate(entries, ("exercises",)):
            return rejected
        current = dict(
            (
                await self._session.execute(
                    select(SessionExercise.id, SessionExercise.exercise_id).where(
                        SessionExercise.training_session_id == session_id
                    )
                )
            ).all()
        )
        for j, entry in enumerate(entries):
            if entry.id is not None and entry.id not in current:
                return Rejected(PlanWriteError.UNKNOWN_ID, ("exercises", j, "id"))
        visible = await lock_visible_exercise_ids(
            self._session, user_id, {e.exercise_id for e in entries}
        )
        for j, entry in enumerate(entries):
            if entry.exercise_id not in visible:
                return Rejected(PlanWriteError.UNKNOWN_EXERCISE, ("exercises", j, "exercise_id"))
        if not entries and status == PlanStatus.ACTIVE:
            return Rejected(PlanWriteError.EMPTY_PLAN, ("exercises",))

        kept = {e.id for e in entries if e.id is not None}
        await self._session.execute(
            delete(SessionExercise).where(
                SessionExercise.training_session_id == session_id,
                SessionExercise.id.not_in(kept),
            )
        )
        if kept:  # out of the way of the final orders (module docstring)
            await self._session.execute(
                update(SessionExercise)
                .where(SessionExercise.id.in_(kept))
                .values(sort_order=SessionExercise.sort_order + ORDER_OFFSET)
            )
        for k, entry in enumerate(entries, start=1):
            if entry.id is None:
                self._session.add(_new_exercise(session_id, k, entry))
                continue
            values = _planned_values(k, entry)
            if entry.exercise_id != current[entry.id]:
                values["original_exercise_id"] = None
            await self._session.execute(
                update(SessionExercise).where(SessionExercise.id == entry.id).values(**values)
            )
        await self._session.flush()
        await self._derive(plan_id)
        return None

    async def renumber_sessions(self, plan_id: int) -> None:
        await self._derive(plan_id)

    async def _lock_plan(self, user_id: int, plan_id: int) -> Rejected | None:
        """Locks the user's plan for a structural edit; NOT_FOUND or ARCHIVED otherwise."""
        status = await self._session.scalar(
            select(TrainingPlan.status)
            .where(TrainingPlan.id == plan_id, TrainingPlan.user_id == user_id)
            .with_for_update()
        )
        if status is None:
            return Rejected(PlanWriteError.NOT_FOUND)
        if status == PlanStatus.ARCHIVED:
            return Rejected(PlanWriteError.ARCHIVED)
        return None

    async def _lock_session(
        self, user_id: int, session_id: int
    ) -> tuple[int, PlanStatus] | Rejected:
        """(plan id, status) of the user's session, plan locked; NOT_FOUND or ARCHIVED."""
        found = await self.lock_session(user_id, session_id)
        if found is None:
            return Rejected(PlanWriteError.NOT_FOUND)
        plan_id, status = found
        if status == PlanStatus.ARCHIVED:
            return Rejected(PlanWriteError.ARCHIVED)
        return plan_id, PlanStatus(status)

    async def _derive(self, plan_id: int) -> None:
        """`num_training_days` = the sessions, `session_order` in weekday order (13.1),
        `estimated_duration` as 4.7, from the rows as they are now."""
        sessions = (
            await self._session.execute(
                select(
                    TrainingSession.id,
                    TrainingSession.session_order,
                    TrainingSession.estimated_duration,
                )
                .where(TrainingSession.training_plan_id == plan_id)
                .order_by(TrainingSession.day_of_week)
            )
        ).all()
        work = dict(
            (
                await self._session.execute(
                    select(
                        SessionExercise.training_session_id,
                        func.sum(
                            SessionExercise.planned_sets
                            * (SECONDS_PER_SET + SessionExercise.rest_seconds)
                        ),
                    )
                    .where(SessionExercise.training_session_id.in_([s.id for s in sessions]))
                    .group_by(SessionExercise.training_session_id)
                )
            ).all()
        )
        reorder = any(s.session_order != k for k, s in enumerate(sessions, start=1))
        if reorder:  # out of the way of the final orders (module docstring)
            await self._session.execute(
                update(TrainingSession)
                .where(TrainingSession.training_plan_id == plan_id)
                .values(session_order=TrainingSession.session_order + ORDER_OFFSET)
            )
        for k, s in enumerate(sessions, start=1):
            minutes = estimated_minutes(int(work.get(s.id, 0)))
            if reorder or s.estimated_duration != minutes:
                await self._session.execute(
                    update(TrainingSession)
                    .where(TrainingSession.id == s.id)
                    .values(session_order=k, estimated_duration=minutes)
                )
        await self._session.execute(
            update(TrainingPlan)
            .where(TrainingPlan.id == plan_id)
            .values(num_training_days=len(sessions))
        )

    async def _view(self, plan: TrainingPlan) -> PlanView:
        await self._session.refresh(plan)  # server defaults and the updates above
        skipped = (
            await self._session.scalars(
                select(MuscleGroup.group_name)
                .where(MuscleGroup.id.in_(plan.skipped_muscle_group_ids))
                .order_by(MuscleGroup.id)
            )
        ).all()
        # populate_existing: the edits above write with UPDATE statements, so rows already
        # in the session would otherwise keep their old orders and durations
        sessions = (
            await self._session.scalars(
                select(TrainingSession)
                .where(TrainingSession.training_plan_id == plan.id)
                .order_by(TrainingSession.session_order)
                .execution_options(populate_existing=True)
            )
        ).all()
        rows = await self._session.execute(
            select(
                SessionExercise,
                Exercise.name,
                excluded_by_injury(plan.user_id).label("injury_warning"),  # 13.1, one query
            )
            .join(Exercise, Exercise.id == SessionExercise.exercise_id)
            .where(SessionExercise.training_session_id.in_([s.id for s in sessions]))
            .order_by(SessionExercise.sort_order)
            .execution_options(populate_existing=True)
        )
        by_session = defaultdict(list)
        for row, name, injury_warning in rows:
            by_session[row.training_session_id].append(_exercise_view(row, name, injury_warning))
        return PlanView(
            id=plan.id,
            plan_name=plan.plan_name,
            goal=plan.goal.value,
            num_training_days=plan.num_training_days,
            experience_level=plan.experience_level.value,
            equipment=plan.equipment.value,
            generated_at=plan.generated_at,
            start_date=plan.start_date,
            end_date=plan.end_date,
            status=plan.status.value,
            skipped_muscle_groups=tuple(skipped),
            sessions=tuple(
                SessionView(
                    id=s.id,
                    session_order=s.session_order,
                    session_name=s.session_name,
                    day_of_week=s.day_of_week,
                    estimated_duration=s.estimated_duration,
                    exercises=tuple(by_session[s.id]),
                )
                for s in sessions
            ),
            source=plan.source.value,
        )


def _exercise_view(row: SessionExercise, name: str, injury_warning: bool) -> SessionExerciseView:
    return SessionExerciseView(
        id=row.id,
        exercise_id=row.exercise_id,
        exercise_name=name,
        sort_order=row.sort_order,
        planned_sets=row.planned_sets,
        planned_reps=row.planned_reps,
        planned_weight=row.planned_weight,
        rest_seconds=row.rest_seconds,
        original_exercise_id=row.original_exercise_id,
        injury_warning=bool(injury_warning),
    )


def estimated_minutes(work_seconds: int) -> int:
    """4.7: 600 s + `work_seconds` (the sum of sets * (45 s + rest)), rounded up to 5 min."""
    step = 60 * DURATION_STEP_MINUTES
    return -(-(SESSION_BASE_SECONDS + work_seconds) // step) * DURATION_STEP_MINUTES


def _duplicate(entries: Sequence[PlannedExerciseIn], at: tuple) -> Rejected | None:
    """13.1: an exercise at most once per session; an existing row listed once."""
    ids: set[int] = set()
    exercises: set[int] = set()
    for j, entry in enumerate(entries):
        if entry.id is not None:
            if entry.id in ids:  # TODO(questions.md [DB-17] repeated-id)
                return Rejected(PlanWriteError.DUPLICATE, (*at, j, "id"))
            ids.add(entry.id)
        if entry.exercise_id in exercises:
            return Rejected(PlanWriteError.DUPLICATE, (*at, j, "exercise_id"))
        exercises.add(entry.exercise_id)
    return None


def _planned_values(sort_order: int, entry: PlannedExerciseIn) -> dict:
    return {
        "exercise_id": entry.exercise_id,
        "sort_order": sort_order,
        "planned_sets": entry.sets,
        "planned_reps": entry.reps,
        "planned_weight": entry.weight,
        "rest_seconds": entry.rest_seconds,
    }


def _new_exercise(session_id: int, sort_order: int, entry: PlannedExerciseIn) -> SessionExercise:
    return SessionExercise(training_session_id=session_id, **_planned_values(sort_order, entry))


class SqlTrainingPlanUnitOfWork:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[SqlTrainingPlanStore]:
        async with self._sessions.begin() as session:
            yield SqlTrainingPlanStore(session)
