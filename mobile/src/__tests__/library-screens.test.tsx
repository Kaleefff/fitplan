import { act, fireEvent, renderHook, screen, waitFor } from '@testing-library/react-native';
import { useEffect } from 'react';

import ExerciseLibraryScreen from '@/app/exercises';
import FoodDatabaseScreen from '@/app/foods';
import { ApiError } from '@/api/errors';
import type { Exercise } from '@/exercises/exercise-api';
import type { FoodItem } from '@/library/library-api';
import { usePagedList, type Page } from '@/library/use-paged-list';
import { renderWithTheme } from '@/test-utils';

const mockPush = jest.fn();
const mockUseEffect = useEffect;
jest.mock('expo-router', () => ({
  router: { push: (...args: unknown[]) => mockPush(...args) },
  useFocusEffect: (effect: () => void) => mockUseEffect(effect, []),
}));

const mockListExercises = jest.fn();
const mockListFoods = jest.fn();
const mockGroups = jest.fn();
const mockCategories = jest.fn();
jest.mock('@/library/library-api', () => ({
  ...jest.requireActual('@/library/library-api'),
  listExercises: (...args: unknown[]) => mockListExercises(...args),
  listFoods: (...args: unknown[]) => mockListFoods(...args),
  getMuscleGroups: () => mockGroups(),
  getFoodCategories: () => mockCategories(),
}));

const exercise = (id: number, extra: Partial<Exercise> = {}): Exercise => ({
  id,
  name: `Exercise ${id}`,
  difficulty_level: 'beginner',
  equipment: 'gym',
  is_compound: true,
  is_bodyweight: false,
  description: '',
  instruction: '',
  is_custom: false,
  muscle_groups: [{ muscle_group_id: 1, group_name: 'quadriceps', is_primary: true }],
  ...extra,
});

const food = (id: number, extra: Partial<FoodItem> = {}): FoodItem => ({
  id,
  name: `Food ${id}`,
  cals_per_100g: 130,
  protein_per_100g: 2.7,
  fat_per_100g: 0.3,
  carbs_per_100g: 28.2,
  diet_role: 'carb',
  suitable_meal_types: ['lunch'],
  is_vegetarian: true,
  is_vegan: true,
  default_portion_g: 150,
  min_portion_g: 50,
  max_portion_g: 300,
  portion_step_g: 10,
  category_ids: [2],
  allergen_ids: [],
  is_custom: false,
  ...extra,
});

const page = <T,>(items: T[], total: number): Page<T> => ({ items, total });

describe('usePagedList (M-09)', () => {
  it('loads the next page once at a time and keeps each row once', async () => {
    const fetchPage = jest
      .fn()
      .mockResolvedValueOnce(page([{ id: 1 }, { id: 2 }], 4))
      // The order shifted: row 2 comes again
      .mockResolvedValueOnce(page([{ id: 2 }, { id: 3 }], 4))
      .mockResolvedValueOnce(page([], 4));
    const { result } = await renderHook(() => usePagedList('all', fetchPage));

    await waitFor(() => expect(result.current.status).toBe('ready'));
    await act(async () => {
      result.current.loadMore();
      result.current.loadMore();
    });
    expect(fetchPage).toHaveBeenCalledTimes(2);
    expect(fetchPage).toHaveBeenLastCalledWith(2);
    expect(result.current.items.map((item) => item.id)).toEqual([1, 2, 3]);

    // An empty page ends the list even if the total said more
    await act(async () => result.current.loadMore());
    await act(async () => result.current.loadMore());
    expect(fetchPage).toHaveBeenCalledTimes(3);
  });

  it('keeps the rows of the last query on screen while a new one loads (M-21)', async () => {
    const fetchPage = jest
      .fn()
      .mockResolvedValueOnce(page([{ id: 1 }], 1))
      .mockReturnValue(new Promise(() => undefined));
    const { result, rerender } = await renderHook(({ key }: { key: string }) => usePagedList(key, fetchPage), {
      initialProps: { key: 'a' },
    });
    await waitFor(() => expect(result.current.status).toBe('ready'));

    await rerender({ key: 'ab' });

    expect(result.current.status).toBe('loading');
    expect(result.current.items).toEqual([{ id: 1 }]);
  });

  it('shows an error and loads again on retry', async () => {
    const fetchPage = jest
      .fn()
      .mockRejectedValueOnce(new ApiError(0, 'network_error', 'offline'))
      .mockResolvedValue(page([{ id: 1 }], 1));
    const { result } = await renderHook(() => usePagedList('all', fetchPage));

    await waitFor(() => expect(result.current.status).toBe('error'));
    await act(async () => result.current.retry());
    await waitFor(() => expect(result.current.status).toBe('ready'));
  });
});

describe('ExerciseLibraryScreen (M-09, FR-P8)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockGroups.mockResolvedValue([{ id: 1, group_name: 'quadriceps', description: '' }]);
  });

  it('lists the exercises, loads more at the end and opens one', async () => {
    mockListExercises
      .mockResolvedValueOnce(page([exercise(1), exercise(2)], 3))
      .mockResolvedValueOnce(page([exercise(3)], 3));
    await renderWithTheme(<ExerciseLibraryScreen />);

    expect(await screen.findByText('3 exercises')).toBeOnTheScreen();
    expect(mockListExercises).toHaveBeenCalledWith(
      expect.objectContaining({ q: '', muscleGroupId: null, difficulty: null, customOnly: false }),
      0,
    );
    await act(async () => {
      fireEvent(screen.getByTestId('exercise-list'), 'onEndReached');
    });
    expect(await screen.findByText('Exercise 3')).toBeOnTheScreen();
    expect(mockListExercises).toHaveBeenLastCalledWith(expect.anything(), 2);

    await fireEvent.press(screen.getByRole('button', { name: /^Exercise 1, Quadriceps/ }));
    expect(mockPush).toHaveBeenCalledWith({ pathname: '/exercise/[id]', params: { id: '1' } });
  });

  it('searches by name and filters by difficulty', async () => {
    mockListExercises.mockResolvedValue(page([exercise(1)], 1));
    await renderWithTheme(<ExerciseLibraryScreen />);
    await screen.findByText('1 exercise');

    await fireEvent.changeText(screen.getByLabelText('Find an exercise'), 'squat');
    await fireEvent.press(screen.getByRole('radio', { name: 'Advanced' }));

    await waitFor(() =>
      expect(mockListExercises).toHaveBeenLastCalledWith(
        expect.objectContaining({ q: 'squat', muscleGroupId: null, difficulty: 'advanced', customOnly: false }),
        0,
      ),
    );
  });

  it('shows only my exercises with their badge (M-24)', async () => {
    mockListExercises.mockResolvedValue(page([exercise(1)], 1));
    await renderWithTheme(<ExerciseLibraryScreen />);
    await screen.findByText('1 exercise');

    mockListExercises.mockResolvedValue(page([exercise(9, { name: 'Band rotation', is_custom: true })], 1));
    await fireEvent.press(screen.getByRole('radio', { name: 'My exercises' }));

    expect(await screen.findByText('My exercise')).toBeOnTheScreen();
    expect(screen.getByRole('button', { name: /^Band rotation, my exercise, / })).toBeOnTheScreen();
    expect(mockListExercises).toHaveBeenLastCalledWith(expect.objectContaining({ customOnly: true }), 0);
    await fireEvent.press(screen.getByRole('button', { name: 'Add your own exercise' }));
    expect(mockPush).toHaveBeenCalledWith('/exercise-form');
  });

  it('invites the first own exercise', async () => {
    mockListExercises.mockResolvedValue(page([], 0));
    await renderWithTheme(<ExerciseLibraryScreen />);
    await fireEvent.press(screen.getByRole('radio', { name: 'My exercises' }));

    expect(
      await screen.findByText('You have no own exercises yet. Add one, for example from your physiotherapist.'),
    ).toBeOnTheScreen();
  });

  it('says when nothing matches', async () => {
    mockListExercises.mockResolvedValue(page([], 0));
    await renderWithTheme(<ExerciseLibraryScreen />);

    expect(await screen.findByText('No exercise matches. Try another name or filter.')).toBeOnTheScreen();
  });
});

describe('FoodDatabaseScreen (M-09, FR-P8)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCategories.mockResolvedValue([{ id: 2, category_name: 'Grains', description: '' }]);
  });

  it('shows the nutrition of a food and offers to exclude it', async () => {
    mockListFoods.mockResolvedValue(page([food(5, { name: 'Basmati rice' })], 1));
    await renderWithTheme(<FoodDatabaseScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Basmati rice, 130 kcal per 100 g' }));
    expect(screen.getByLabelText('Protein 2.7 g')).toBeOnTheScreen();
    expect(screen.getByText('Usual portion 150 g (from 50 to 300 g)')).toBeOnTheScreen();
    expect(screen.getByText('Vegan')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Exclude from my diet plans' }));

    expect(mockPush).toHaveBeenCalledWith({ pathname: '/excluded-foods', params: { add: '5' } });
  });

  it('filters by category', async () => {
    mockListFoods.mockResolvedValue(page([food(5)], 1));
    await renderWithTheme(<FoodDatabaseScreen />);
    await screen.findByText('1 food');

    await fireEvent.press(screen.getByRole('button', { name: 'Category: All categories' }));
    await fireEvent.press(await screen.findByRole('radio', { name: 'Grains' }));

    await waitFor(() =>
      expect(mockListFoods).toHaveBeenLastCalledWith(
        expect.objectContaining({ q: '', categoryId: 2, customOnly: false }),
        0,
      ),
    );
  });

  it('lists only the user’s own foods and opens one to change it (M-27, FR-P13)', async () => {
    const bar = food(9, { name: 'Protein bar', cals_per_100g: 500, is_custom: true });
    mockListFoods.mockResolvedValue(page([bar], 1));
    await renderWithTheme(<FoodDatabaseScreen />);
    await screen.findByText('1 food');

    await fireEvent.press(screen.getByRole('radio', { name: 'My foods' }));
    await waitFor(() =>
      expect(mockListFoods).toHaveBeenLastCalledWith(
        expect.objectContaining({ categoryId: null, customOnly: true }),
        0,
      ),
    );
    // Own foods have no category
    expect(screen.queryByRole('button', { name: 'Category: All categories' })).not.toBeOnTheScreen();
    expect(screen.getByText('My food')).toBeOnTheScreen();

    await fireEvent.press(screen.getByRole('button', { name: 'Protein bar, my food, 500 kcal per 100 g' }));
    // Excluded foods only shape generated plans, so an own food is not offered there
    expect(screen.queryByRole('button', { name: 'Exclude from my diet plans' })).not.toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Edit or delete Protein bar' }));
    expect(mockPush).toHaveBeenCalledWith({ pathname: '/food-form', params: { id: '9' } });
  });

  it('adds an own food and says when there is none yet', async () => {
    mockListFoods.mockResolvedValue(page([], 0));
    await renderWithTheme(<FoodDatabaseScreen />);
    await fireEvent.press(await screen.findByRole('radio', { name: 'My foods' }));
    expect(
      await screen.findByText('You have no own foods yet. Add one with the values from its label.'),
    ).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Add your own food' }));
    expect(mockPush).toHaveBeenCalledWith('/food-form');
  });
});
