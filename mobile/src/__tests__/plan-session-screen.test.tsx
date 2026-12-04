import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import PlanSessionScreen from '@/app/plan-session';
import type { Exercise } from '@/exercises/exercise-api';
import { renderWithTheme } from '@/test-utils';
import type { TrainingPlan } from '@/training/training-api';

const mockBack = jest.fn();
let mockParams: { planId: string; sessionId?: string } = { planId: '1' };
jest.mock('expo-router', () => ({
  router: { back: () => mockBack(), push: jest.fn() },
  useLocalSearchParams: () => mockParams,
}));
jest.mock('@/auth/session', () => ({
  useSession: () => ({ profile: { goal: 'strength', experience_level: 'intermediate', equipment: 'gym' } }),
}));

const mockGetPlan = jest.fn();
const mockAddSession = jest.fn();
const mockUpdateSession = jest.fn();
const mockReplaceExercises = jest.fn();
const mockDeleteSession = jest.fn();
jest.mock('@/training/training-api', () => ({
  ...jest.requireActual('@/training/training-api'),
  getPlan: (...args: unknown[]) => mockGetPlan(...args),
  addSession: (...args: unknown[]) => mockAddSession(...args),
  updateSession: (...args: unknown[]) => mockUpdateSession(...args),
  replaceSessionExercises: (...args: unknown[]) => mockReplaceExercises(...args),
  deleteSession: (...args: unknown[]) => mockDeleteSession(...args),
}));
const mockListExercises = jest.fn();
jest.mock('@/library/library-api', () => ({
  ...jest.requireActual('@/library/library-api'),
  listExercises: (...args: unknown[]) => mockListExercises(...args),
}));

const deadlift: Exercise = {
  id: 9,
  name: 'Deadlift',
  difficulty_level: 'intermediate',
  equipment: 'gym',
  is_compound: true,
  is_bodyweight: false,
  description: '',
  instruction: '',
  is_custom: false,
  muscle_groups: [],
};

function plan(extra: Partial<TrainingPlan> = {}): TrainingPlan {
  return {
    id: 1,
    plan_name: 'My strength plan',
    source: 'custom',
    goal: 'strength',
    num_training_days: 2,
    experience_level: 'intermediate',
    equipment: 'gym',
    generated_at: '2026-12-01T10:00:00Z',
    start_date: '2026-12-01',
    end_date: '2027-01-26',
    status: 'active',
    skipped_muscle_groups: [],
    sessions: [
      {
        id: 11,
        session_order: 1,
        session_name: 'Push',
        day_of_week: 1,
        estimated_duration: 40,
        exercises: [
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
            injury_warning: true,
          },
        ],
      },
      {
        id: 12,
        session_order: 2,
        session_name: 'Pull',
        day_of_week: 4,
        estimated_duration: 40,
        exercises: [],
      },
    ],
    ...extra,
  };
}

const press = (name: string) => fireEvent.press(screen.getByRole('button', { name }));

describe('PlanSessionScreen (M-25, FR-P16)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockGetPlan.mockResolvedValue(plan());
    mockListExercises.mockResolvedValue({ items: [deadlift], total: 1, limit: 20, offset: 0 });
  });

  it('renames a day and saves its changed exercises, keeping the stored weight', async () => {
    mockParams = { planId: '1', sessionId: '11' };
    mockUpdateSession.mockResolvedValue({});
    mockReplaceExercises.mockResolvedValue(plan());
    await renderWithTheme(<PlanSessionScreen />);

    expect(await screen.findByText('1. Bench press')).toBeOnTheScreen();
    expect(screen.getByText(/may strain one of your injuries/i)).toBeOnTheScreen();
    // Thursday belongs to the other day of the plan
    expect(screen.queryByRole('radio', { name: 'Thu' })).not.toBeOnTheScreen();

    await fireEvent.changeText(screen.getByLabelText('Name (optional)'), 'Push day');
    await fireEvent.changeText(screen.getByLabelText('Reps of Bench press'), '6');
    await press('Save changes');

    expect(mockUpdateSession).toHaveBeenCalledWith(11, { session_name: 'Push day' });
    expect(mockReplaceExercises).toHaveBeenCalledWith(11, [
      { id: 101, exercise_id: 5, planned_sets: 4, planned_reps: 6, rest_seconds: 120 },
    ]);
    expect(mockBack).toHaveBeenCalled();
  });

  it('sends nothing for the exercises when only the weekday moves', async () => {
    mockParams = { planId: '1', sessionId: '11' };
    mockUpdateSession.mockResolvedValue({});
    await renderWithTheme(<PlanSessionScreen />);
    await screen.findByText('1. Bench press');

    await fireEvent.press(screen.getByRole('radio', { name: 'Tue' }));
    await press('Save changes');

    expect(mockUpdateSession).toHaveBeenCalledWith(11, { day_of_week: 2 });
    expect(mockReplaceExercises).not.toHaveBeenCalled();
  });

  it('adds a new day on the first free weekday', async () => {
    mockParams = { planId: '1' };
    mockAddSession.mockResolvedValue(plan());
    await renderWithTheme(<PlanSessionScreen />);

    expect(await screen.findByRole('header', { name: 'New training day' })).toBeOnTheScreen();
    expect(screen.getByRole('radio', { name: 'Tue' })).toBeSelected();
    await press('Add an exercise');
    await fireEvent.press(await screen.findByRole('button', { name: /^Deadlift/ }));
    await press('Add this day');

    // strength, compound: 5 × 5, rest 180 (algorithms.md 4.7)
    expect(mockAddSession).toHaveBeenCalledWith(1, {
      day_of_week: 2,
      exercises: [{ exercise_id: 9, planned_sets: 5, planned_reps: 5, rest_seconds: 180 }],
    });
    expect(mockBack).toHaveBeenCalled();
  });

  it('deletes a day after asking', async () => {
    mockParams = { planId: '1', sessionId: '12' };
    mockDeleteSession.mockResolvedValue(undefined);
    await renderWithTheme(<PlanSessionScreen />);
    await screen.findByText('Delete this day');

    await press('Delete this day');
    expect(screen.getByText('Delete Pull?')).toBeOnTheScreen();
    await press('Delete');

    expect(mockDeleteSession).toHaveBeenCalledWith(12);
    expect(mockBack).toHaveBeenCalled();
  });

  it('explains a 409 by the plan as it is now', async () => {
    mockParams = { planId: '1', sessionId: '12' };
    mockDeleteSession.mockRejectedValue(new ApiError(409, 'conflict', 'The plan is archived'));
    mockGetPlan.mockResolvedValueOnce(plan()).mockResolvedValueOnce(plan({ status: 'archived' }));
    await renderWithTheme(<PlanSessionScreen />);
    await screen.findByText('Delete this day');

    await press('Delete this day');
    await press('Delete');

    expect(await screen.findByText('This plan has ended, so it can no longer be changed.')).toBeOnTheScreen();
    expect(mockBack).not.toHaveBeenCalled();
  });

  it('keeps the only day of a plan', async () => {
    mockParams = { planId: '1', sessionId: '11' };
    mockGetPlan.mockResolvedValue(plan({ sessions: plan().sessions.slice(0, 1) }));
    await renderWithTheme(<PlanSessionScreen />);

    expect(await screen.findByText('The only training day of a plan cannot be deleted.')).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'Delete this day' })).not.toBeOnTheScreen();
  });

  it('does not edit an ended plan', async () => {
    mockParams = { planId: '1', sessionId: '11' };
    mockGetPlan.mockResolvedValue(plan({ status: 'archived' }));
    await renderWithTheme(<PlanSessionScreen />);

    expect(await screen.findByText('This plan has ended, so it can no longer be changed.')).toBeOnTheScreen();
  });
});
