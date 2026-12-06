import { act, fireEvent, screen } from '@testing-library/react-native';

import WorkoutScreen from '@/app/workout';
import { localStore } from '@/offline/store';
import { renderWithTheme } from '@/test-utils';
import type { SessionExercise, TrainingPlan } from '@/training/training-api';

jest.mock('expo-crypto', () => ({ randomUUID: () => '1b4e28ba-2fa1-11d2-883f-0016d3cca427' }));
const mockPush = jest.fn();
const mockPreventRemove = jest.fn();
jest.mock('expo-router', () => ({
  router: { back: jest.fn(), push: (...args: unknown[]) => mockPush(...args) },
  useLocalSearchParams: () => ({ sessionId: '11' }),
  usePreventRemove: (...args: unknown[]) => mockPreventRemove(...args),
}));

const mockLogWorkout = jest.fn();
jest.mock('@/workout/workout-api', () => ({ logWorkout: (...args: unknown[]) => mockLogWorkout(...args) }));

const activePlan: Partial<TrainingPlan> = {
  id: 1,
  status: 'active',
  sessions: [
    {
      id: 11,
      session_order: 1,
      session_name: 'Full Body A',
      day_of_week: 1,
      estimated_duration: 50,
      exercises: [
        {
          id: 101,
          exercise_id: 5,
          exercise_name: 'Barbell back squat',
          sort_order: 1,
          planned_sets: 2,
          planned_reps: 10,
          planned_weight: 60,
          rest_seconds: 120,
        },
      ] as SessionExercise[],
    },
  ],
};
jest.mock('@/training/training-api', () => ({ getActivePlan: async () => activePlan }));
const mockSavedOffline = jest.fn((_result: object) => false);
jest.mock('@/offline/local-logs', () => ({
  ...jest.requireActual('@/offline/local-logs'),
  savedOffline: (result: object) => mockSavedOffline(result),
}));

const tick = (name: string) => fireEvent.press(screen.getByRole('checkbox', { name }));
const press = (name: string) => fireEvent.press(screen.getByRole('button', { name }));

/** What usePreventRemove got on the last render: whether leaving is blocked, and the callback */
function leaveGuard() {
  const [blocked, callback] = mockPreventRemove.mock.calls.at(-1) as [boolean, (event: object) => void];
  return { blocked, tryToLeave: (repeat: () => void) => act(async () => callback({ data: {}, repeat })) };
}

describe('WorkoutScreen', () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    await (await localStore()).clear();
  });

  it('logs the sets, starts the rest after a set and shows the plan change (M-13 Done)', async () => {
    mockLogWorkout.mockResolvedValue({
      workout: { id: 7 },
      adjustments: [
        {
          session_exercise_id: 101,
          reason: 'reduce_high_rpe',
          old_sets: 2,
          new_sets: 2,
          old_reps: 10,
          new_reps: 10,
          old_weight: 60,
          new_weight: 55,
        },
      ],
      new_personal_records: [{ id: 3, exercise_id: 5, max_weight: 60, max_reps: 10, achieved_date: '2026-11-10' }],
    });
    await renderWithTheme(<WorkoutScreen />);

    await tick('Barbell back squat, set 1, done');
    expect(screen.getByText('Rest 2:00')).toBeOnTheScreen();
    await fireEvent.changeText(screen.getByLabelText('Barbell back squat, set 2, reps'), '8');
    await tick('Barbell back squat, set 2, done');
    await fireEvent.press(screen.getByRole('radio', { name: '9' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Save workout' }));

    const input = mockLogWorkout.mock.calls[0][0];
    expect(input).toMatchObject({
      client_uuid: '1b4e28ba-2fa1-11d2-883f-0016d3cca427',
      training_session_id: 11,
      rpe_rating: 9,
    });
    expect(input.exercises[0].sets).toEqual([
      { set_number: 1, reps: 10, weight: 60, completed: true, rpe: null },
      { set_number: 2, reps: 8, weight: 60, completed: true, rpe: null },
    ]);
    expect(await screen.findByText('Workout saved')).toBeOnTheScreen();
    expect(screen.getByText('Barbell back squat: 60 → 55 kg')).toBeOnTheScreen();
    expect(screen.getByText('The workout felt very hard (RPE 9 or more), so the next one is lighter')).toBeOnTheScreen();
    expect(screen.getByText('Barbell back squat: 60 kg × 10')).toBeOnTheScreen();
  });

  it('counts the rest down and hides it when the time is up', async () => {
    jest.useFakeTimers();
    try {
      await renderWithTheme(<WorkoutScreen />);
      await tick('Barbell back squat, set 1, done');
      expect(screen.getByText('Rest 2:00')).toBeOnTheScreen();

      await act(async () => jest.advanceTimersByTime(60_000));
      expect(screen.getByText('Rest 1:00')).toBeOnTheScreen();

      await act(async () => jest.advanceTimersByTime(60_250));
      expect(screen.queryByRole('button', { name: 'Skip rest' })).toBeNull();
    } finally {
      jest.useRealTimers();
    }
  });

  it('asks for the overall RPE and warns about sets that are not ticked', async () => {
    await renderWithTheme(<WorkoutScreen />);
    await screen.findByText('Full Body A');

    expect(screen.getByText('2 sets are not ticked and will be saved as not completed.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Save workout' }));

    expect(screen.getByText('Rate the whole workout (RPE) before saving.')).toBeOnTheScreen();
    expect(mockLogWorkout).not.toHaveBeenCalled();
  });

  it('picks the RPE of a set from a list, and it stays optional', async () => {
    mockLogWorkout.mockResolvedValue({ workout: { id: 7 }, adjustments: [], new_personal_records: [] });
    await renderWithTheme(<WorkoutScreen />);
    await screen.findByText('Full Body A');
    expect(
      screen.getByText('RPE of a set is optional. Rating the whole workout at the end is required.'),
    ).toBeOnTheScreen();
    expect(screen.getByText('How hard was the whole workout? (RPE, required)')).toBeOnTheScreen();

    await press('Barbell back squat, set 1, RPE (optional): Not rated');
    expect(screen.getByText('Set 1: how hard was it?')).toBeOnTheScreen();
    // The open window comes before the workout RPE (also 1-10) in the tree
    const [inWindow, workoutRpe] = screen.getAllByRole('radio', { name: '8' });
    expect(workoutRpe).toBeOnTheScreen();
    await fireEvent.press(inWindow);
    const setRpe = screen.getByRole('button', { name: 'Barbell back squat, set 1, RPE (optional): 8' });
    expect(setRpe).toBeOnTheScreen();

    await tick('Barbell back squat, set 1, done');
    await tick('Barbell back squat, set 2, done');
    await fireEvent.press(screen.getByRole('radio', { name: '7' }));
    await press('Save workout');
    expect(mockLogWorkout.mock.calls[0][0].exercises[0].sets.map((set: { rpe: number | null }) => set.rpe)).toEqual([
      8,
      null,
    ]);
  });

  it('keeps the same client_uuid when a failed save is repeated', async () => {
    mockLogWorkout.mockRejectedValueOnce(new TypeError('Network request failed'));
    mockLogWorkout.mockResolvedValueOnce({ workout: { id: 7 }, adjustments: [], new_personal_records: [] });
    await renderWithTheme(<WorkoutScreen />);
    await screen.findByText('Full Body A');
    await fireEvent.press(screen.getByRole('radio', { name: '6' }));

    await press('Save workout');
    await press('Save as not completed');
    expect(screen.getByText('Cannot reach the server. Check your internet connection and try again.')).toBeOnTheScreen();
    await press('Save workout');
    await press('Save as not completed');

    expect(mockLogWorkout.mock.calls[1][0].client_uuid).toBe(mockLogWorkout.mock.calls[0][0].client_uuid);
    expect(await screen.findByText('Your plan stays the same for the next workout.')).toBeOnTheScreen();
  });

  it('says a workout saved offline is sent later and leaves the plan as it is (M-20)', async () => {
    mockLogWorkout.mockResolvedValue({ workout: { id: -1 }, adjustments: [], new_personal_records: [] });
    mockSavedOffline.mockReturnValueOnce(true);
    await renderWithTheme(<WorkoutScreen />);
    await screen.findByText('Full Body A');
    await fireEvent.press(screen.getByRole('radio', { name: '7' }));
    await press('Save workout');
    await press('Save as not completed');

    expect(mockLogWorkout).toHaveBeenCalledWith(expect.objectContaining({ rpe_rating: 7 }), { 5: 'Barbell back squat' });
    expect(await screen.findByText('Workout saved on this phone')).toBeOnTheScreen();
    expect(screen.getByText(/your plan stays the same for the next workout/)).toBeOnTheScreen();
  });

  it('asks before saving sets that are not ticked and can mark them all as done (critique F2)', async () => {
    mockLogWorkout.mockResolvedValue({ workout: { id: 7 }, adjustments: [], new_personal_records: [] });
    await renderWithTheme(<WorkoutScreen />);
    await screen.findByText('Full Body A');
    await tick('Barbell back squat, set 1, done');
    await fireEvent.press(screen.getByRole('radio', { name: '7' }));

    await press('Save workout');
    expect(screen.getByText('1 set is not ticked')).toBeOnTheScreen();
    expect(mockLogWorkout).not.toHaveBeenCalled();

    await press('Mark all as done and save');
    const sets = mockLogWorkout.mock.calls[0][0].exercises[0].sets;
    expect(sets.map((set: { completed: boolean }) => set.completed)).toEqual([true, true]);
  });

  it('asks before leaving a started workout and continues it later (critique F1)', async () => {
    const view = await renderWithTheme(<WorkoutScreen />);
    await screen.findByText('Full Body A');
    expect(leaveGuard().blocked).toBe(false);

    await tick('Barbell back squat, set 1, done');
    await fireEvent.changeText(screen.getByLabelText('Barbell back squat, set 2, reps'), '7');
    expect(leaveGuard().blocked).toBe(true);
    const repeat = jest.fn();
    await leaveGuard().tryToLeave(repeat);
    expect(screen.getByText('Leave the workout?')).toBeOnTheScreen();
    await press('Keep it and leave');
    expect(repeat).toHaveBeenCalled();

    await view.unmount();
    await renderWithTheme(<WorkoutScreen />);
    expect(await screen.findByText(/^Continuing the workout you started at/)).toBeOnTheScreen();
    expect(screen.getByRole('checkbox', { name: 'Barbell back squat, set 1, done' })).toBeChecked();
    expect(screen.getByLabelText('Barbell back squat, set 2, reps')).toHaveDisplayValue('7');
  });

  it('starts fresh after the workout is discarded on leaving', async () => {
    const view = await renderWithTheme(<WorkoutScreen />);
    await screen.findByText('Full Body A');
    await tick('Barbell back squat, set 1, done');
    const repeat = jest.fn();
    await leaveGuard().tryToLeave(repeat);
    await press('Discard the workout');
    expect(repeat).toHaveBeenCalled();

    await view.unmount();
    await renderWithTheme(<WorkoutScreen />);
    await screen.findByText('Full Body A');
    expect(screen.queryByText(/^Continuing the workout/)).toBeNull();
    expect(screen.getByRole('checkbox', { name: 'Barbell back squat, set 1, done' })).not.toBeChecked();
  });

  it('opens how to do an exercise without leaving the workout', async () => {
    await renderWithTheme(<WorkoutScreen />);
    await screen.findByText('Full Body A');

    await fireEvent.press(screen.getByRole('button', { name: 'How to do Barbell back squat' }));
    expect(mockPush).toHaveBeenCalledWith({ pathname: '/exercise/[id]', params: { id: '5' } });
  });
});
