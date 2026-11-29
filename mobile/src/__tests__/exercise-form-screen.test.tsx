import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import ExerciseFormScreen from '@/app/exercise-form';
import { checkExerciseForm, EMPTY_EXERCISE_FORM, exerciseToForm } from '@/exercises/custom-exercise';
import type { Exercise } from '@/exercises/exercise-api';
import { renderWithTheme } from '@/test-utils';

const mockReplace = jest.fn();
const mockBack = jest.fn();
let mockParams: { id?: string } = {};
jest.mock('expo-router', () => ({
  router: { replace: (...args: unknown[]) => mockReplace(...args), back: () => mockBack() },
  useLocalSearchParams: () => mockParams,
}));

const mockGroups = jest.fn();
jest.mock('@/library/library-api', () => ({
  ...jest.requireActual('@/library/library-api'),
  getMuscleGroups: () => mockGroups(),
}));
const mockGetExercise = jest.fn();
jest.mock('@/exercises/exercise-api', () => ({
  ...jest.requireActual('@/exercises/exercise-api'),
  getExercise: (...args: unknown[]) => mockGetExercise(...args),
}));
const mockCreate = jest.fn();
const mockUpdate = jest.fn();
jest.mock('@/exercises/custom-exercise', () => ({
  ...jest.requireActual('@/exercises/custom-exercise'),
  createCustomExercise: (...args: unknown[]) => mockCreate(...args),
  updateCustomExercise: (...args: unknown[]) => mockUpdate(...args),
}));

const groups = [
  { id: 1, group_name: 'shoulders', description: '' },
  { id: 2, group_name: 'upper back', description: '' },
  { id: 3, group_name: 'biceps', description: '' },
];

const own: Exercise = {
  id: 9,
  name: 'Band rotation',
  difficulty_level: 'beginner',
  equipment: 'home',
  is_compound: false,
  is_bodyweight: false,
  description: 'From my physio.',
  instruction: 'Hold the band. Rotate out.',
  is_custom: true,
  muscle_groups: [
    { muscle_group_id: 1, group_name: 'shoulders', is_primary: true },
    { muscle_group_id: 2, group_name: 'upper back', is_primary: false },
  ],
};

describe('custom exercise form rules (M-24)', () => {
  it('needs a name, the main group, difficulty and equipment', () => {
    expect(checkExerciseForm({ ...EMPTY_EXERCISE_FORM, name: '   ' })).toEqual({
      errors: {
        name: 'Enter a name.',
        primary_muscle_group_id: 'Choose the main muscle group.',
        difficulty_level: 'Choose an option.',
        equipment: 'Choose an option.',
      },
    });
  });

  it('never sends the main group as a secondary one', () => {
    const result = checkExerciseForm({ ...exerciseToForm(own), secondary_muscle_group_ids: [1, 2] });
    expect(result).toEqual({
      input: expect.objectContaining({ primary_muscle_group_id: 1, secondary_muscle_group_ids: [2] }),
    });
  });
});

describe('ExerciseFormScreen (M-24, FR-P10)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockParams = {};
    mockGroups.mockResolvedValue(groups);
  });

  it('adds an own exercise and opens it', async () => {
    mockCreate.mockResolvedValue({ ...own, id: 12 });
    await renderWithTheme(<ExerciseFormScreen />);

    await fireEvent.changeText(await screen.findByLabelText('Name'), ' Band rotation ');
    await fireEvent.press(screen.getByRole('button', { name: 'Main muscle group: Choose' }));
    await fireEvent.press(screen.getByRole('radio', { name: 'Shoulders' }));
    await fireEvent.press(screen.getByRole('checkbox', { name: 'Upper back' }));
    await fireEvent.press(screen.getByRole('radio', { name: 'Beginner' }));
    await fireEvent.press(screen.getByRole('radio', { name: /^Home/ }));
    await fireEvent.press(screen.getByRole('checkbox', { name: /^Body weight/ }));
    await fireEvent.press(screen.getByRole('button', { name: 'Add exercise' }));

    expect(mockCreate).toHaveBeenCalledWith({
      name: 'Band rotation',
      difficulty_level: 'beginner',
      equipment: 'home',
      is_compound: false,
      is_bodyweight: true,
      description: '',
      instruction: '',
      primary_muscle_group_id: 1,
      secondary_muscle_group_ids: [2],
    });
    expect(mockReplace).toHaveBeenCalledWith({ pathname: '/exercise/[id]', params: { id: '12' } });
  });

  it('marks the missing fields', async () => {
    await renderWithTheme(<ExerciseFormScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Add exercise' }));

    expect(screen.getByText('Check the marked fields.')).toBeOnTheScreen();
    expect(screen.getByText('Enter a name.')).toBeOnTheScreen();
    expect(mockCreate).not.toHaveBeenCalled();
  });

  it('changes an own exercise with its saved values', async () => {
    mockParams = { id: '9' };
    mockGetExercise.mockResolvedValue(own);
    mockUpdate.mockResolvedValue(own);
    await renderWithTheme(<ExerciseFormScreen />);

    expect(await screen.findByDisplayValue('Band rotation')).toBeOnTheScreen();
    await fireEvent.changeText(screen.getByLabelText('Name'), 'Band rotation, light');
    await fireEvent.press(screen.getByRole('button', { name: 'Save changes' }));

    expect(mockUpdate).toHaveBeenCalledWith(
      9,
      expect.objectContaining({
        name: 'Band rotation, light',
        primary_muscle_group_id: 1,
        secondary_muscle_group_ids: [2],
      }),
    );
    expect(mockBack).toHaveBeenCalled();
  });

  it('puts a taken name next to the field (409 duplicate)', async () => {
    mockParams = { id: '9' };
    mockGetExercise.mockResolvedValue(own);
    mockUpdate.mockRejectedValue(
      new ApiError(409, 'conflict', 'Taken', [{ field: 'body.name', code: 'duplicate', message: 'Taken' }]),
    );
    await renderWithTheme(<ExerciseFormScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Save changes' }));

    expect(await screen.findByText('You already have an exercise with this name.')).toBeOnTheScreen();
  });

  it('refuses to edit a library exercise', async () => {
    mockParams = { id: '5' };
    mockGetExercise.mockResolvedValue({ ...own, id: 5, is_custom: false });
    await renderWithTheme(<ExerciseFormScreen />);

    expect(await screen.findByText('Only your own exercises can be changed.')).toBeOnTheScreen();
  });
});
