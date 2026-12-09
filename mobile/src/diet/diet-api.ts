import { api, unwrap } from '@/api/client';
import { ApiError } from '@/api/errors';
import type { components } from '@/api/schema';
import { rememberFoods, searchCachedFoods, unlessUnreachable } from '@/offline/local-logs';
import { isOnline } from '@/offline/network';
import { createDraftStore } from '@/plans/draft-store';
import { daysBetween } from '@/utils/dates';

type Schemas = components['schemas'];
export type DietPlan = Schemas['DietPlan'];
export type Meal = Schemas['Meal'];
export type GenerateDietPlanRequest = Schemas['GenerateDietPlanRequest'];
export type DietType = NonNullable<GenerateDietPlanRequest['diet_type']>;
export type FoodItem = Schemas['FoodItem'];
export type CreateDietPlanRequest = Schemas['CreateDietPlanRequest'];
export type DietPlanPatch = Schemas['DietPlanPatch'];
export type DayMealInput = Schemas['DayMealInput'];

export const dietDraft = createDraftStore('fitplan.dietDraftId');

/** A diet plan of the user (draft, active or archived), or null on 404 */
export async function getDietPlan(planId: number): Promise<DietPlan | null> {
  try {
    return await unwrap(api.GET('/diet-plans/{plan_id}', { params: { path: { plan_id: planId } } }));
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      return null;
    }
    throw error;
  }
}

/**
 * Own targets, and optionally own meals, saved as the draft (FR-P12, algorithms.md 13.2); it replaces any
 * draft, as generate does. Without macros the server splits them from the calories and the goal.
 */
export async function createOwnDietPlan(input: CreateDietPlanRequest): Promise<DietPlan> {
  const plan = await unwrap(api.POST('/diet-plans', { body: input }));
  await dietDraft.set(plan.id);
  return plan;
}

/** Name, goal or targets of a draft or active plan (FR-P16); archived is 409. Meals stay as they are */
export function updateDietPlan(planId: number, changes: DietPlanPatch): Promise<DietPlan> {
  return unwrap(api.PATCH('/diet-plans/{plan_id}', { params: { path: { plan_id: planId } }, body: changes }));
}

/**
 * The meals of one day, merged by id (FR-P16, algorithms.md 13.3): a meal with an id keeps that meal, one
 * without creates a meal, a meal left out is deleted; an empty list clears the day. Answers the whole plan.
 */
export function replaceDietDay(planId: number, dayIndex: number, meals: DayMealInput[]): Promise<DietPlan> {
  return unwrap(
    api.PUT('/diet-plans/{plan_id}/days/{day_index}', {
      params: { path: { plan_id: planId, day_index: dayIndex } },
      body: { meals },
    }),
  );
}

export async function getActiveDietPlan(): Promise<DietPlan | null> {
  try {
    return await unwrap(api.GET('/diet-plans/active'));
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      return null;
    }
    throw error;
  }
}

/** The remembered draft, or null when it was accepted, replaced or is not found */
export async function getDraftDietPlan(): Promise<DietPlan | null> {
  const id = await dietDraft.get();
  if (id === null) {
    return null;
  }
  let plan: DietPlan | null = null;
  try {
    plan = await unwrap(api.GET('/diet-plans/{plan_id}', { params: { path: { plan_id: id } } }));
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 404)) {
      // Offline the draft is not shown (plan changes are online-only); it stays remembered
      unlessUnreachable(error);
      return null;
    }
  }
  if (plan?.status !== 'draft') {
    await dietDraft.clear();
    return null;
  }
  return plan;
}

/** Throws ApiError 422 `insufficient_foods` when the targets cannot be met (algorithms.md 5.5) */
export async function generateDietPlan(input: GenerateDietPlanRequest): Promise<DietPlan> {
  const plan = await unwrap(api.POST('/diet-plans/generate', { body: input }));
  await dietDraft.set(plan.id);
  return plan;
}

/** Starts today; the previous active plan is archived (FR-P7) */
export async function acceptDietPlan(planId: number): Promise<DietPlan> {
  const plan = await unwrap(api.POST('/diet-plans/{plan_id}/accept', { params: { path: { plan_id: planId } } }));
  await dietDraft.clear();
  return plan;
}

/** Day of the 7-day plan that falls on `today`: ((date − start_date) mod 7) + 1, algorithms.md 5.1 */
export function dayIndexOn(startDate: string, today: string): number {
  return (((daysBetween(startDate, today) % 7) + 7) % 7) + 1;
}

/** The settings of a plan, to generate it again with the same choices (FR-P7) */
export function dietSettingsOf(plan: DietPlan): GenerateDietPlanRequest {
  return {
    meals_per_day: plan.meals_per_day,
    diet_type: plan.diet_type,
    dietary_restrictions: plan.dietary_restrictions ?? null,
  };
}

/** Foods the user never wants in a diet plan (algorithms.md 5.2) */
export function getExcludedFoods(): Promise<FoodItem[]> {
  return unwrap(api.GET('/users/me/excluded-foods'));
}

/** Replaces the whole list; an unknown or inactive id is 422 and nothing changes (api-rules.md Profile) */
export function saveExcludedFoods(foodIds: number[]): Promise<FoodItem[]> {
  return unwrap(api.PUT('/users/me/excluded-foods', { body: { food_item_ids: foodIds } }));
}

export const FOOD_SEARCH_LIMIT = 20;

/**
 * First page of the food database matching the text (FR-P8). The foods found are kept on the
 * phone; without a connection only those kept foods are searched (M-20).
 */
export async function searchFoods(text: string): Promise<FoodItem[]> {
  if (!isOnline()) return searchCachedFoods(text, FOOD_SEARCH_LIMIT);
  try {
    const page = await unwrap(api.GET('/foods', { params: { query: { q: text, limit: FOOD_SEARCH_LIMIT } } }));
    await rememberFoods(page.items);
    return page.items;
  } catch (error) {
    unlessUnreachable(error);
    return searchCachedFoods(text, FOOD_SEARCH_LIMIT);
  }
}

/** null when the food is unknown or no longer active */
export async function getFood(foodId: number): Promise<FoodItem | null> {
  try {
    const food = await unwrap(api.GET('/foods/{food_id}', { params: { path: { food_id: foodId } } }));
    await rememberFoods([food]);
    return food;
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      return null;
    }
    throw error;
  }
}

/** Names of the plan's foods that are in the excluded list, each once, in plan order */
export function excludedInPlan(plan: DietPlan, excludedIds: number[]): string[] {
  const excluded = new Set(excludedIds);
  const names: string[] = [];
  for (const meal of plan.meals) {
    for (const item of meal.items) {
      if (excluded.has(item.food_item_id) && !names.includes(item.name)) {
        names.push(item.name);
      }
    }
  }
  return names;
}
