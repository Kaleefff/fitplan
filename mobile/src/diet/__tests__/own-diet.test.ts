import { ApiError } from '@/api/errors';
import type { DietPlan, FoodItem } from '@/diet/diet-api';
import {
  addFood,
  checkDayMeals,
  checkTargets,
  dayHasErrors,
  dietSaveMessage,
  macroKcal,
  macroTolerance,
  mealsOfDay,
  newMeal,
  newTargetsForm,
  nextMealType,
  recommendedMinimum,
  targetsFormOf,
  toCreateRequest,
  toDayInput,
  toPatch,
  type MealForm,
  type TargetsForm,
} from '@/diet/own-diet';

const form = (changes: Partial<TargetsForm> = {}): TargetsForm => ({
  ...newTargetsForm(2500),
  ...changes,
});

const plan: DietPlan = {
  id: 9,
  name: 'Custom diet, 2500 kcal',
  source: 'custom',
  warnings: [],
  goal: 'muscle_gain',
  diet_type: 'omnivore',
  meals_per_day: 3,
  generated_at: '2026-12-01T10:00:00Z',
  start_date: null,
  end_date: null,
  daily_cal_goal: 2500,
  protein_goal: 144,
  fat_goal: 69.4,
  carbs_goal: 324.8,
  status: 'draft',
  dietary_restrictions: null,
  meals: [
    {
      id: 32,
      day_index: 2,
      meal_type: 'dinner',
      meal_order: 2,
      planned_time: '19:30:00',
      planned_cals: 500,
      planned_protein: 40,
      planned_fat: 10,
      planned_carbs: 60,
      items: [{ food_item_id: 7, name: 'Rice', grams: 150, allergy_warning: false }],
    },
    {
      id: 31,
      day_index: 2,
      meal_type: 'breakfast',
      meal_order: 1,
      planned_time: '08:00:00',
      planned_cals: 400,
      planned_protein: 20,
      planned_fat: 10,
      planned_carbs: 50,
      items: [
        { food_item_id: 1, name: 'Oats', grams: 80, allergy_warning: false },
        { food_item_id: 2, name: 'Milk', grams: 200, allergy_warning: true },
      ],
    },
    {
      id: 11,
      day_index: 1,
      meal_type: 'lunch',
      meal_order: 1,
      planned_time: '13:00:00',
      planned_cals: 600,
      planned_protein: 30,
      planned_fat: 20,
      planned_carbs: 70,
      items: [{ food_item_id: 3, name: 'Chicken', grams: 150, allergy_warning: false }],
    },
  ],
};

describe('own targets (algorithms.md 0 "Own targets", 13.2)', () => {
  it('uses the section 2 step 1 floor of the sex', () => {
    expect(recommendedMinimum('male')).toBe(1500);
    expect(recommendedMinimum('female')).toBe(1200);
    expect(recommendedMinimum('other')).toBe(1200);
    expect(recommendedMinimum(null)).toBe(1200);
  });

  it('checks the calories: whole kcal from 1000 to 6000', () => {
    expect(checkTargets(form())).toEqual({});
    expect(checkTargets(form({ kcal: '1000' }))).toEqual({});
    expect(checkTargets(form({ kcal: '6000' }))).toEqual({});
    expect(checkTargets(form({ kcal: '999' })).kcal).toBe('Enter 1000 to 6000 kcal.');
    expect(checkTargets(form({ kcal: '6001' })).kcal).toBe('Enter 1000 to 6000 kcal.');
    expect(checkTargets(form({ kcal: '2000.5' })).kcal).toBe('Enter whole kcal.');
    expect(checkTargets(form({ kcal: '' })).kcal).toBe('Enter whole kcal.');
  });

  it('needs a name only when asked, at most 45 characters', () => {
    expect(checkTargets(form({ name: '' }), true).name).toBe('Enter a name.');
    expect(checkTargets(form({ name: 'x'.repeat(46) })).name).toBe('At most 45 characters.');
  });

  it('accepts own macros within max(10 %, 50 kcal) of the calories', () => {
    // 13.2 vector: male, 80 kg, muscle_gain, 2500 → P 144.0, F 69.4, C 324.8
    expect(macroKcal(144, 69.4, 324.8)).toBeCloseTo(2499.8);
    expect(checkTargets(form({ macros: 'own', protein: '144', fat: '69.4', carbs: '324.8' }))).toEqual({});
    expect(macroTolerance(2500)).toBe(250);
    expect(macroTolerance(400)).toBe(50);
    // 4 × 100 + 4 × 100 + 9 × 50 = 1250 kcal, 1250 from 2500
    expect(checkTargets(form({ macros: 'own', protein: '100', fat: '50', carbs: '100' })).macros).toBe(
      'These macros give 1250 kcal (4 per g of protein and carbs, 9 per g of fat). Bring them within 250 kcal of 2500 kcal, or let the app split them.',
    );
    // Exactly on the edge: 2250 kcal is 250 from 2500
    expect(checkTargets(form({ macros: 'own', protein: '150', fat: '50', carbs: '300' })).macros).toBeUndefined();
  });

  it('checks each macro: 0 to 600 g, at most 2 decimals', () => {
    const errors = checkTargets(form({ macros: 'own', protein: '601', fat: '', carbs: '1.234' }));
    expect(errors.protein).toBe('Enter 0 to 600 g.');
    expect(errors.fat).toBe('Enter grams, at most 2 decimals.');
    expect(errors.carbs).toBe('Enter grams, at most 2 decimals.');
    expect(errors.macros).toBeUndefined();
  });

  it('leaves the macros out when the app splits them', () => {
    // The goal is the profile's (the server's default for a missing goal)
    expect(toCreateRequest(form({ protein: '1', fat: '1', carbs: '1' }))).toEqual({
      daily_cal_goal: 2500,
      meals_per_day: 3,
      diet_type: 'omnivore',
      meals: [],
    });
    expect(
      toCreateRequest(
        form({ name: ' Cut ', macros: 'own', protein: '144', fat: '69,4', carbs: '324.8', meals_per_day: 5 }),
      ),
    ).toEqual({
      name: 'Cut',
      daily_cal_goal: 2500,
      protein_goal: 144,
      fat_goal: 69.4,
      carbs_goal: 324.8,
      meals_per_day: 5,
      diet_type: 'omnivore',
      meals: [],
    });
  });

  it('patches only what changed; macros go all three, calories alone make the server split again', () => {
    const start = targetsFormOf(plan);
    expect(start).toMatchObject({ name: plan.name, kcal: '2500', macros: 'own', protein: '144', fat: '69.4' });
    expect(toPatch(plan, start, 'muscle_gain')).toEqual({});
    expect(toPatch(plan, { ...start, name: 'Cut' }, 'weight_loss')).toEqual({ name: 'Cut' });
    expect(toPatch(plan, { ...start, protein: '150' }, 'muscle_gain')).toEqual({
      protein_goal: 150,
      fat_goal: 69.4,
      carbs_goal: 324.8,
    });
    expect(toPatch(plan, { ...start, kcal: '2400', protein: '144' }, 'muscle_gain')).toEqual({
      daily_cal_goal: 2400,
      protein_goal: 144,
      fat_goal: 69.4,
      carbs_goal: 324.8,
    });
    expect(toPatch(plan, { ...start, macros: 'auto' }, 'muscle_gain')).toEqual({ daily_cal_goal: 2500 });
    // The app splits them for the goal of the profile, when it differs from the plan's
    expect(toPatch(plan, { ...start, macros: 'auto' }, 'weight_loss')).toEqual({
      goal: 'weight_loss',
      daily_cal_goal: 2500,
    });
    expect(toPatch(plan, { ...start, macros: 'auto' }, null)).toEqual({ daily_cal_goal: 2500 });
  });
});

describe('meals of a day (algorithms.md 13.2, 13.3)', () => {
  const food = (id: number, allergen_ids: number[] = []) => ({ id, name: `Food ${id}`, allergen_ids }) as FoodItem;

  it('reads the day in meal order with the stored times', () => {
    const meals = mealsOfDay(plan, 2);
    expect(meals.map((meal) => [meal.id, meal.meal_type, meal.time])).toEqual([
      [31, 'breakfast', '08:00'],
      [32, 'dinner', '19:30'],
    ]);
    expect(meals[0].items[1]).toEqual({ food_item_id: 2, name: 'Milk', grams: '200', allergy: true });
    expect(mealsOfDay(plan, 3)).toEqual([]);
  });

  it('adds a food once per meal, adding the grams of a second pick', () => {
    let meal = addFood(newMeal('lunch'), food(5, [2]), 100, [2]);
    expect(meal.items).toEqual([{ food_item_id: 5, name: 'Food 5', grams: '100', allergy: true }]);
    meal = addFood(meal, food(5, [2]), 50.5, [2]);
    expect(meal.items).toEqual([{ food_item_id: 5, name: 'Food 5', grams: '150.5', allergy: true }]);
    meal = addFood(meal, food(6), 2000, [2]);
    expect(meal.items[1].allergy).toBe(false);
    expect(addFood(meal, food(6), 500, []).items[1].grams).toBe('2000');
  });

  it('starts a new meal with the next free 5.1 slot type', () => {
    const m = (meal_type: MealForm['meal_type']) => newMeal(meal_type);
    expect(nextMealType([], 3)).toBe('breakfast');
    expect(nextMealType([m('breakfast')], 3)).toBe('lunch');
    expect(nextMealType([m('breakfast'), m('lunch')], 4)).toBe('snack');
    expect(nextMealType([m('breakfast'), m('snack'), m('lunch')], 5)).toBe('snack');
    expect(nextMealType([m('dinner')], 3)).toBe('breakfast');
  });

  it('checks the meals: at most meals_per_day, 1–10 foods, 1–2000 g, HH:MM', () => {
    const ok = { ...newMeal('lunch'), items: [{ food_item_id: 1, name: 'Oats', grams: '80', allergy: false }] };
    expect(dayHasErrors(checkDayMeals([ok], 3))).toBe(false);
    expect(checkDayMeals([ok, ok, ok, ok], 3).meals).toBe('This plan has at most 3 meals a day.');

    const empty = newMeal('dinner');
    expect(checkDayMeals([empty], 3).byMeal[empty.key].items).toBe('Add at least one food, or remove the meal.');

    const many = { ...ok, items: Array.from({ length: 11 }, (_, i) => ({ ...ok.items[0], food_item_id: i + 1 })) };
    expect(checkDayMeals([many], 3).byMeal[many.key].items).toBe('At most 10 foods a meal.');

    const bad = {
      ...ok,
      time: '25:00',
      items: [
        { ...ok.items[0], food_item_id: 1, grams: '0.5' },
        { ...ok.items[0], food_item_id: 2, grams: '2000.1' },
        { ...ok.items[0], food_item_id: 3, grams: '12.25' },
        { ...ok.items[0], food_item_id: 4, grams: '2000' },
      ],
    };
    const errors = checkDayMeals([bad], 3).byMeal[bad.key];
    expect(errors.time).toBe('Enter the time as HH:MM, for example 08:00.');
    expect(errors.byFood).toEqual({
      1: 'Enter 1 to 2000 g.',
      2: 'Enter 1 to 2000 g.',
      3: 'Enter grams, at most 1 decimal.',
    });
  });

  it('sends the day merged by id; an empty time takes the 5.1 slot', () => {
    const meals = mealsOfDay(plan, 2);
    const added = { ...newMeal('snack'), items: [{ food_item_id: 4, name: 'Apple', grams: '120,5', allergy: false }] };
    expect(toDayInput([meals[1], added])).toEqual([
      { id: 32, meal_type: 'dinner', planned_time: '19:30', items: [{ food_item_id: 7, grams: 150 }] },
      { meal_type: 'snack', items: [{ food_item_id: 4, grams: 120.5 }] },
    ]);
  });

  it('explains the 422 codes of own plans', () => {
    const meals = mealsOfDay(plan, 2);
    const error = (code: string, field: string) =>
      new ApiError(422, 'validation_error', 'Invalid', [{ field, code, message: 'x' }]);
    expect(dietSaveMessage(error('unknown_food', 'body.meals.0.items.1.food_item_id'), meals)).toBe(
      'Breakfast: Milk is no longer available. Remove it and pick another food.',
    );
    expect(dietSaveMessage(error('duplicate', 'body.meals.1.items.0.food_item_id'), meals)).toBe(
      'Dinner: Rice is in the meal twice. Keep it once with the total grams.',
    );
    expect(dietSaveMessage(error('too_large', 'body.meals.1.items'), meals)).toBe(
      'Dinner: this meal is too large. Lower the grams.',
    );
    expect(dietSaveMessage(error('too_long', 'body.meals.3'), meals)).toBe(
      'There are more meals than this plan has a day. Remove one.',
    );
    expect(dietSaveMessage(error('unknown_id', 'body.meals.0.id'), meals)).toBe(
      'This day was changed meanwhile. Open it again and repeat your change.',
    );
    expect(dietSaveMessage(error('macros_mismatch', 'body'))).toBe(
      'Protein, fat and carbs do not match the calories. Change them, or let the app split them.',
    );
    expect(dietSaveMessage(error('missing', 'body.fat_goal'))).toBeNull();
    expect(dietSaveMessage(new ApiError(409, 'conflict', 'Archived', []))).toBeNull();
  });
});
