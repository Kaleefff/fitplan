import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import LogMealScreen from '@/app/log-meal';
import type { DietPlan } from '@/diet/diet-api';
import { renderWithTheme } from '@/test-utils';
import { addDays, isoDate } from '@/utils/dates';

const mockBack = jest.fn();
let mockParams: { date?: string } = {};
jest.mock('expo-router', () => ({
  router: { back: () => mockBack() },
  useLocalSearchParams: () => mockParams,
}));
jest.mock('expo-crypto', () => ({ randomUUID: () => '1b4e28ba-2fa1-11d2-883f-0016d3cca427' }));

const mockActivePlan = jest.fn();
const mockSearchFoods = jest.fn();
jest.mock('@/diet/diet-api', () => ({
  ...jest.requireActual('@/diet/diet-api'),
  getActiveDietPlan: () => mockActivePlan(),
  searchFoods: (...args: unknown[]) => mockSearchFoods(...args),
}));
const mockSummary = jest.fn();
const mockCreate = jest.fn();
jest.mock('@/nutrition/nutrition-api', () => ({
  ...jest.requireActual('@/nutrition/nutrition-api'),
  getDailySummary: (...args: unknown[]) => mockSummary(...args),
  createNutritionLog: (...args: unknown[]) => mockCreate(...args),
}));

const today = isoDate();
const UUID = '1b4e28ba-2fa1-11d2-883f-0016d3cca427';

// Started today, so today's meals are those of day 1
const plan: DietPlan = {
  id: 1,
  name: 'Plan',
  source: 'generated',
  warnings: [],
  goal: 'maintenance',
  diet_type: 'omnivore',
  meals_per_day: 3,
  generated_at: '2026-11-01T10:00:00Z',
  start_date: today,
  end_date: addDays(today, 6),
  daily_cal_goal: 2400,
  protein_goal: 120,
  fat_goal: 70,
  carbs_goal: 300,
  status: 'active',
  meals: [
    {
      id: 11,
      day_index: 1,
      meal_type: 'breakfast',
      meal_order: 1,
      planned_time: '08:00:00',
      planned_cals: 610,
      planned_protein: 30,
      planned_fat: 15,
      planned_carbs: 80,
      items: [
        { food_item_id: 1, name: 'Oats', grams: 80, allergy_warning: false },
        { food_item_id: 2, name: 'Milk', grams: 250, allergy_warning: false },
      ],
    },
    {
      id: 12,
      day_index: 1,
      meal_type: 'lunch',
      meal_order: 2,
      planned_time: '13:00:00',
      planned_cals: 820,
      planned_protein: 50,
      planned_fat: 20,
      planned_carbs: 100,
      items: [{ food_item_id: 3, name: 'Chicken', grams: 180, allergy_warning: false }],
    },
    {
      id: 21,
      day_index: 2,
      meal_type: 'breakfast',
      meal_order: 1,
      planned_time: '08:00:00',
      planned_cals: 600,
      planned_protein: 30,
      planned_fat: 15,
      planned_carbs: 80,
      items: [{ food_item_id: 4, name: 'Eggs', grams: 120, allergy_warning: false }],
    },
  ],
};

const emptyDay = { date: today, targets: null, totals: { kcal: 0, protein: 0, fat: 0, carbs: 0 }, logs: [] };

describe('LogMealScreen (M-14)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockParams = {};
    mockActivePlan.mockResolvedValue(plan);
    mockSummary.mockResolvedValue({ ...emptyDay, logs: [{ planned_meal_id: 12 }] });
  });

  it("logs a planned meal of today's plan day with the hunger levels", async () => {
    mockCreate.mockResolvedValue({ id: 1 });
    await renderWithTheme(<LogMealScreen />);

    const breakfast = await screen.findByRole('radio', { name: /^Breakfast at 08:00, 610 kcal: Oats, Milk/ });
    // Lunch is logged already; the meal of day 2 is not shown
    expect(screen.getByRole('radio', { name: /^Lunch at 13:00, 820 kcal, already logged/ })).toBeOnTheScreen();
    expect(screen.queryByText('Eggs')).not.toBeOnTheScreen();
    await fireEvent.press(breakfast);
    expect(screen.getByRole('button', { name: 'Oats, 80 grams' })).toBeOnTheScreen();

    await fireEvent.press(screen.getAllByRole('radio', { name: '6' })[0]);
    await fireEvent.press(screen.getByRole('button', { name: 'Save meal' }));

    expect(mockCreate).toHaveBeenCalledWith({
      client_uuid: UUID,
      log_date: today,
      meal_type: 'breakfast',
      planned_meal_id: 11,
      hunger_level_before: 6,
      hunger_level_after: null,
      items: [
        { food_item_id: 1, grams: 80 },
        { food_item_id: 2, grams: 250 },
      ],
    });
    expect(mockBack).toHaveBeenCalled();
  });

  it('adds foods from the database, changes the grams and logs them for an earlier day', async () => {
    mockParams = { date: addDays(today, -1) };
    mockActivePlan.mockResolvedValue(null);
    mockSearchFoods.mockResolvedValue([{ id: 9, name: 'Banana', cals_per_100g: 89, default_portion_g: 120 }]);
    mockCreate.mockResolvedValue({ id: 2 });
    await renderWithTheme(<LogMealScreen />);

    expect(await screen.findByText('No planned meals on this day. Add the foods below.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('radio', { name: 'Snack' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Add a food' }));
    await fireEvent.changeText(screen.getByLabelText('Find a food'), 'banana');
    await fireEvent.press(await screen.findByRole('button', { name: 'Banana, 89 kcal per 100 g' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Add Banana' }));
    expect(screen.getByText('about 107 kcal')).toBeOnTheScreen();

    await fireEvent.press(screen.getByRole('button', { name: /^Banana, 120 grams/ }));
    await fireEvent.changeText(screen.getByLabelText('Grams'), '150');
    await fireEvent.press(screen.getByRole('button', { name: 'Save grams' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Save meal' }));

    expect(mockCreate).toHaveBeenCalledWith(
      expect.objectContaining({
        log_date: addDays(today, -1),
        meal_type: 'snack',
        planned_meal_id: null,
        items: [{ food_item_id: 9, grams: 150 }],
      }),
    );
  });

  it('asks for a food before saving', async () => {
    await renderWithTheme(<LogMealScreen />);
    await screen.findByRole('radio', { name: /^Breakfast at 08:00/ });

    await fireEvent.press(screen.getByRole('button', { name: 'Save meal' }));

    expect(screen.getByText('Add at least one food, or pick a meal from your plan.')).toBeOnTheScreen();
    expect(mockCreate).not.toHaveBeenCalled();
  });

  it('shows why the server refused the meal and keeps the form', async () => {
    mockCreate.mockRejectedValue(
      new ApiError(422, 'validation_error', 'Invalid', [{ field: 'body.items.0', code: 'not_found', message: 'x' }]),
    );
    await renderWithTheme(<LogMealScreen />);
    await fireEvent.press(await screen.findByRole('radio', { name: /^Breakfast at 08:00/ }));

    await fireEvent.press(screen.getByRole('button', { name: 'Save meal' }));

    expect(
      await screen.findByText('One of the foods is no longer in the database. Remove it and pick another one.'),
    ).toBeOnTheScreen();
    expect(mockBack).not.toHaveBeenCalled();
  });
});
