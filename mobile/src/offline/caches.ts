import { api, unwrap } from '@/api/client';
import { cachedRead } from '@/offline/read-cache';
import { cachedFood, liveRows, rememberFoods } from '@/offline/local-logs';
import type { components } from '@/api/schema';

type Schemas = components['schemas'];

/** Recently logged foods kept for offline logging (api-rules.md Sync) */
export const RECENT_FOODS = 50;
const OWN_FOODS_PAGE = 100;
const PARALLEL = 4;

/** Runs the calls a few at a time; a failed one is skipped */
async function inBatches(ids: number[], call: (id: number) => Promise<unknown>) {
  for (let start = 0; start < ids.length; start += PARALLEL) {
    await Promise.all(ids.slice(start, start + PARALLEL).map((id) => call(id).catch(() => undefined)));
  }
}

const unique = (ids: number[]) => [...new Set(ids)];

/** Food ids of the newest logs on the phone, newest first */
export async function recentFoodIds(limit = RECENT_FOODS): Promise<number[]> {
  const logs = (await liveRows('nutrition_log'))
    .map((row) => row.data as Schemas['NutritionLog'])
    .filter((log) => log && Array.isArray(log.items))
    .sort((a, b) => b.logged_at.localeCompare(a.logged_at));
  return unique(logs.flatMap((log) => log.items.map((item) => item.food_item_id))).slice(0, limit);
}

/**
 * Refreshes the offline copies after a sync run: the active plans, the next workout, the
 * targets and profile, the exercises of the training plan, and the foods of the diet plan,
 * the 50 most recently logged foods and the user's own foods. Never throws.
 */
export async function refreshCaches(): Promise<void> {
  // Each of these reads is stored by the read cache of the transport
  const [training, diet] = await Promise.all([
    unwrap(api.GET('/training-plans/active')).catch(() => null),
    unwrap(api.GET('/diet-plans/active')).catch(() => null),
    unwrap(api.GET('/sessions/next')).catch(() => null),
    unwrap(api.GET('/nutrition/targets')).catch(() => null),
    unwrap(api.GET('/users/me/profile')).catch(() => null),
    unwrap(api.GET('/users/me')).catch(() => null),
  ]);

  const exerciseIds = unique(training?.sessions.flatMap((s) => s.exercises.map((e) => e.exercise_id)) ?? []);
  const missingExercises: number[] = [];
  for (const id of exerciseIds)
    if (!(await cachedRead(`/exercises/${id}`).catch(() => null))) missingExercises.push(id);
  await inBatches(missingExercises, (id) =>
    unwrap(api.GET('/exercises/{exercise_id}', { params: { path: { exercise_id: id } } })),
  );

  try {
    for (let offset = 0; ; offset += OWN_FOODS_PAGE) {
      const page = await unwrap(
        api.GET('/foods', { params: { query: { custom_only: true, limit: OWN_FOODS_PAGE, offset } } }),
      );
      await rememberFoods(page.items);
      if (page.items.length < OWN_FOODS_PAGE) break;
    }
  } catch {
    // Own foods stay as they were kept last time
  }

  const foodIds = unique([
    ...(diet?.meals.flatMap((meal) => meal.items.map((item) => item.food_item_id)) ?? []),
    ...(await recentFoodIds().catch(() => [])),
  ]);
  const missingFoods: number[] = [];
  for (const id of foodIds) if (!(await cachedFood(id).catch(() => null))) missingFoods.push(id);
  await inBatches(missingFoods, async (id) => {
    const food = await unwrap(api.GET('/foods/{food_id}', { params: { path: { food_id: id } } }));
    await rememberFoods([food]);
  });
}
