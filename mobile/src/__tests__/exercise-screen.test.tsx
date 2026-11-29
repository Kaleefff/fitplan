import { fireEvent, screen } from '@testing-library/react-native';
import { useEffect } from 'react';

import { ApiError } from '@/api/errors';
import ExerciseScreen from '@/app/exercise/[id]';
import type { Exercise } from '@/exercises/exercise-api';
import { renderWithTheme } from '@/test-utils';

let mockParams: { id?: string } = {};
const mockUseEffect = useEffect;
const mockBack = jest.fn();
const mockPush = jest.fn();
jest.mock('expo-router', () => ({
  router: { back: () => mockBack(), push: (...args: unknown[]) => mockPush(...args) },
  useLocalSearchParams: () => mockParams,
  useFocusEffect: (effect: () => void) => mockUseEffect(effect, []),
}));
const mockDelete = jest.fn();
jest.mock('@/exercises/custom-exercise', () => ({
  ...jest.requireActual('@/exercises/custom-exercise'),
  deleteCustomExercise: (...args: unknown[]) => mockDelete(...args),
}));

const mockGetExercise = jest.fn();
jest.mock('@/exercises/exercise-api', () => ({
  ...jest.requireActual('@/exercises/exercise-api'),
  getExercise: (...args: unknown[]) => mockGetExercise(...args),
}));

const squat: Exercise = {
  id: 5,
  name: 'Barbell back squat',
  difficulty_level: 'intermediate',
  equipment: 'gym',
  is_compound: true,
  is_bodyweight: false,
  is_custom: false,
  description: 'The main lower-body strength lift.',
  instruction: 'Set the bar on the upper back. Sit down between the heels until the thighs are level. Stand up.',
  muscle_groups: [
    { muscle_group_id: 6, group_name: 'quadriceps', is_primary: true },
    { muscle_group_id: 8, group_name: 'glutes', is_primary: false },
  ],
};

describe('ExerciseScreen', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockParams = { id: '5' };
  });

  it('shows what the exercise is, the steps and the muscles (FR-P8)', async () => {
    mockGetExercise.mockResolvedValue(squat);
    await renderWithTheme(<ExerciseScreen />);

    expect(await screen.findByText('Barbell back squat')).toBeOnTheScreen();
    expect(mockGetExercise).toHaveBeenCalledWith(5);
    expect(screen.getByText('Intermediate · Gym equipment · Compound')).toBeOnTheScreen();
    expect(screen.getByText('The main lower-body strength lift.')).toBeOnTheScreen();
    expect(screen.getByLabelText('Step 1. Set the bar on the upper back.')).toBeOnTheScreen();
    expect(screen.getByLabelText('Step 3. Stand up.')).toBeOnTheScreen();
    expect(screen.getByText('Main: Quadriceps')).toBeOnTheScreen();
    expect(screen.getByText('Also works: Glutes')).toBeOnTheScreen();
  });

  it('says when the exercise is not in the library', async () => {
    mockGetExercise.mockResolvedValue(null);
    await renderWithTheme(<ExerciseScreen />);

    expect(await screen.findByText('This exercise is not in the exercise library.')).toBeOnTheScreen();
  });

  it('does not ask the server for a wrong id', async () => {
    mockParams = { id: 'abc' };
    await renderWithTheme(<ExerciseScreen />);

    expect(screen.getByText('This exercise is not in the exercise library.')).toBeOnTheScreen();
    expect(mockGetExercise).not.toHaveBeenCalled();
  });

  it('tries again after a connection problem', async () => {
    mockGetExercise.mockRejectedValueOnce(new ApiError(0, 'network_error', 'offline', [])).mockResolvedValue(squat);
    await renderWithTheme(<ExerciseScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Barbell back squat')).toBeOnTheScreen();
    expect(mockGetExercise).toHaveBeenCalledTimes(2);
  });
});
describe('ExerciseScreen with an own exercise (M-24, FR-P10)', () => {
  const own: Exercise = { ...squat, id: 9, name: 'Band rotation', is_custom: true, instruction: '' };

  beforeEach(() => {
    jest.clearAllMocks();
    mockParams = { id: '9' };
    mockGetExercise.mockResolvedValue(own);
  });

  it('shows the badge and opens the form to change it', async () => {
    await renderWithTheme(<ExerciseScreen />);

    expect(await screen.findByText('My exercise')).toBeOnTheScreen();
    expect(screen.getByText('No steps written yet.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Change exercise' }));
    expect(mockPush).toHaveBeenCalledWith({ pathname: '/exercise-form', params: { id: '9' } });
  });

  it('deletes it after the confirmation', async () => {
    mockDelete.mockResolvedValue(undefined);
    await renderWithTheme(<ExerciseScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Delete exercise' }));
    expect(screen.getByText('Your own exercise is deleted for good.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Delete' }));

    expect(mockDelete).toHaveBeenCalledWith(9);
    expect(mockBack).toHaveBeenCalled();
  });

  it('explains why an exercise still in use cannot be deleted (409)', async () => {
    mockDelete.mockRejectedValue(new ApiError(409, 'conflict', 'In use', [{ code: 'in_use', message: 'In use' }]));
    await renderWithTheme(<ExerciseScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Delete exercise' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Delete' }));

    expect(
      await screen.findByText(
        'This exercise is used in a training plan, a logged workout or a personal record, so it cannot be deleted. You can still change it.',
      ),
    ).toBeOnTheScreen();
    expect(mockBack).not.toHaveBeenCalled();
  });

  it('offers no change or delete for a library exercise', async () => {
    mockGetExercise.mockResolvedValue(squat);
    await renderWithTheme(<ExerciseScreen />);

    await screen.findByText('Barbell back squat');
    expect(screen.queryByRole('button', { name: 'Delete exercise' })).not.toBeOnTheScreen();
    expect(screen.queryByText('My exercise')).not.toBeOnTheScreen();
  });
});
