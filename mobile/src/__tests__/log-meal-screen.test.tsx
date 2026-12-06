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
const mockCreateFood = jest.fn();
jest.mock('@/foods/own-food', () => ({
  ...jest.requireActual('@/foods/own-food'),
  createOwnFood: (...args: unknown[]) => mockCreateFood(...args),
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
    expect(screen.getByText('Logging for today')).toBeOnTheScreen();
    expect(screen.getByText('No foods yet. Pick a planned meal above or add a food.')).toBeOnTheScreen();

    // Picking the logged lunch warns that saving logs it again; a second tap clears it
    const lunch = screen.getByRole('radio', { name: /^Lunch at 13:00/ });
    await fireEvent.press(lunch);
    expect(
      screen.getByText('This meal is already logged for this day. Saving logs it a second time.'),
    ).toBeOnTheScreen();
    await fireEvent.press(lunch);
    expect(screen.queryByText(/already logged for this day/)).not.toBeOnTheScreen();

    await fireEvent.press(breakfast);
    expect(screen.getByRole('button', { name: 'Oats, 80 grams' })).toBeOnTheScreen();

    await fireEvent.press(screen.getAllByRole('radio', { name: '6' })[0]);
    await fireEvent.press(screen.getByRole('button', { name: 'Save meal' }));

    expect(mockCreate).toHaveBeenCalledWith(
      {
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
      },
      { 1: 'Oats', 2: 'Milk' },
    );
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
    expect(screen.getByRole('button', { name: 'Remove from meal' })).toBeOnTheScreen();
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
      // The names show the meal in the food log while it waits to be sent offline (M-20)
      { 9: 'Banana' },
    );
  });

  it('asks for a food before saving', async () => {
    await renderWithTheme(<LogMealScreen />);
    await screen.findByRole('radio', { name: /^Breakfast at 08:00/ });

    await fireEvent.press(screen.getByRole('button', { name: 'Save meal' }));

    expect(screen.getByText('Add at least one food or product, or pick a meal from your plan.')).toBeOnTheScreen();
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

  it('logs a one-off product with the values as entered (M-27, FR-P14)', async () => {
    mockActivePlan.mockResolvedValue(null);
    mockCreate.mockResolvedValue({ id: 3 });
    await renderWithTheme(<LogMealScreen />);
    await screen.findByText('No planned meals on this day. Add the foods below.');

    await fireEvent.press(screen.getByRole('button', { name: 'Add a one-off product' }));
    await fireEvent.changeText(screen.getByLabelText('Product name'), 'Chocolate bar');
    await fireEvent.changeText(screen.getByLabelText('Calories'), '244');
    await fireEvent.changeText(screen.getByLabelText('Protein'), '4.3');
    await fireEvent.changeText(screen.getByLabelText('Fat'), '12');
    await fireEvent.changeText(screen.getByLabelText('Carbs'), '30.5');
    await fireEvent.press(screen.getByRole('button', { name: 'Add product' }));
    expect(screen.getByRole('button', { name: 'Chocolate bar, one-off, 244 kcal' })).toBeOnTheScreen();
    expect(screen.getByText('about 244 kcal')).toBeOnTheScreen();

    // Changing it keeps one row
    await fireEvent.press(screen.getByRole('button', { name: 'Chocolate bar, one-off, 244 kcal' }));
    await fireEvent.changeText(screen.getByLabelText('Grams you ate (optional)'), '50');
    await fireEvent.press(screen.getByRole('button', { name: 'Save product' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Save meal' }));

    expect(mockCreate).toHaveBeenCalledWith(
      expect.objectContaining({
        items: [],
        custom_items: [{ name: 'Chocolate bar', grams: 50, kcal: 244, protein: 4.3, fat: 12, carbs: 30.5 }],
      }),
      {},
    );
    expect(mockCreateFood).not.toHaveBeenCalled();
  });

  it('saves a product as an own food for later and logs it as a food', async () => {
    mockActivePlan.mockResolvedValue(null);
    mockCreate.mockResolvedValue({ id: 4 });
    mockCreateFood.mockResolvedValue({ id: 77, name: 'Protein bar', cals_per_100g: 500, default_portion_g: 50 });
    await renderWithTheme(<LogMealScreen />);
    await screen.findByText('No planned meals on this day. Add the foods below.');

    await fireEvent.press(screen.getByRole('button', { name: 'Add a one-off product' }));
    await fireEvent.changeText(screen.getByLabelText('Product name'), 'Protein bar');
    await fireEvent.changeText(screen.getByLabelText('Calories'), '250');
    await fireEvent.changeText(screen.getByLabelText('Protein'), '10');
    await fireEvent.changeText(screen.getByLabelText('Fat'), '9');
    await fireEvent.changeText(screen.getByLabelText('Carbs'), '30');
    await fireEvent.press(screen.getByRole('checkbox', { name: /^Save as my food/ }));
    await fireEvent.press(screen.getByRole('button', { name: 'Save and add' }));
    expect(screen.getByText('Enter the grams you ate, to save it as your food.')).toBeOnTheScreen();

    await fireEvent.changeText(screen.getByLabelText('Grams you ate'), '50');
    await fireEvent.press(screen.getByRole('button', { name: 'Save and add' }));
    // algorithms.md 13.4 vector: a 50 g bar → per 100 g 500 kcal, P 20, F 18, C 60
    expect(mockCreateFood).toHaveBeenCalledWith(
      expect.objectContaining({
        name: 'Protein bar',
        cals_per_100g: 500,
        protein_per_100g: 20,
        fat_per_100g: 18,
        carbs_per_100g: 60,
        serving_g: 50,
      }),
    );
    expect(await screen.findByText('Protein bar is saved in your foods and added to this meal.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Save meal' }));
    expect(mockCreate).toHaveBeenCalledWith(expect.objectContaining({ items: [{ food_item_id: 77, grams: 50 }] }), {
      77: 'Protein bar',
    });
    expect(mockCreate.mock.calls[0][0].custom_items).toBeUndefined();
  });

  it('keeps the product when its name is already one of the user’s foods', async () => {
    mockActivePlan.mockResolvedValue(null);
    mockCreateFood.mockRejectedValue(
      new ApiError(409, 'conflict', 'Taken', [{ field: 'body.name', code: 'duplicate', message: 'x' }]),
    );
    await renderWithTheme(<LogMealScreen />);
    await screen.findByText('No planned meals on this day. Add the foods below.');
    await fireEvent.press(screen.getByRole('button', { name: 'Add a one-off product' }));
    await fireEvent.changeText(screen.getByLabelText('Product name'), 'Protein bar');
    for (const label of ['Calories', 'Protein', 'Fat', 'Carbs']) {
      await fireEvent.changeText(screen.getByLabelText(label), '10');
    }
    await fireEvent.press(screen.getByRole('checkbox', { name: /^Save as my food/ }));
    await fireEvent.changeText(screen.getByLabelText('Grams you ate'), '50');
    await fireEvent.press(screen.getByRole('button', { name: 'Save and add' }));

    expect(await screen.findByText('You already have a food with this name.')).toBeOnTheScreen();
    expect(screen.getByLabelText('Product name')).toHaveDisplayValue('Protein bar');
  });
});
