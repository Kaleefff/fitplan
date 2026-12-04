import { api, unwrap } from '@/api/client';
import { ApiError, userMessage } from '@/api/errors';
import type { components } from '@/api/schema';
import { dayIndexOn, type DietPlan, type Meal } from '@/diet/diet-api';

type Schemas = components['schemas'];
export type DailySummary = Schemas['DailySummary'];
export type NutritionLog = Schemas['NutritionLog'];
export type NutritionLogInput = Schemas['NutritionLogInput'];
export type NutritionLogItemInput = Schemas['NutritionLogItemInput'];
export type Macros = Schemas['Macros'];
export type MealType = Schemas['MealType'];

export const MEAL_TYPE_OPTIONS: { value: MealType; label: string }[] = [
  { value: 'breakfast', label: 'Breakfast' },
  { value: 'lunch', label: 'Lunch' },
  { value: 'dinner', label: 'Dinner' },
  { value: 'snack', label: 'Snack' },
];

/** A first guess from the time of day; the user can change it before saving */
export function defaultMealType(now: Date = new Date()): MealType {
  const minutes = now.getHours() * 60 + now.getMinutes();
  if (minutes < 10 * 60 + 30) return 'breakfast';
  if (minutes < 15 * 60) return 'lunch';
  if (minutes < 17 * 60 + 30) return 'snack';
  return 'dinner';
}

export const mealTypeLabel = (type: MealType) => MEAL_TYPE_OPTIONS.find((o) => o.value === type)?.label ?? type;

/** Totals of a day against the active diet plan (FR-A3); `date` defaults to today on the server */
export function getDailySummary(date: string): Promise<DailySummary> {
  return unwrap(api.GET('/nutrition/daily-summary', { params: { query: { date } } }));
}

/**
 * Logs a meal (FR-A3). The same `client_uuid` sent again returns the first log, so a retry
 * after a lost answer never logs the meal twice (api-rules.md Logs).
 */
export function createNutritionLog(input: NutritionLogInput): Promise<NutritionLog> {
  return unwrap(api.POST('/nutrition-logs', { body: input }));
}

/** Soft delete; the day's totals no longer count it */
export async function deleteNutritionLog(logId: number): Promise<void> {
  await unwrap(api.DELETE('/nutrition-logs/{nutrition_log_id}', { params: { path: { nutrition_log_id: logId } } }));
}

/** Meals of the plan's day that falls on `date`, in their order (algorithms.md 5.1) */
export function plannedMealsOn(plan: DietPlan, date: string): Meal[] {
  if (!plan.start_date) {
    return [];
  }
  const day = dayIndexOn(plan.start_date, date);
  return plan.meals.filter((meal) => meal.day_index === day).sort((a, b) => a.meal_order - b.meal_order);
}

/** The log of a planned meal: its type and foods, linked to it for diet compliance (algorithms.md 7) */
export function logOfPlannedMeal(meal: Meal): Pick<NutritionLogInput, 'meal_type' | 'planned_meal_id' | 'items'> {
  return {
    meal_type: meal.meal_type,
    planned_meal_id: meal.id,
    items: meal.items.map((item) => ({ food_item_id: item.food_item_id, grams: item.grams })),
  };
}

/** Ids of the planned meals already logged that day */
export function loggedMealIds(summary: DailySummary): Set<number> {
  return new Set(summary.logs.map((log) => log.planned_meal_id).filter((id): id is number => id !== null));
}

/** Part of the target eaten, 0–1 for the bar; above 1 the bar is full and the text says how much over */
export const share = (eaten: number, target: number) => (target > 0 ? Math.min(eaten / target, 1) : 0);

/** 1 decimal at most: 12 -> "12", 12.25 -> "12.3" */
export const rounded = (value: number) => String(Math.round(value * 10) / 10);

/** Text for a failed save; the server's field messages say which food or value is wrong */
export function logErrorMessage(error: ApiError): string {
  const codes = error.details.map((detail) => detail.code);
  if (codes.includes('empty_log')) {
    return 'Add at least one food or product.';
  }
  if (codes.includes('duplicate')) {
    return 'The same food is in the meal twice. Keep it once with the total grams.';
  }
  if (codes.includes('too_large')) {
    return 'This meal is too large to log. Check the grams.';
  }
  if (codes.includes('future_date')) {
    return 'A meal can be logged for today or an earlier day.';
  }
  if (error.status === 422 && codes.includes('not_found')) {
    return 'One of the foods is no longer in the database. Remove it and pick another one.';
  }
  return userMessage(error);
}

export type SuggestionList = Schemas['SuggestionList'];
export type Suggestion = Schemas['Suggestion'];

/** Foods and planned meals for the rest of today (FR-N5); null without an active diet plan (404) */
export async function getSuggestions(): Promise<SuggestionList | null> {
  try {
    return await unwrap(api.GET('/nutrition/suggestions'));
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      return null;
    }
    throw error;
  }
}

/** A stable key of a suggestion, to remember its client_uuid between retries */
export const suggestionKey = (suggestion: Suggestion) =>
  suggestion.kind === 'planned_meal'
    ? `meal-${suggestion.meal_id}`
    : `food-${suggestion.food_item_id}-${suggestion.grams}`;

/**
 * The log of a suggestion for today: a food at its suggested grams logged as the meal of
 * this time of day, or the planned meal as it is in the plan (null when it is no longer there).
 */
export function logOfSuggestion(
  suggestion: Suggestion,
  plan: DietPlan | null,
  now: Date = new Date(),
): Pick<NutritionLogInput, 'meal_type' | 'planned_meal_id' | 'items'> | null {
  if (suggestion.kind === 'planned_meal') {
    const meal = plan?.meals.find((m) => m.id === suggestion.meal_id);
    return meal ? logOfPlannedMeal(meal) : null;
  }
  if (suggestion.food_item_id == null) {
    return null;
  }
  return {
    meal_type: defaultMealType(now),
    planned_meal_id: null,
    items: [{ food_item_id: suggestion.food_item_id, grams: suggestion.grams }],
  };
}
