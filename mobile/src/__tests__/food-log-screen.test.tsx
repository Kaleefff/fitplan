import { fireEvent, screen } from '@testing-library/react-native';
import { useEffect } from 'react';

import { ApiError } from '@/api/errors';
import FoodLogScreen from '@/app/food-log';
import type { DailySummary, NutritionLog } from '@/nutrition/nutrition-api';
import { renderWithTheme } from '@/test-utils';
import { addDays, isoDate } from '@/utils/dates';

const mockUseEffect = useEffect;
const mockPush = jest.fn();
jest.mock('expo-router', () => ({
  router: { push: (...args: unknown[]) => mockPush(...args) },
  useLocalSearchParams: () => ({}),
  // Runs again when its dependencies change, as the real hook does on focus
  useFocusEffect: (effect: () => void) => mockUseEffect(effect, [effect]),
}));

const mockSummary = jest.fn();
const mockDelete = jest.fn();
jest.mock('@/nutrition/nutrition-api', () => ({
  ...jest.requireActual('@/nutrition/nutrition-api'),
  getDailySummary: (...args: unknown[]) => mockSummary(...args),
  deleteNutritionLog: (...args: unknown[]) => mockDelete(...args),
}));

const today = isoDate();

const log = (extra: Partial<NutritionLog>): NutritionLog => ({
  id: 7,
  client_uuid: '1b4e28ba-2fa1-11d2-883f-0016d3cca427',
  log_date: today,
  meal_type: 'breakfast',
  planned_meal_id: null,
  actual_cals: 512.4,
  actual_protein: 30.25,
  actual_fat: 12,
  actual_carbs: 70,
  hunger_level_before: 7,
  hunger_level_after: 2,
  logged_at: `${today}T08:10:00Z`,
  items: [
    { food_item_id: 1, name: 'Oats', grams: 80 },
    { food_item_id: 2, name: 'Milk', grams: 250 },
  ],
  ...extra,
});

const summary = (extra: Partial<DailySummary> = {}): DailySummary => ({
  date: today,
  targets: { kcal: 2400, protein: 120, fat: 70, carbs: 300 },
  totals: { kcal: 512.4, protein: 30.25, fat: 12, carbs: 70 },
  remaining: { kcal: 1887.6, protein: 89.75, fat: 58, carbs: 230 },
  avg_hunger_before: 7,
  avg_hunger_after: 2,
  logs: [log({})],
  ...extra,
});

describe('FoodLogScreen (M-14)', () => {
  beforeEach(() => jest.clearAllMocks());

  it("shows the day's totals against the targets and its meals", async () => {
    mockSummary.mockResolvedValue(summary());
    await renderWithTheme(<FoodLogScreen />);

    expect(await screen.findByLabelText('Calories: 512 kcal of 2400 kcal, 1888 kcal left')).toBeOnTheScreen();
    expect(screen.getByLabelText('Protein: 30.3 g of 120 g, 89.8 g left')).toBeOnTheScreen();
    expect(mockSummary).toHaveBeenCalledWith(today);
    expect(screen.getByText('Oats 80 g · Milk 250 g')).toBeOnTheScreen();
    expect(screen.getByText('Hunger 7 before · 2 after')).toBeOnTheScreen();
    expect(screen.getByText('Average hunger: before 7, after 2')).toBeOnTheScreen();
  });

  it('says how much is over the target and works without a diet plan', async () => {
    mockSummary.mockResolvedValue(
      summary({ targets: null, remaining: null, totals: { kcal: 2600, protein: 0, fat: 0, carbs: 0 } }),
    );
    await renderWithTheme(<FoodLogScreen />);

    expect(await screen.findByText('Accept a diet plan to compare the day with your targets.')).toBeOnTheScreen();
    expect(screen.getByLabelText('Calories: 2600 kcal')).toBeOnTheScreen();
  });

  it('opens "Log a meal" for the shown day', async () => {
    mockSummary.mockResolvedValue(summary({ logs: [] }));
    await renderWithTheme(<FoodLogScreen />);

    expect(await screen.findByText('No meals logged on this day yet.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Previous day' }));
    expect(await screen.findByText('Yesterday')).toBeOnTheScreen();
    expect(mockSummary).toHaveBeenLastCalledWith(addDays(today, -1));
    await fireEvent.press(screen.getByRole('button', { name: 'Log a meal' }));

    expect(mockPush).toHaveBeenCalledWith({ pathname: '/log-meal', params: { date: addDays(today, -1) } });
  });

  it('cannot go past today', async () => {
    mockSummary.mockResolvedValue(summary());
    await renderWithTheme(<FoodLogScreen />);

    expect(await screen.findByRole('button', { name: 'Next day' })).toBeDisabled();
  });

  it('deletes a meal after the confirmation and loads the totals again', async () => {
    mockSummary.mockResolvedValueOnce(summary()).mockResolvedValue(summary({ logs: [] }));
    mockDelete.mockResolvedValue(undefined);
    await renderWithTheme(<FoodLogScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Delete breakfast' }));
    expect(screen.getByText(/It no longer counts towards the day's totals/)).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Delete' }));

    expect(mockDelete).toHaveBeenCalledWith(7);
    expect(await screen.findByText('The breakfast was deleted.')).toBeOnTheScreen();
    expect(await screen.findByText('No meals logged on this day yet.')).toBeOnTheScreen();
  });

  it('offers a retry when the day cannot be loaded', async () => {
    mockSummary.mockRejectedValueOnce(new ApiError(0, 'network_error', 'offline')).mockResolvedValue(summary());
    await renderWithTheme(<FoodLogScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Oats 80 g · Milk 250 g')).toBeOnTheScreen();
  });
});
