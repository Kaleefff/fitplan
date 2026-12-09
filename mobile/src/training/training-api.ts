import { api, unwrap } from '@/api/client';
import { ApiError } from '@/api/errors';
import type { components } from '@/api/schema';
import { unlessUnreachable } from '@/offline/local-logs';
import { createDraftStore } from '@/plans/draft-store';
import { planMoves } from '@/training/schedule';

type Schemas = components['schemas'];
export type TrainingPlan = Schemas['TrainingPlan'];
export type TrainingSession = Schemas['TrainingSession'];
export type GenerateTrainingPlanRequest = Schemas['GenerateTrainingPlanRequest'];
export type NextSession = Schemas['NextSession'];
export type SessionExercise = TrainingSession['exercises'][number];
export type SessionExercisePatch = Schemas['SessionExercisePatch'];
export type Exercise = Schemas['Exercise'];
export type CreateTrainingPlanRequest = Schemas['CreateTrainingPlanRequest'];
export type PlannedSessionInput = Schemas['PlannedSessionInput'];
export type PlannedExerciseInput = Schemas['PlannedExerciseInput'];
export type SessionExerciseMergeInput = Schemas['SessionExerciseMergeInput'];
export type TrainingPlanPatch = Schemas['TrainingPlanPatch'];
export type TrainingSessionPatch = Schemas['TrainingSessionPatch'];
/** What the plan takes from the profile; the user chooses only the training days */
export type PlanSettings = Pick<GenerateTrainingPlanRequest, 'goal' | 'experience_level' | 'equipment'>;

export const trainingDraft = createDraftStore('fitplan.trainingDraftId');

/** null on 404: the user has no such plan or session */
async function orNullOn404<T>(call: Promise<T>): Promise<T | null> {
  try {
    return await call;
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      return null;
    }
    throw error;
  }
}

export function getActivePlan(): Promise<TrainingPlan | null> {
  return orNullOn404(unwrap(api.GET('/training-plans/active')));
}

export function getNextSession(): Promise<NextSession | null> {
  return orNullOn404(unwrap(api.GET('/sessions/next')));
}

/** The remembered draft, or null when it was accepted, replaced or belongs to nobody */
export async function getDraftPlan(): Promise<TrainingPlan | null> {
  const id = await trainingDraft.get();
  if (id === null) {
    return null;
  }
  let plan: TrainingPlan | null;
  try {
    plan = await orNullOn404(unwrap(api.GET('/training-plans/{plan_id}', { params: { path: { plan_id: id } } })));
  } catch (error) {
    // Offline the draft is not shown (plan changes are online-only); it stays remembered
    unlessUnreachable(error);
    return null;
  }
  if (plan?.status !== 'draft') {
    await trainingDraft.clear();
    return null;
  }
  return plan;
}

/** Throws ApiError 422 `insufficient_exercises` when a required group has no exercise (FR-P3) */
export async function generatePlan(input: GenerateTrainingPlanRequest): Promise<TrainingPlan> {
  const plan = await unwrap(api.POST('/training-plans/generate', { body: input }));
  await trainingDraft.set(plan.id);
  return plan;
}

/** A plan of the user (draft, active or archived), or null on 404 */
export function getPlan(planId: number): Promise<TrainingPlan | null> {
  return orNullOn404(unwrap(api.GET('/training-plans/{plan_id}', { params: { path: { plan_id: planId } } })));
}

/**
 * Saves an own plan as the draft (FR-P11, algorithms.md 13.1); it replaces any draft, as generate does.
 * Goal, level and equipment default to the profile. Throws ApiError 422 `unknown_exercise` / `duplicate`.
 */
export async function createOwnPlan(input: CreateTrainingPlanRequest): Promise<TrainingPlan> {
  const plan = await unwrap(api.POST('/training-plans', { body: input }));
  await trainingDraft.set(plan.id);
  return plan;
}

/** Name or goal of a draft or active plan (FR-P16); archived is 409 */
export function updatePlanDetails(planId: number, changes: TrainingPlanPatch): Promise<TrainingPlan> {
  return unwrap(api.PATCH('/training-plans/{plan_id}', { params: { path: { plan_id: planId } }, body: changes }));
}

/** A new training day with its 1–15 exercises (FR-P16); a weekday already used is 409. Answers the whole plan */
export function addSession(planId: number, session: PlannedSessionInput): Promise<TrainingPlan> {
  return unwrap(
    api.POST('/training-plans/{plan_id}/sessions', { params: { path: { plan_id: planId } }, body: session }),
  );
}

/** Deletes a training day (FR-P16); the plan's last day and an archived plan are 409 */
export async function deleteSession(sessionId: number): Promise<void> {
  await unwrap(
    api.DELETE('/training-sessions/{training_session_id}', { params: { path: { training_session_id: sessionId } } }),
  );
}

/** Renames a training day or moves it to a free weekday (FR-P9, FR-P16). Answers the session alone */
export function updateSession(sessionId: number, changes: TrainingSessionPatch): Promise<TrainingSession> {
  return unwrap(
    api.PATCH('/training-sessions/{training_session_id}', {
      params: { path: { training_session_id: sessionId } },
      body: changes,
    }),
  );
}

/**
 * The whole exercise list of a training day, merged by id (FR-P16, algorithms.md 13.3): an entry with an
 * id keeps that row, one without creates a row, a row left out is deleted. Answers the whole plan.
 */
export function replaceSessionExercises(
  sessionId: number,
  exercises: SessionExerciseMergeInput[],
): Promise<TrainingPlan> {
  return unwrap(
    api.PUT('/training-sessions/{training_session_id}/exercises', {
      params: { path: { training_session_id: sessionId } },
      body: { exercises },
    }),
  );
}

/** Starts today; the previous active plan is archived (FR-P7) */
export async function acceptPlan(planId: number): Promise<TrainingPlan> {
  const plan = await unwrap(api.POST('/training-plans/{plan_id}/accept', { params: { path: { plan_id: planId } } }));
  await trainingDraft.clear();
  return plan;
}

/** The settings of a plan, to generate it again (algorithms.md 4.8) */
export function settingsOf(plan: TrainingPlan): GenerateTrainingPlanRequest {
  return {
    goal: plan.goal,
    num_training_days: plan.num_training_days,
    experience_level: plan.experience_level,
    equipment: plan.equipment,
  };
}

/** Weekdays of the plan's sessions, in session order */
export function weekdaysOf(plan: TrainingPlan): number[] {
  return [...plan.sessions].sort((a, b) => a.session_order - b.session_order).map((s) => s.day_of_week);
}

/**
 * Moves the sessions to the chosen weekdays (FR-P9), one PATCH /training-sessions/{id} each.
 * Works on a draft and on the active plan; an archived plan is 409.
 */
export async function scheduleSessions(plan: TrainingPlan, weekdays: number[]): Promise<TrainingPlan> {
  const sessions = new Map(plan.sessions.map((s) => [s.id, s]));
  for (const { id, day } of planMoves(plan.sessions, weekdays)) {
    const moved = await unwrap(
      api.PATCH('/training-sessions/{training_session_id}', {
        params: { path: { training_session_id: id } },
        body: { day_of_week: day },
      }),
    );
    sessions.set(moved.id, moved);
  }
  return { ...plan, sessions: plan.sessions.map((s) => sessions.get(s.id)!) };
}

/**
 * Generates a new draft with the same settings and weekdays as the given plan (api-rules.md: after
 * injuries change). The weekdays are best effort: when moving fails the draft keeps the split's days.
 */
export async function regenerateLike(plan: TrainingPlan): Promise<TrainingPlan> {
  const draft = await generatePlan(settingsOf(plan));
  try {
    return await scheduleSessions(draft, weekdaysOf(plan));
  } catch {
    return draft;
  }
}

/** Changes sets, reps, weight or rest of a planned exercise; draft or active plan, archived is 409 */
export function editSessionExercise(id: number, changes: SessionExercisePatch): Promise<SessionExercise> {
  return unwrap(
    api.PATCH('/session-exercises/{session_exercise_id}', {
      params: { path: { session_exercise_id: id } },
      body: changes,
    }),
  );
}

/** Exercises that may take the place of a planned one: same main muscle group (algorithms.md 4.9) */
export function getAlternatives(exercise: SessionExercise): Promise<Exercise[]> {
  return unwrap(
    api.GET('/exercises/{exercise_id}/alternatives', {
      params: { path: { exercise_id: exercise.exercise_id }, query: { session_exercise_id: exercise.id } },
    }),
  );
}

/** Keeps sets, reps, rest and weight (FR-A1); an ineligible choice is 422 `invalid_swap` */
export function swapSessionExercise(id: number, exerciseId: number): Promise<SessionExercise> {
  return unwrap(
    api.PUT('/session-exercises/{session_exercise_id}/swap', {
      params: { path: { session_exercise_id: id } },
      body: { exercise_id: exerciseId },
    }),
  );
}

/** The plan with one of its exercises replaced by the server's answer */
export function withExercise(plan: TrainingPlan, updated: SessionExercise): TrainingPlan {
  return {
    ...plan,
    sessions: plan.sessions.map((session) =>
      session.exercises.some((e) => e.id === updated.id)
        ? { ...session, exercises: session.exercises.map((e) => (e.id === updated.id ? updated : e)) }
        : session,
    ),
  };
}
