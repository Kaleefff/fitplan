import { ApiError } from '@/api/errors';
import type { DietPlan, FoodItem } from '@/diet/diet-api';
import { addFood, estimateKcal, itemsOfMeal, removeItem, setGrams } from '@/nutrition/meal-form';
import {
  logErrorMessage,
  loggedMealIds,
  logOfPlannedMeal,
  logOfSuggestion,
  plannedMealsOn,
  share,
  suggestionKey,
  type DailySummary,
  type NutritionLog,
  type Suggestion,
} from '@/nutrition/nutrition-api';

const meal = (id: number, day: number, order: number): DietPlan['meals'][number] => ({
  id,
  day_index: day,
  meal_type: order === 1 ? 'breakfast' : 'lunch',
  meal_order: order,
  planned_time: order === 1 ? '08:00:00' : '13:00:00',
  planned_cals: 600,
  planned_protein: 30,
  planned_fat: 20,
  planned_carbs: 70,
  items: [{ food_item_id: id * 10, name: `Food ${id}`, grams: 150, allergy_warning: false }],
});

const plan = (start: string | null): DietPlan => ({
  id: 1,
  name: 'Plan',
  source: 'generated',
  warnings: [],
  goal: 'maintenance',
  diet_type: 'omnivore',
  meals_per_day: 3,
  generated_at: '2026-11-01T10:00:00Z',
  start_date: start,
  end_date: null,
  daily_cal_goal: 2400,
  protein_goal: 120,
  fat_goal: 70,
  carbs_goal: 300,
  status: 'active',
  meals: [meal(3, 2, 2), meal(1, 1, 1), meal(2, 1, 2), meal(4, 2, 1)],
});

const food = (id: number, kcal: number): FoodItem => ({
  id,
  name: `Food ${id}`,
  cals_per_100g: kcal,
  protein_per_100g: 10,
  fat_per_100g: 5,
  carbs_per_100g: 20,
  diet_role: 'carb',
  suitable_meal_types: ['lunch'],
  is_vegetarian: true,
  is_vegan: true,
  default_portion_g: 100,
  min_portion_g: 50,
  max_portion_g: 300,
  portion_step_g: 10,
  category_ids: [],
  allergen_ids: [],
  is_custom: false,
});

describe('nutrition API helpers (M-14)', () => {
  it("lists the plan day's meals in order for a date (algorithms.md 5.1)", () => {
    // The plan started on Monday 16 Nov: Tuesday is day 2, the next Monday day 1 again
    expect(plannedMealsOn(plan('2026-11-16'), '2026-11-17').map((m) => m.id)).toEqual([4, 3]);
    expect(plannedMealsOn(plan('2026-11-16'), '2026-11-23').map((m) => m.id)).toEqual([1, 2]);
    expect(plannedMealsOn(plan(null), '2026-11-17')).toEqual([]);
  });

  it('logs a planned meal with its type and foods, linked for diet compliance', () => {
    expect(logOfPlannedMeal(meal(3, 2, 2))).toEqual({
      meal_type: 'lunch',
      planned_meal_id: 3,
      items: [{ food_item_id: 30, grams: 150 }],
    });
  });

  it('knows which planned meals are logged', () => {
    const logs = [{ planned_meal_id: 3 }, { planned_meal_id: null }] as NutritionLog[];
    expect([...loggedMealIds({ logs } as DailySummary)]).toEqual([3]);
  });

  it('fills the bar up to the target', () => {
    expect(share(500, 2000)).toBe(0.25);
    expect(share(2500, 2000)).toBe(1);
    expect(share(100, 0)).toBe(0);
  });

  it('explains the server errors of a log', () => {
    const error = (code: string) =>
      new ApiError(422, 'validation_error', 'Invalid', [{ field: 'body.items', code, message: 'x' }]);
    expect(logErrorMessage(error('duplicate'))).toMatch(/twice/);
    expect(logErrorMessage(error('too_large'))).toMatch(/too large/);
    expect(logErrorMessage(error('future_date'))).toMatch(/today or an earlier day/);
    expect(logErrorMessage(error('not_found'))).toMatch(/no longer in the database/);
    expect(logErrorMessage(new ApiError(0, 'network_error', 'offline'))).toMatch(/Cannot reach the server/);
  });
});

describe('meal form', () => {
  it('keeps one row per food and adds the grams of a repeat', () => {
    const once = addFood([], food(5, 130), 100);
    const twice = addFood(once, food(5, 130), 50.25);
    expect(twice).toEqual([{ food_item_id: 5, name: 'Food 5', grams: 150.3, kcalPer100g: 130 }]);
  });

  it('changes and removes foods', () => {
    const items = addFood(addFood([], food(1, 100), 100), food(2, 200), 50);
    expect(setGrams(items, 1, 80)[1].grams).toBe(80);
    expect(removeItem(items, 0).map((item) => item.food_item_id)).toEqual([2]);
  });

  it('estimates kcal only when every food is known', () => {
    const items = addFood(addFood([], food(1, 100), 150), food(2, 200), 50);
    expect(estimateKcal(items)).toBe(250);
    expect(estimateKcal([...items, ...itemsOfMeal(meal(3, 2, 2))])).toBeNull();
  });
});

describe('suggestions (M-16)', () => {
  const food: Suggestion = {
    kind: 'food',
    food_item_id: 9,
    meal_id: null,
    name: 'Greek yogurt',
    grams: 200,
    nutrition: { kcal: 194, protein: 20, fat: 10, carbs: 7.2 },
  };
  const planned: Suggestion = { ...food, kind: 'planned_meal', food_item_id: null, meal_id: 3, name: 'Lunch' };

  it('logs a food at its grams as the meal of this time of day', () => {
    expect(logOfSuggestion(food, null, new Date(2026, 10, 18, 16, 0))).toEqual({
      meal_type: 'snack',
      planned_meal_id: null,
      items: [{ food_item_id: 9, grams: 200 }],
    });
  });

  it('logs a planned meal as it is in the plan, or nothing when it is gone', () => {
    expect(logOfSuggestion(planned, plan('2026-11-16'))).toEqual(logOfPlannedMeal(meal(3, 2, 2)));
    expect(logOfSuggestion({ ...planned, meal_id: 99 }, plan('2026-11-16'))).toBeNull();
    expect(logOfSuggestion(planned, null)).toBeNull();
  });

  it('keys a suggestion by what it adds', () => {
    expect(suggestionKey(food)).toBe('food-9-200');
    expect(suggestionKey(planned)).toBe('meal-3');
  });
});
