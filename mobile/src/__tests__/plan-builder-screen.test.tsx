import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import PlanBuilderScreen from '@/app/plan-builder';
import type { Exercise } from '@/exercises/exercise-api';
import { renderWithTheme } from '@/test-utils';

const mockBack = jest.fn();
const mockPush = jest.fn();
jest.mock('expo-router', () => ({
  router: { back: () => mockBack(), push: (...args: unknown[]) => mockPush(...args) },
}));
jest.mock('@/auth/session', () => ({
  useSession: () => ({ profile: { goal: 'muscle_gain', experience_level: 'beginner', equipment: 'gym' } }),
}));

const mockCreateOwnPlan = jest.fn();
const mockGetDraftPlan = jest.fn();
jest.mock('@/training/training-api', () => ({
  ...jest.requireActual('@/training/training-api'),
  createOwnPlan: (...args: unknown[]) => mockCreateOwnPlan(...args),
  getDraftPlan: () => mockGetDraftPlan(),
}));
const mockListExercises = jest.fn();
jest.mock('@/library/library-api', () => ({
  ...jest.requireActual('@/library/library-api'),
  listExercises: (...args: unknown[]) => mockListExercises(...args),
}));

const exercise = (id: number, name: string, extra: Partial<Exercise> = {}): Exercise => ({
  id,
  name,
  difficulty_level: 'beginner',
  equipment: 'gym',
  is_compound: true,
  is_bodyweight: false,
  description: '',
  instruction: '',
  is_custom: false,
  muscle_groups: [{ muscle_group_id: 1, group_name: 'chest', is_primary: true }],
  ...extra,
});
const bench = exercise(5, 'Bench press');
const plank = exercise(8, 'My plank', { is_compound: false, is_bodyweight: true, is_custom: true });

const press = (name: string | RegExp, index = 0) => fireEvent.press(screen.getAllByRole('button', { name })[index]);

async function pick(name: RegExp, addButton = 0) {
  await press('Add an exercise', addButton);
  await fireEvent.press(await screen.findByRole('button', { name }));
}

describe('PlanBuilderScreen (M-25, FR-P11)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockGetDraftPlan.mockResolvedValue(null);
    mockListExercises.mockResolvedValue({ items: [bench, plank], total: 2, limit: 20, offset: 0 });
    mockCreateOwnPlan.mockResolvedValue({ id: 3 });
  });

  it('builds days from library and own exercises and saves them as a draft', async () => {
    await renderWithTheme(<PlanBuilderScreen />);
    expect(screen.getByRole('header', { name: 'Monday' })).toBeOnTheScreen();

    await pick(/^Bench press/);
    // muscle_gain, compound: 4 × 8, rest 120; a beginner does one set fewer (algorithms.md 4.7)
    expect(screen.getByText('1. Bench press')).toBeOnTheScreen();
    expect(screen.getByLabelText('Sets of Bench press')).toHaveDisplayValue('3');
    expect(screen.getByLabelText('Rest of Bench press')).toHaveDisplayValue('120');
    await fireEvent.changeText(screen.getByLabelText('Weight of Bench press'), '60');

    await press('Add a training day');
    expect(screen.getByRole('header', { name: 'Tuesday' })).toBeOnTheScreen();
    // A weekday of another day is not offered: Monday is taken by the first day
    await fireEvent.press(screen.getAllByRole('radio', { name: 'Thu' })[1]);
    expect(screen.getAllByRole('radio', { name: 'Mon' })).toHaveLength(1);

    await press('Save as draft');
    expect(screen.getByText('Add at least one exercise.')).toBeOnTheScreen();
    expect(screen.getByText('Check the marked fields.')).toBeOnTheScreen();
    expect(mockCreateOwnPlan).not.toHaveBeenCalled();

    await pick(/^My plank, my exercise/, 1);
    await press('Save as draft');

    expect(mockCreateOwnPlan).toHaveBeenCalledWith({
      goal: 'muscle_gain',
      sessions: [
        {
          day_of_week: 1,
          exercises: [{ exercise_id: 5, planned_sets: 3, planned_reps: 8, rest_seconds: 120, planned_weight: 60 }],
        },
        { day_of_week: 4, exercises: [{ exercise_id: 8, planned_sets: 2, planned_reps: 12, rest_seconds: 75 }] },
      ],
    });
    expect(mockBack).toHaveBeenCalled();
  });

  it('checks the ranges before sending', async () => {
    await renderWithTheme(<PlanBuilderScreen />);
    await pick(/^Bench press/);
    await fireEvent.changeText(screen.getByLabelText('Sets of Bench press'), '11');
    await press('Save as draft');

    expect(screen.getByText('Enter a number from 1 to 10.')).toBeOnTheScreen();
    expect(mockCreateOwnPlan).not.toHaveBeenCalled();
  });

  it('orders and removes exercises', async () => {
    await renderWithTheme(<PlanBuilderScreen />);
    await pick(/^Bench press/);
    await pick(/^My plank/);
    await press('Move My plank up');
    expect(screen.getByText('1. My plank')).toBeOnTheScreen();
    await press('Remove Bench press');
    await press('Save as draft');

    expect(mockCreateOwnPlan).toHaveBeenCalledWith(
      expect.objectContaining({
        sessions: [{ day_of_week: 1, exercises: [expect.objectContaining({ exercise_id: 8 })] }],
      }),
    );
  });

  it('asks before an own draft is replaced (api-rules.md Own plans)', async () => {
    mockGetDraftPlan.mockResolvedValue({ id: 2, source: 'custom', status: 'draft' });
    await renderWithTheme(<PlanBuilderScreen />);
    expect(await screen.findByText('Saving replaces the draft you have not accepted yet.')).toBeOnTheScreen();
    await pick(/^Bench press/);
    await press('Save as draft');

    expect(screen.getByText('Replace your unsaved custom plan?')).toBeOnTheScreen();
    expect(mockCreateOwnPlan).not.toHaveBeenCalled();
    await press('Replace it');
    expect(mockCreateOwnPlan).toHaveBeenCalled();
  });

  it('names the exercise the server no longer knows', async () => {
    mockCreateOwnPlan.mockRejectedValue(
      new ApiError(422, 'validation_error', 'No such exercise', [
        { field: 'body.sessions.0.exercises.0.exercise_id', code: 'unknown_exercise', message: 'No such exercise' },
      ]),
    );
    await renderWithTheme(<PlanBuilderScreen />);
    await pick(/^Bench press/);
    await press('Save as draft');

    expect(
      await screen.findByText('Bench press is no longer available to you. Remove it and pick another exercise.'),
    ).toBeOnTheScreen();
    expect(mockBack).not.toHaveBeenCalled();
  });
});
