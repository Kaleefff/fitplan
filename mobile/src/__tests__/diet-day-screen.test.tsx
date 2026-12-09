import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import DietDayScreen from '@/app/diet-day';
import type { DietPlan, FoodItem } from '@/diet/diet-api';
import { renderWithTheme } from '@/test-utils';

const mockBack = jest.fn();
jest.mock('expo-router', () => ({
  router: { back: () => mockBack() },
  useLocalSearchParams: () => ({ planId: '9', day: '2' }),
}));

const mockGetPlan = jest.fn();
const mockReplaceDay = jest.fn();
const mockSearch = jest.fn();
jest.mock('@/diet/diet-api', () => ({
  ...jest.requireActual('@/diet/diet-api'),
  getDietPlan: (...args: unknown[]) => mockGetPlan(...args),
  replaceDietDay: (...args: unknown[]) => mockReplaceDay(...args),
  searchFoods: (...args: unknown[]) => mockSearch(...args),
}));
const mockGetAllergies = jest.fn();
jest.mock('@/profile/profile-api', () => ({
  ...jest.requireActual('@/profile/profile-api'),
  getAllergies: () => mockGetAllergies(),
}));

const plan: DietPlan = {
  id: 9,
  name: 'Cut',
  source: 'custom',
  warnings: [],
  goal: 'weight_loss',
  diet_type: 'omnivore',
  meals_per_day: 3,
  generated_at: '2026-12-01T10:00:00Z',
  start_date: null,
  end_date: null,
  daily_cal_goal: 2000,
  protein_goal: 150,
  fat_goal: 60,
  carbs_goal: 200,
  status: 'draft',
  dietary_restrictions: null,
  meals: [
    {
      id: 31,
      day_index: 2,
      meal_type: 'breakfast',
      meal_order: 1,
      planned_time: '07:30:00',
      planned_cals: 400,
      planned_protein: 20,
      planned_fat: 10,
      planned_carbs: 50,
      items: [
        { food_item_id: 1, name: 'Oats', grams: 80, allergy_warning: false },
        { food_item_id: 2, name: 'Milk', grams: 200, allergy_warning: true },
      ],
    },
  ],
};

const peanuts = {
  id: 5,
  name: 'Peanut butter',
  cals_per_100g: 588,
  default_portion_g: 30,
  allergen_ids: [4],
  is_custom: false,
} as FoodItem;

const press = (name: string | RegExp) => fireEvent.press(screen.getByRole('button', { name }));

describe('DietDayScreen (M-26, FR-P12, FR-P16)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockGetPlan.mockResolvedValue(plan);
    mockGetAllergies.mockResolvedValue([{ id: 4, name: 'Peanuts' }]);
    mockReplaceDay.mockResolvedValue(plan);
    mockSearch.mockResolvedValue([peanuts]);
  });

  it('shows the day’s meals with the allergy flag from the server', async () => {
    await renderWithTheme(<DietDayScreen />);
    expect(await screen.findByRole('header', { name: 'Meal 1: Breakfast' })).toBeOnTheScreen();
    expect(screen.getByLabelText('Time of meal 1 (optional)')).toHaveDisplayValue('07:30');
    expect(screen.getByLabelText('Grams of Oats')).toHaveDisplayValue('80');
    expect(screen.getByLabelText('Warning: Milk: Has one of your allergens.')).toBeOnTheScreen();
  });

  it('changes the day and sends it merged by id', async () => {
    await renderWithTheme(<DietDayScreen />);
    await fireEvent.changeText(await screen.findByLabelText('Grams of Oats'), '90');
    await press('Remove Milk from meal 1');

    await press('Add a meal');
    expect(screen.getByRole('header', { name: 'Meal 2: Lunch' })).toBeOnTheScreen();
    await press('Add a food to meal 2');
    await fireEvent.changeText(screen.getByLabelText('Find a food'), 'pea');
    await fireEvent.press(await screen.findByRole('button', { name: /^Peanut butter/ }));
    expect(screen.getByLabelText('Grams of Peanut butter')).toHaveDisplayValue('30');
    await press('Add Peanut butter');
    // A new food with one of the user's allergens is flagged before saving
    expect(screen.getByLabelText('Warning: Peanut butter: Has one of your allergens.')).toBeOnTheScreen();

    await press('Save this day');
    expect(mockReplaceDay).toHaveBeenCalledWith(9, 2, [
      { id: 31, meal_type: 'breakfast', planned_time: '07:30', items: [{ food_item_id: 1, grams: 90 }] },
      { meal_type: 'lunch', items: [{ food_item_id: 5, grams: 30 }] },
    ]);
    expect(mockBack).toHaveBeenCalled();
  });

  it('checks the meals before sending', async () => {
    await renderWithTheme(<DietDayScreen />);
    await fireEvent.changeText(await screen.findByLabelText('Grams of Oats'), '2500');
    await fireEvent.changeText(screen.getByLabelText('Time of meal 1 (optional)'), '7:3');
    await press('Add a meal');
    await press('Save this day');

    expect(screen.getByText('Enter 1 to 2000 g.')).toBeOnTheScreen();
    expect(screen.getByText('Enter the time as HH:MM, for example 08:00.')).toBeOnTheScreen();
    expect(screen.getByText('Add at least one food, or remove the meal.')).toBeOnTheScreen();
    expect(mockReplaceDay).not.toHaveBeenCalled();
  });

  it('offers no more meals than the plan has a day, and clears a day', async () => {
    await renderWithTheme(<DietDayScreen />);
    await screen.findByRole('button', { name: 'Add a meal' });
    await press('Add a meal');
    await press('Add a meal');
    expect(screen.queryByRole('button', { name: 'Add a meal' })).not.toBeOnTheScreen();
    expect(screen.getByText('This plan has 3 meals a day.')).toBeOnTheScreen();

    await press('Remove meal 3');
    await press('Remove meal 2');
    await press('Remove meal 1');
    expect(screen.getByText('No meals on this day yet.')).toBeOnTheScreen();
    await press('Save this day');
    expect(mockReplaceDay).toHaveBeenCalledWith(9, 2, []);
  });

  it('names the food the server no longer knows', async () => {
    mockReplaceDay.mockRejectedValue(
      new ApiError(422, 'validation_error', 'Unknown food', [
        { field: 'body.meals.0.items.1.food_item_id', code: 'unknown_food', message: 'Unknown food' },
      ]),
    );
    await renderWithTheme(<DietDayScreen />);
    await screen.findByLabelText('Grams of Oats');
    await press('Save this day');
    expect(
      await screen.findByText('Breakfast: Milk is no longer available. Remove it and pick another food.'),
    ).toBeOnTheScreen();
  });

  it('explains a plan that has ended', async () => {
    mockReplaceDay.mockRejectedValue(new ApiError(409, 'conflict', 'Archived', []));
    await renderWithTheme(<DietDayScreen />);
    await screen.findByLabelText('Grams of Oats');
    await press('Save this day');
    expect(await screen.findByText('This plan has ended, so it can no longer be changed.')).toBeOnTheScreen();
  });
});
