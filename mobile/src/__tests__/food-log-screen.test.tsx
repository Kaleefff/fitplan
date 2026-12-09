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
const mockSuggestions = jest.fn();
const mockCreate = jest.fn();
const mockActivePlan = jest.fn();
jest.mock('@/nutrition/nutrition-api', () => ({
  ...jest.requireActual('@/nutrition/nutrition-api'),
  getDailySummary: (...args: unknown[]) => mockSummary(...args),
  deleteNutritionLog: (...args: unknown[]) => mockDelete(...args),
  getSuggestions: () => mockSuggestions(),
  createNutritionLog: (...args: unknown[]) => mockCreate(...args),
}));
jest.mock('@/diet/diet-api', () => ({
  ...jest.requireActual('@/diet/diet-api'),
  getActiveDietPlan: () => mockActivePlan(),
}));
jest.mock('expo-crypto', () => ({ randomUUID: () => '9a4e28ba-2fa1-11d2-883f-0016d3cca427' }));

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
  custom_items: [],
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
  beforeEach(() => {
    jest.clearAllMocks();
    mockSuggestions.mockResolvedValue(null);
  });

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

  // algorithms.md 13.5 vector: 100 g of chicken + one-off "Chocolate bar" → 409 kcal, P 35.30, F 15.57, C 30.50
  it('shows an own food and a one-off product with the totals of the API (M-27 Done)', async () => {
    mockSummary.mockResolvedValue(
      summary({
        totals: { kcal: 409, protein: 35.3, fat: 15.57, carbs: 30.5 },
        logs: [
          log({
            actual_cals: 409,
            actual_protein: 35.3,
            actual_fat: 15.57,
            actual_carbs: 30.5,
            items: [{ food_item_id: 3, name: 'Chicken breast, roasted', grams: 100 }],
            custom_items: [
              { id: 1, name: 'Chocolate bar', grams: null, kcal: 244, protein: 4.3, fat: 12, carbs: 30.5 },
            ],
          }),
        ],
      }),
    );
    await renderWithTheme(<FoodLogScreen />);

    expect(await screen.findByLabelText('Calories: 409 kcal of 2400 kcal, 1991 kcal left')).toBeOnTheScreen();
    expect(screen.getByText('Chicken breast, roasted 100 g · Chocolate bar (one-off)')).toBeOnTheScreen();
    expect(screen.getByText('Protein 35.3 g · fat 15.6 g · carbs 30.5 g')).toBeOnTheScreen();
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

    expect(mockDelete).toHaveBeenCalledWith(expect.objectContaining({ id: 7, client_uuid: log({}).client_uuid }));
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

const suggestions = {
  status: 'ok' as const,
  remaining: { kcal: 1887.6, protein: 89.75, fat: 58, carbs: 230 },
  suggestions: [
    {
      kind: 'planned_meal' as const,
      meal_id: 12,
      food_item_id: null,
      name: 'Lunch from your plan',
      grams: 430,
      nutrition: { kcal: 820, protein: 50, fat: 20, carbs: 100 },
    },
    {
      kind: 'food' as const,
      food_item_id: 9,
      meal_id: null,
      name: 'Greek yogurt',
      grams: 200,
      nutrition: { kcal: 194, protein: 20, fat: 10, carbs: 7.2 },
    },
  ],
};

describe('FoodLogScreen suggestions (M-16)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    // A new object per answer, as from the network
    mockSummary.mockImplementation(() => Promise.resolve(summary()));
  });

  it('adds a suggested food with one tap and loads the suggestions again', async () => {
    mockSuggestions.mockResolvedValueOnce(suggestions).mockResolvedValue({ ...suggestions, suggestions: [] });
    mockCreate.mockResolvedValue({ id: 8 });
    await renderWithTheme(<FoodLogScreen />);

    expect(await screen.findByText(/^1888 kcal left today\./)).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Add Greek yogurt, 200 g, 194 kcal' }));

    expect(mockCreate).toHaveBeenCalledWith({
      client_uuid: '9a4e28ba-2fa1-11d2-883f-0016d3cca427',
      log_date: today,
      meal_type: expect.any(String),
      planned_meal_id: null,
      hunger_level_before: null,
      hunger_level_after: null,
      items: [{ food_item_id: 9, grams: 200 }],
    });
    expect(await screen.findByText("Greek yogurt was added to today's log.")).toBeOnTheScreen();
    // The new summary loads the suggestions again
    expect(await screen.findByText('No food fits what is left today.')).toBeOnTheScreen();
    expect(mockSummary).toHaveBeenCalledTimes(2);
    expect(mockSuggestions).toHaveBeenCalledTimes(2);
  });

  it('logs a suggested planned meal with its foods and its link to the plan', async () => {
    mockSuggestions.mockResolvedValue(suggestions);
    mockActivePlan.mockResolvedValue({
      meals: [{ id: 12, meal_type: 'lunch', items: [{ food_item_id: 3, name: 'Chicken', grams: 180 }] }],
    });
    mockCreate.mockResolvedValue({ id: 9 });
    await renderWithTheme(<FoodLogScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: /^Add Lunch from your plan/ }));

    expect(mockCreate).toHaveBeenCalledWith(
      expect.objectContaining({ meal_type: 'lunch', planned_meal_id: 12, items: [{ food_item_id: 3, grams: 180 }] }),
    );
  });

  it('says when the calorie target is reached', async () => {
    mockSuggestions.mockResolvedValue({ ...suggestions, status: 'target_reached', suggestions: [] });
    await renderWithTheme(<FoodLogScreen />);

    expect(
      await screen.findByText("You have reached today's calorie target. Nothing more to suggest."),
    ).toBeOnTheScreen();
  });

  it('shows no suggestions for an earlier day', async () => {
    mockSuggestions.mockResolvedValue(suggestions);
    await renderWithTheme(<FoodLogScreen />);
    await screen.findByText('Suggestions for today');

    await fireEvent.press(screen.getByRole('button', { name: 'Previous day' }));

    expect(await screen.findByText('Yesterday')).toBeOnTheScreen();
    expect(screen.queryByText('Suggestions for today')).not.toBeOnTheScreen();
  });
});
