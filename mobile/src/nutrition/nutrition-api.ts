import { api, unwrap } from '@/api/client';
import { ApiError, userMessage } from '@/api/errors';
import type { components } from '@/api/schema';
import { dayIndexOn, type DietPlan, type Meal } from '@/diet/diet-api';
import {
  cachedFood,
  deleteLog,
  liveRows,
  localId,
  saveLog,
  unlessUnreachable,
  withPending,
} from '@/offline/local-logs';
import { isOnline } from '@/offline/network';
import { cachedRead } from '@/offline/read-cache';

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

const ZERO: Macros = { kcal: 0, protein: 0, fat: 0, carbs: 0 };
const round1 = (value: number) => Math.round(value * 10) / 10;

function average(values: (number | null | undefined)[]): number | null {
  const known = values.filter((value): value is number => value !== null && value !== undefined);
  return known.length === 0 ? null : round1(known.reduce((sum, value) => sum + value, 0) / known.length);
}

/** A day's summary from its logs, as the server builds it: totals, and remaining = targets - totals */
export function summaryOf(date: string, targets: Macros | null, logs: NutritionLog[]): DailySummary {
  const totals = logs.reduce(
    (sum, log) => ({
      kcal: round1(sum.kcal + log.actual_cals),
      protein: round1(sum.protein + log.actual_protein),
      fat: round1(sum.fat + log.actual_fat),
      carbs: round1(sum.carbs + log.actual_carbs),
    }),
    ZERO,
  );
  return {
    date,
    targets,
    totals,
    remaining: targets
      ? {
          kcal: round1(targets.kcal - totals.kcal),
          protein: round1(targets.protein - totals.protein),
          fat: round1(targets.fat - totals.fat),
          carbs: round1(targets.carbs - totals.carbs),
        }
      : null,
    avg_hunger_before: average(logs.map((log) => log.hunger_level_before)),
    avg_hunger_after: average(logs.map((log) => log.hunger_level_after)),
    logs,
  };
}

/** The targets of the active diet plan as last loaded, for the offline summary */
async function offlineTargets(): Promise<Macros | null> {
  const copy = await cachedRead('/diet-plans/active').catch(() => null);
  if (!copy || copy.status !== 200) return null;
  const plan = JSON.parse(copy.body) as DietPlan;
  return { kcal: plan.daily_cal_goal, protein: plan.protein_goal, fat: plan.fat_goal, carbs: plan.carbs_goal };
}

const byTime = (a: NutritionLog, b: NutritionLog) => a.logged_at.localeCompare(b.logged_at);

/**
 * Totals of a day against the active diet plan (FR-A3), with the meals logged offline and not
 * sent yet. Without a connection the day is built from the logs on the phone (M-20).
 */
export async function getDailySummary(date: string): Promise<DailySummary> {
  if (isOnline()) {
    try {
      const summary = await unwrap(api.GET('/nutrition/daily-summary', { params: { query: { date } } }));
      const logs = await withPending('nutrition_log', summary.logs, (log) => log.log_date === date);
      return logs === summary.logs ? summary : summaryOf(date, summary.targets ?? null, logs);
    } catch (error) {
      unlessUnreachable(error);
    }
  }
  const logs = (await liveRows('nutrition_log'))
    .filter((row) => row.day === date)
    .map((row) => row.data as NutritionLog)
    .sort(byTime);
  return summaryOf(date, await offlineTargets(), logs);
}

/** The log as the food log shows it, before the server has it: values from the foods kept on the phone */
async function offlineLog(
  input: NutritionLogInput,
  clientUuid: string,
  names: Record<number, string>,
): Promise<NutritionLog> {
  const items = input.items ?? [];
  const custom = input.custom_items ?? [];
  const totals = { ...ZERO };
  const shown: NutritionLog['items'] = [];
  for (const item of items) {
    const food = await cachedFood(item.food_item_id).catch(() => null);
    const part = item.grams / 100;
    totals.kcal += (food?.cals_per_100g ?? 0) * part;
    totals.protein += (food?.protein_per_100g ?? 0) * part;
    totals.fat += (food?.fat_per_100g ?? 0) * part;
    totals.carbs += (food?.carbs_per_100g ?? 0) * part;
    shown.push({
      food_item_id: item.food_item_id,
      name: food?.name ?? names[item.food_item_id] ?? 'Food',
      grams: item.grams,
    });
  }
  for (const item of custom) {
    totals.kcal += item.kcal;
    totals.protein += item.protein;
    totals.fat += item.fat;
    totals.carbs += item.carbs;
  }
  return {
    id: localId(),
    client_uuid: clientUuid,
    log_date: input.log_date,
    meal_type: input.meal_type,
    planned_meal_id: input.planned_meal_id ?? null,
    meal_photo_url: null,
    ai_confidence: null,
    ai_was_edited: null,
    actual_cals: round1(totals.kcal),
    actual_protein: round1(totals.protein),
    actual_fat: round1(totals.fat),
    actual_carbs: round1(totals.carbs),
    hunger_level_before: input.hunger_level_before ?? null,
    hunger_level_after: input.hunger_level_after ?? null,
    logged_at: new Date().toISOString(),
    items: shown,
    custom_items: custom.map((item) => ({ ...item, id: localId(), grams: item.grams ?? null })),
  };
}

/**
 * Logs a meal (FR-A3). The same `client_uuid` sent again returns the first log, so a retry
 * after a lost answer never logs the meal twice (api-rules.md Logs). Without a connection the
 * meal is saved on the phone and sent by the sync (M-20); `names` names its foods meanwhile.
 */
export function createNutritionLog(
  input: NutritionLogInput,
  names: Record<number, string> = {},
): Promise<NutritionLog> {
  return saveLog<NutritionLog>({
    entity: 'nutrition_log',
    clientUuid: input.client_uuid!,
    input,
    online: () => unwrap(api.POST('/nutrition-logs', { body: input })),
    offline: (clientUuid) => offlineLog(input, clientUuid, names),
  });
}

/**
 * Soft delete; the day's totals no longer count it. Without a connection, or for a meal
 * logged offline, the delete waits in the sync queue (M-20).
 */
export async function deleteNutritionLog(log: Pick<NutritionLog, 'id' | 'client_uuid'>): Promise<void> {
  await deleteLog('nutrition_log', log.client_uuid, log.id, async (id) => {
    await unwrap(api.DELETE('/nutrition-logs/{nutrition_log_id}', { params: { path: { nutrition_log_id: id } } }));
  });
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
