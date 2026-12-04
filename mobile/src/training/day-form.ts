import type { ApiError } from '@/api/errors';
import type { components } from '@/api/schema';
import type { Exercise } from '@/exercises/exercise-api';
import { parseNumber } from '@/profile/validation';
import type {
  PlannedExerciseInput,
  PlannedSessionInput,
  SessionExerciseMergeInput,
  TrainingSession,
} from '@/training/training-api';
import { WEEKDAYS } from '@/utils/dates';

type Goal = components['schemas']['Goal'];
type Level = components['schemas']['DifficultyLevel'];

// algorithms.md 0 "Own plans"; the same ranges apply to PATCH /session-exercises of any plan
export const SETS_RANGE = { min: 1, max: 10 };
export const REPS_RANGE = { min: 1, max: 100 };
export const REST_RANGE = { min: 0, max: 600 };
export const MAX_WEIGHT = 999.99;
export const MAX_EXERCISES = 15;
export const MAX_DAYS = 7;
// TrainingSessionPatch / TrainingPlanPatch
export const DAY_NAME_MAX = 30;
export const PLAN_NAME_MAX = 45;

/** A planned exercise while the user edits a day: the numbers stay text until they are checked */
export type ExerciseRow = {
  /** Stable key of the row on the screen */
  key: string;
  /** The planned exercise it edits; absent for a new row */
  id?: number;
  exercise_id: number;
  name: string;
  sets: string;
  reps: string;
  rest: string;
  weight: string;
  /** The weight stored on the server: a weight the user did not touch is not sent again */
  storedWeight: number | null;
  /** The exercise may strain an active injury (algorithms.md 4.3); never blocks */
  injuryWarning: boolean;
};

/** One training day of the form: a weekday, an optional name and 1–15 exercises */
export type DayForm = { key: string; id?: number; day: number | null; name: string; rows: ExerciseRow[] };

export type RowErrors = Partial<Record<'sets' | 'reps' | 'rest' | 'weight', string>>;
export type DayErrors = { day?: string; name?: string; rows?: string; byRow: Record<string, RowErrors> };

let lastKey = 0;
const newKey = () => `new-${++lastKey}`;

// algorithms.md 4.7: sets, reps and rest the generator uses for the goal, so an own plan starts alike
const PRESCRIPTION: Record<Goal, { compound: [number, number, number]; isolation: [number, number, number] }> = {
  strength: { compound: [5, 5, 180], isolation: [3, 8, 90] },
  muscle_gain: { compound: [4, 8, 120], isolation: [3, 12, 75] },
  weight_loss: { compound: [3, 12, 60], isolation: [3, 15, 45] },
  maintenance: { compound: [3, 10, 90], isolation: [2, 12, 60] },
  general_fitness: { compound: [3, 10, 75], isolation: [2, 12, 60] },
  endurance: { compound: [3, 15, 45], isolation: [2, 20, 30] },
};

/** A new row for a picked exercise, filled in as 4.7 would (beginners one set fewer, at least 2) */
export function newRow(exercise: Exercise, goal: Goal, level: Level | null): ExerciseRow {
  const [sets, reps, rest] = PRESCRIPTION[goal][exercise.is_compound ? 'compound' : 'isolation'];
  return {
    key: newKey(),
    exercise_id: exercise.id,
    name: exercise.name,
    sets: String(level === 'beginner' ? Math.max(2, sets - 1) : sets),
    reps: String(reps),
    rest: String(rest),
    weight: '',
    storedWeight: null,
    injuryWarning: false,
  };
}

/** The saved day as the form, its exercises in plan order */
export function dayOfSession(session: TrainingSession): DayForm {
  return {
    key: `session-${session.id}`,
    id: session.id,
    day: session.day_of_week,
    name: session.session_name,
    rows: [...session.exercises]
      .sort((a, b) => a.sort_order - b.sort_order)
      .map((exercise) => ({
        key: `exercise-${exercise.id}`,
        id: exercise.id,
        exercise_id: exercise.exercise_id,
        name: exercise.exercise_name,
        sets: String(exercise.planned_sets),
        reps: String(exercise.planned_reps),
        rest: String(exercise.rest_seconds),
        weight: exercise.planned_weight === null ? '' : String(exercise.planned_weight),
        storedWeight: exercise.planned_weight,
        injuryWarning: exercise.injury_warning,
      })),
  };
}

export const emptyDay = (day: number | null): DayForm => ({ key: newKey(), day, name: '', rows: [] });

/** The first weekday not used yet, or null when all seven are */
export const firstFreeDay = (used: number[]) => [1, 2, 3, 4, 5, 6, 7].find((day) => !used.includes(day)) ?? null;

/** "Monday" or "Training day" before a weekday is chosen */
export const dayTitle = (form: DayForm) => (form.day ? WEEKDAYS[form.day] : 'Training day');

export function moveRow(rows: ExerciseRow[], index: number, by: -1 | 1): ExerciseRow[] {
  const target = index + by;
  if (target < 0 || target >= rows.length) return rows;
  const next = [...rows];
  [next[index], next[target]] = [next[target], next[index]];
  return next;
}

function checkWhole(text: string, { min, max }: { min: number; max: number }): string | undefined {
  const value = parseNumber(text);
  if (value === null || !Number.isInteger(value)) return 'Enter a whole number.';
  if (value < min || value > max) return `Enter a number from ${min} to ${max}.`;
  return undefined;
}

/** Errors of one row; an empty weight is allowed: the first workout sets it (algorithms.md 6) */
export function checkRow(row: ExerciseRow): RowErrors {
  const errors: RowErrors = {
    sets: checkWhole(row.sets, SETS_RANGE),
    reps: checkWhole(row.reps, REPS_RANGE),
    rest: checkWhole(row.rest, REST_RANGE),
  };
  const weight = row.weight.trim();
  if (weight) {
    const value = parseNumber(weight);
    if (value === null || value > MAX_WEIGHT || !/^\d+([.,]\d{1,2})?$/.test(weight)) {
      errors.weight = `Enter a weight from 0 to ${MAX_WEIGHT} kg, at most 2 decimals.`;
    }
  }
  return Object.fromEntries(Object.entries(errors).filter(([, error]) => error)) as RowErrors;
}

/** Errors of a day; `nameRequired` for a saved day, whose name can be changed but not removed */
export function checkDay(form: DayForm, nameRequired = false): DayErrors {
  const errors: DayErrors = { byRow: {} };
  if (form.day === null) errors.day = 'Choose a weekday.';
  const name = form.name.trim();
  if (nameRequired && !name) errors.name = 'Enter a name.';
  if (name.length > DAY_NAME_MAX) errors.name = `At most ${DAY_NAME_MAX} characters.`;
  if (form.rows.length === 0) errors.rows = 'Add at least one exercise.';
  if (form.rows.length > MAX_EXERCISES) errors.rows = `At most ${MAX_EXERCISES} exercises a day.`;
  for (const row of form.rows) {
    const rowErrors = checkRow(row);
    if (Object.keys(rowErrors).length > 0) errors.byRow[row.key] = rowErrors;
  }
  return errors;
}

export const hasErrors = (errors: DayErrors) =>
  Boolean(errors.day || errors.name || errors.rows || Object.keys(errors.byRow).length > 0);

function plannedValues(row: ExerciseRow) {
  return {
    exercise_id: row.exercise_id,
    planned_sets: parseNumber(row.sets)!,
    planned_reps: parseNumber(row.reps)!,
    rest_seconds: parseNumber(row.rest)!,
  };
}

const weightOf = (row: ExerciseRow) => (row.weight.trim() ? parseNumber(row.weight) : null);

/** A checked row as POST /training-plans and POST …/sessions take it; no weight = the first workout sets it */
export function toPlannedExercise(row: ExerciseRow): PlannedExerciseInput {
  const weight = weightOf(row);
  return { ...plannedValues(row), ...(weight === null ? {} : { planned_weight: weight }) };
}

/** A checked day as a new session; an empty name takes the server's "Day <k>" */
export function toPlannedSession(form: DayForm): PlannedSessionInput {
  const name = form.name.trim();
  return {
    day_of_week: form.day!,
    ...(name ? { session_name: name } : {}),
    exercises: form.rows.map(toPlannedExercise),
  };
}

/**
 * The rows as PUT /training-sessions/{id}/exercises takes them (merged by id). A kept row whose weight
 * was not changed leaves it out, so the weight the plan adapted to meanwhile stays (api-rules.md Own plans);
 * a cleared weight is sent as null.
 */
export function toMergeInputs(rows: ExerciseRow[]): SessionExerciseMergeInput[] {
  return rows.map((row) => {
    const weight = weightOf(row);
    const entry: SessionExerciseMergeInput = { ...(row.id ? { id: row.id } : {}), ...plannedValues(row) };
    if (row.id === undefined) {
      return weight === null ? entry : { ...entry, planned_weight: weight };
    }
    return weight === row.storedWeight ? entry : { ...entry, planned_weight: weight };
  });
}

/** Whether the exercise list differs from the saved one (order, exercises or values) */
export function rowsChanged(saved: ExerciseRow[], rows: ExerciseRow[]): boolean {
  return JSON.stringify(toMergeInputs(saved)) !== JSON.stringify(toMergeInputs(rows));
}

/**
 * Text for a 422 of an own plan or a structural edit (api-rules.md Own plans). `details[].field` is the
 * body path, such as body.sessions.1.exercises.0.exercise_id; `days` are the days of the request in
 * order (one day for the session endpoints). Null when the error is not one of these.
 */
export function planSaveMessage(error: ApiError, days: DayForm[]): string | null {
  if (error.status !== 422) return null;
  for (const detail of error.details) {
    const field = detail.field ?? '';
    const sessionMatch = /sessions\.(\d+)/.exec(field);
    const exerciseMatch = /exercises\.(\d+)/.exec(field);
    const day = days[sessionMatch ? Number(sessionMatch[1]) : 0];
    const row = day && exerciseMatch ? day.rows[Number(exerciseMatch[1])] : undefined;
    const where = days.length > 1 && day ? `${dayTitle(day)}: ` : '';
    const exercise = row?.name ?? 'An exercise';
    switch (detail.code) {
      case 'unknown_exercise':
        return `${where}${exercise} is no longer available to you. Remove it and pick another exercise.`;
      case 'duplicate':
        return field.endsWith('day_of_week')
          ? 'Two training days are on the same weekday. Choose another weekday.'
          : `${where}${exercise} is in this day twice. Keep it once.`;
      case 'unknown_id':
        return 'This training day was changed meanwhile. Open it again and repeat your change.';
      case 'empty_plan':
        return 'A training day has no exercises. Add exercises to it or delete the day.';
    }
  }
  return null;
}
