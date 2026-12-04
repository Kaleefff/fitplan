import { ApiError } from '@/api/errors';
import type { Exercise } from '@/exercises/exercise-api';
import {
  checkDay,
  checkRow,
  dayOfSession,
  emptyDay,
  firstFreeDay,
  hasErrors,
  moveRow,
  newRow,
  planSaveMessage,
  rowsChanged,
  toMergeInputs,
  toPlannedSession,
  type ExerciseRow,
} from '@/training/day-form';
import type { TrainingSession } from '@/training/training-api';

const exercise = (extra: Partial<Exercise> = {}) =>
  ({ id: 5, name: 'Bench press', is_compound: true, is_custom: false, ...extra }) as Exercise;

const session: TrainingSession = {
  id: 11,
  session_order: 1,
  session_name: 'Push',
  day_of_week: 1,
  estimated_duration: 30,
  exercises: [
    {
      id: 102,
      exercise_id: 7,
      exercise_name: 'Lateral raise',
      sort_order: 2,
      planned_sets: 3,
      planned_reps: 12,
      planned_weight: null,
      rest_seconds: 75,
      original_exercise_id: null,
      injury_warning: true,
    },
    {
      id: 101,
      exercise_id: 5,
      exercise_name: 'Bench press',
      sort_order: 1,
      planned_sets: 4,
      planned_reps: 8,
      planned_weight: 60,
      rest_seconds: 120,
      original_exercise_id: null,
      injury_warning: false,
    },
  ],
};

const row = (extra: Partial<ExerciseRow> = {}): ExerciseRow => ({
  key: 'r',
  exercise_id: 5,
  name: 'Bench press',
  sets: '4',
  reps: '8',
  rest: '120',
  weight: '',
  storedWeight: null,
  injuryWarning: false,
  ...extra,
});

describe('day form of an own plan (FR-P11, FR-P16)', () => {
  it('fills a new exercise as the generator would (algorithms.md 4.7)', () => {
    expect(newRow(exercise(), 'muscle_gain', 'intermediate')).toMatchObject({ sets: '4', reps: '8', rest: '120' });
    expect(newRow(exercise({ is_compound: false }), 'muscle_gain', null)).toMatchObject({
      sets: '3',
      reps: '12',
      rest: '75',
    });
    // Beginners one set fewer, at least 2
    expect(newRow(exercise(), 'strength', 'beginner').sets).toBe('4');
    expect(newRow(exercise({ is_compound: false }), 'endurance', 'beginner').sets).toBe('2');
    expect(newRow(exercise(), 'strength', null)).toMatchObject({ weight: '', storedWeight: null });
  });

  it('reads a saved day in plan order with its injury flags', () => {
    const day = dayOfSession(session);
    expect(day).toMatchObject({ id: 11, day: 1, name: 'Push' });
    expect(day.rows.map((r) => [r.id, r.name, r.weight, r.injuryWarning])).toEqual([
      [101, 'Bench press', '60', false],
      [102, 'Lateral raise', '', true],
    ]);
  });

  it('checks the ranges of algorithms.md 0 "Own plans"', () => {
    expect(checkRow(row())).toEqual({});
    expect(checkRow(row({ sets: '10', reps: '100', rest: '600', weight: '999.99' }))).toEqual({});
    expect(checkRow(row({ sets: '1', reps: '1', rest: '0', weight: '0' }))).toEqual({});
    expect(checkRow(row({ sets: '11', reps: '0', rest: '601', weight: '1000' }))).toEqual({
      sets: 'Enter a number from 1 to 10.',
      reps: 'Enter a number from 1 to 100.',
      rest: 'Enter a number from 0 to 600.',
      weight: 'Enter a weight from 0 to 999.99 kg, at most 2 decimals.',
    });
    expect(checkRow(row({ sets: '2.5', weight: '60.125' }))).toEqual({
      sets: 'Enter a whole number.',
      weight: 'Enter a weight from 0 to 999.99 kg, at most 2 decimals.',
    });
  });

  it('needs a weekday and 1–15 exercises; a saved day keeps a name', () => {
    expect(checkDay(emptyDay(null))).toMatchObject({ day: 'Choose a weekday.', rows: 'Add at least one exercise.' });
    const sixteen = { ...emptyDay(2), rows: Array.from({ length: 16 }, (_, i) => row({ key: `k${i}` })) };
    expect(checkDay(sixteen).rows).toBe('At most 15 exercises a day.');
    const named = { ...emptyDay(2), name: ' ', rows: [row()] };
    expect(hasErrors(checkDay(named))).toBe(false);
    expect(checkDay(named, true).name).toBe('Enter a name.');
    const bad = { ...emptyDay(2), rows: [row({ key: 'x', reps: '' })] };
    expect(checkDay(bad).byRow).toEqual({ x: { reps: 'Enter a whole number.' } });
  });

  it('builds a new session: no weight = the first workout sets it, no name = "Day <k>"', () => {
    const day = { ...emptyDay(3), rows: [row(), row({ exercise_id: 9, weight: '12,5', sets: '3', rest: '60' })] };
    expect(toPlannedSession(day)).toEqual({
      day_of_week: 3,
      exercises: [
        { exercise_id: 5, planned_sets: 4, planned_reps: 8, rest_seconds: 120 },
        { exercise_id: 9, planned_sets: 3, planned_reps: 8, rest_seconds: 60, planned_weight: 12.5 },
      ],
    });
    expect(toPlannedSession({ ...day, name: ' Push ' }).session_name).toBe('Push');
  });

  it('merges by id and sends a stored weight only when it was changed (api-rules.md Own plans)', () => {
    const [bench, raise] = dayOfSession(session).rows;
    expect(toMergeInputs([bench, raise])).toEqual([
      { id: 101, exercise_id: 5, planned_sets: 4, planned_reps: 8, rest_seconds: 120 },
      { id: 102, exercise_id: 7, planned_sets: 3, planned_reps: 12, rest_seconds: 75 },
    ]);
    // Cleared: null; changed: the number; a new row without a weight leaves it out
    expect(toMergeInputs([{ ...bench, weight: '' }])[0].planned_weight).toBeNull();
    expect(toMergeInputs([{ ...bench, weight: '62.5' }])[0].planned_weight).toBe(62.5);
    expect(toMergeInputs([row()])[0]).not.toHaveProperty('planned_weight');
    expect(toMergeInputs([row()])[0]).not.toHaveProperty('id');
  });

  it('sees order, values and removals as changes', () => {
    const saved = dayOfSession(session).rows;
    expect(rowsChanged(saved, dayOfSession(session).rows)).toBe(false);
    expect(rowsChanged(saved, moveRow(saved, 0, 1))).toBe(true);
    expect(rowsChanged(saved, [saved[0]])).toBe(true);
    expect(rowsChanged(saved, [{ ...saved[0], reps: '10' }, saved[1]])).toBe(true);
  });

  it('moves rows within the list only', () => {
    const rows = [row({ key: 'a' }), row({ key: 'b' })];
    expect(moveRow(rows, 0, 1).map((r) => r.key)).toEqual(['b', 'a']);
    expect(moveRow(rows, 0, -1)).toBe(rows);
    expect(moveRow(rows, 1, 1)).toBe(rows);
  });

  it('picks the first free weekday', () => {
    expect(firstFreeDay([])).toBe(1);
    expect(firstFreeDay([1, 2, 4])).toBe(3);
    expect(firstFreeDay([1, 2, 3, 4, 5, 6, 7])).toBeNull();
  });

  it('names the day and exercise of a 422 by its body path', () => {
    const monday = { ...emptyDay(1), rows: [row()] };
    const thursday = { ...emptyDay(4), rows: [row(), row({ name: 'Plank', exercise_id: 8 })] };
    const unknown = new ApiError(422, 'validation_error', 'No such exercise', [
      { field: 'body.sessions.1.exercises.1.exercise_id', code: 'unknown_exercise', message: 'No such exercise' },
    ]);
    expect(planSaveMessage(unknown, [monday, thursday])).toBe(
      'Thursday: Plank is no longer available to you. Remove it and pick another exercise.',
    );
    const twice = new ApiError(422, 'validation_error', 'Listed twice', [
      { field: 'body.exercises.0.exercise_id', code: 'duplicate', message: 'Listed twice' },
    ]);
    expect(planSaveMessage(twice, [monday])).toBe('Bench press is in this day twice. Keep it once.');
    const sameDay = new ApiError(422, 'validation_error', 'Listed twice', [
      { field: 'body.sessions.1.day_of_week', code: 'duplicate', message: 'Listed twice' },
    ]);
    expect(planSaveMessage(sameDay, [monday, thursday])).toBe(
      'Two training days are on the same weekday. Choose another weekday.',
    );
    expect(planSaveMessage(new ApiError(409, 'conflict', 'x'), [monday])).toBeNull();
    expect(planSaveMessage(new ApiError(422, 'validation_error', 'x', []), [monday])).toBeNull();
  });
});
