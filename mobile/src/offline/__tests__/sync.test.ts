import { networkError } from '@/api/errors';
import { deleteBodyMetrics, getBodyMetrics, saveBodyMetrics } from '@/body/body-api';
import { createNutritionLog, deleteNutritionLog, getDailySummary } from '@/nutrition/nutrition-api';
import { rememberFoods, savedOffline } from '@/offline/local-logs';
import { MemoryStore } from '@/offline/local-store';
import { reportServerReached, resetConnection, setDeviceOnline } from '@/offline/network';
import { setLocalStore } from '@/offline/store';
import { syncOnce } from '@/offline/sync';
import { logWorkout } from '@/workout/workout-api';

const mockPost = jest.fn();
const mockGet = jest.fn();
const mockDelete = jest.fn();
jest.mock('@/api/client', () => ({
  api: {
    POST: (...args: unknown[]) => mockPost(...args),
    GET: (...args: unknown[]) => mockGet(...args),
    DELETE: (...args: unknown[]) => mockDelete(...args),
  },
  unwrap: (call: Promise<unknown>) => call,
}));

const W = '00000000-0000-4000-8000-00000000000a';
const N = '00000000-0000-4000-8000-00000000000b';
const B = '00000000-0000-4000-8000-00000000000c';
const W2 = '00000000-0000-4000-8000-00000000000d';
const DAY = '2026-12-03';

const workoutInput = (uuid = W, rpe = 7) => ({
  client_uuid: uuid,
  training_session_id: 5,
  log_date: DAY,
  rpe_rating: rpe,
  exercises: [
    {
      exercise_id: 3,
      session_exercise_id: 8,
      sort_order: 1,
      sets: [{ set_number: 1, reps: 10, weight: 50, completed: true, rpe: null }],
    },
  ],
});
const mealInput = {
  client_uuid: N,
  log_date: DAY,
  meal_type: 'lunch' as const,
  planned_meal_id: null,
  items: [{ food_item_id: 9, grams: 150 }],
  custom_items: [{ name: 'Chocolate bar', grams: null, kcal: 244, protein: 4.3, fat: 12, carbs: 30.5 }],
};
const weighIn = { client_uuid: B, measured_on: DAY, weight: 80.5 };

const banana = {
  id: 9,
  name: 'Banana',
  cals_per_100g: 89,
  protein_per_100g: 1.1,
  fat_per_100g: 0.3,
  carbs_per_100g: 22.8,
} as Parameters<typeof rememberFoods>[0][number];

let store: MemoryStore;
let clock = 0;
const stamp = () => `2026-12-04T10:00:00.${String(++clock).padStart(6, '0')}Z`;

/** A push answer that applies every item */
function applyAll() {
  mockPost.mockImplementation(async (path: string, { body }: { body: { changes: { client_uuid: string }[] } }) => {
    if (path !== '/sync/push') throw new Error(`unexpected POST ${path}`);
    return {
      results: body.changes.map((item) => ({
        client_uuid: item.client_uuid,
        status: 'applied',
        updated_at: stamp(),
        server_copy: null,
        error: null,
      })),
    };
  });
}

const emptyPull = { changes: [], next_cursor: 'c1', has_more: false };
const pushedItems = () =>
  mockPost.mock.calls.filter(([path]) => path === '/sync/push').flatMap(([, { body }]) => body.changes);

beforeEach(() => {
  jest.clearAllMocks();
  store = new MemoryStore();
  setLocalStore(store);
  resetConnection();
  mockGet.mockResolvedValue(emptyPull);
});

describe('offline logging (M-20 Done)', () => {
  it('saves a workout, a meal and a weigh-in in airplane mode and sends each exactly once', async () => {
    setDeviceOnline(false);
    await rememberFoods([banana]);

    const workout = await logWorkout(workoutInput(), { 3: 'Squat' });
    const meal = await createNutritionLog(mealInput, { 9: 'Banana' });
    const body = await saveBodyMetrics(weighIn);
    expect(mockPost).not.toHaveBeenCalled();
    expect([workout, meal, body].every(savedOffline)).toBe(true);
    expect(workout.adjustments).toEqual([]);
    // The meal shows with its values from the foods kept on the phone: 150 g banana + the one-off bar
    expect(meal.actual_cals).toBeCloseTo(377.5, 1);
    expect(meal.actual_protein).toBeCloseTo(6, 0);
    expect(meal.actual_carbs).toBeCloseTo(64.7, 1);
    expect(meal.id).toBeLessThan(0);
    expect(meal.items).toEqual([{ food_item_id: 9, name: 'Banana', grams: 150 }]);

    // The app is killed and opened online: the store is all that is left
    resetConnection();
    applyAll();
    expect(await syncOnce(store)).toEqual({ status: 'done', notices: [] });
    expect(pushedItems()).toEqual([
      { entity: 'workout', client_uuid: W, deleted: false, base_updated_at: null, data: workoutInput() },
      { entity: 'nutrition_log', client_uuid: N, deleted: false, base_updated_at: null, data: mealInput },
      { entity: 'body_metrics', client_uuid: B, deleted: false, base_updated_at: null, data: weighIn },
    ]);
    expect(await store.queue()).toEqual([]);

    await syncOnce(store);
    expect(pushedItems()).toHaveLength(3);
  });

  it('keeps a save whose answer was lost for the sync, under the same client UUID', async () => {
    mockPost.mockRejectedValueOnce(networkError(new TypeError('Network request failed')));
    const result = await saveBodyMetrics(weighIn);
    expect(savedOffline(result)).toBe(true);
    expect((await store.queue()).map((c) => c.client_uuid)).toEqual([B]);
  });

  it('leaves exactly one workout after a workout created and edited offline', async () => {
    setDeviceOnline(false);
    await logWorkout(workoutInput(W, 7));
    // Workouts are append-only in sync: an edit is a delete and a create (api-rules.md Sync)
    await store.addToQueue({ entity: 'workout', client_uuid: W, deleted: true, data: null });
    await logWorkout(workoutInput(W2, 9));

    resetConnection();
    applyAll();
    await syncOnce(store);
    expect(pushedItems()).toEqual([
      expect.objectContaining({ entity: 'workout', client_uuid: W2, base_updated_at: null }),
    ]);
  });

  it('sends nothing for a weigh-in created and deleted offline', async () => {
    setDeviceOnline(false);
    const entry = await saveBodyMetrics(weighIn);
    await deleteBodyMetrics(entry);
    expect(await getBodyMetrics()).toEqual([]);

    resetConnection();
    applyAll();
    await syncOnce(store);
    expect(pushedItems()).toEqual([]);
    expect(await store.queue()).toEqual([]);
  });

  it('deletes a pushed log with the updated_at of its push result', async () => {
    setDeviceOnline(false);
    const meal = await createNutritionLog(mealInput);
    resetConnection();
    applyAll();
    await syncOnce(store);
    const pushedAt = (await store.row('nutrition_log', N))!.updated_at;

    reportServerReached(false);
    await deleteNutritionLog(meal);
    expect(mockDelete).not.toHaveBeenCalled();
    reportServerReached(true);
    await syncOnce(store);
    expect(pushedItems()[1]).toEqual({
      entity: 'nutrition_log',
      client_uuid: N,
      deleted: true,
      base_updated_at: pushedAt,
      data: null,
    });
  });

  it('changes the live weigh-in of a day offline instead of adding a second one', async () => {
    setDeviceOnline(false);
    await saveBodyMetrics(weighIn);
    await saveBodyMetrics({ ...weighIn, client_uuid: W2, weight: 79 });
    expect(await getBodyMetrics()).toEqual([expect.objectContaining({ client_uuid: B, weight: 79 })]);
    expect((await store.queue()).map((c) => c.client_uuid)).toEqual([B, B]);
  });
});

describe('push results', () => {
  it('keeps the server copy of a conflict and tells the user', async () => {
    setDeviceOnline(false);
    await saveBodyMetrics(weighIn);
    resetConnection();
    const serverRow = { id: 4, client_uuid: W2, measured_on: DAY, weight: 82, recorded_at: '2026-12-03T07:00:00Z' };
    mockPost.mockResolvedValue({
      results: [{ client_uuid: B, status: 'conflict', updated_at: null, server_copy: serverRow, error: null }],
    });

    const outcome = await syncOnce(store);
    expect(outcome.notices).toEqual([
      { client_uuid: B, text: expect.stringContaining("The server's version is kept") },
    ]);
    setDeviceOnline(false);
    expect(await getBodyMetrics()).toEqual([serverRow]);
  });

  it('drops a rejected create from the phone and says why', async () => {
    setDeviceOnline(false);
    await createNutritionLog(mealInput);
    resetConnection();
    mockPost.mockResolvedValue({
      results: [
        {
          client_uuid: N,
          status: 'rejected',
          updated_at: null,
          server_copy: null,
          error: {
            code: 'validation_error',
            message: 'A meal can be logged for today or an earlier day.',
            details: [],
          },
        },
      ],
    });
    const outcome = await syncOnce(store);
    expect(outcome.notices[0].text).toContain('could not be saved on the server. A meal can be logged');
    expect((await store.row('nutrition_log', N))?.deleted).toBe(true);
    expect(await store.queue()).toEqual([]);
  });

  it('keeps the queue when the server cannot be reached', async () => {
    setDeviceOnline(false);
    await saveBodyMetrics(weighIn);
    resetConnection();
    mockPost.mockRejectedValue(networkError(new TypeError('Network request failed')));
    expect(await syncOnce(store)).toEqual({ status: 'unreachable', notices: [] });
    expect(await store.queue()).toHaveLength(1);
  });
});

describe('pull', () => {
  const live = (uuid: string, updatedAt: string, data: object) => ({
    entity: 'body_metrics',
    client_uuid: uuid,
    updated_at: updatedAt,
    deleted_at: null,
    data: { client_uuid: uuid, id: 1, measured_on: DAY, recorded_at: updatedAt, ...data },
  });

  it('pulls every page, stores the cursor as given and applies the newer updated_at', async () => {
    mockGet
      .mockResolvedValueOnce({
        changes: [live(B, '2026-12-04T10:00:00.000002Z', { weight: 81 })],
        next_cursor: 'p1',
        has_more: true,
      })
      .mockResolvedValueOnce({
        // The 60 s overlap sends an older copy again: it changes nothing
        changes: [live(B, '2026-12-04T10:00:00.000001Z', { weight: 70 })],
        next_cursor: 'p0',
        has_more: false,
      });
    await syncOnce(store);
    expect(mockGet).toHaveBeenNthCalledWith(1, '/sync/pull', { params: { query: { limit: 100 } } });
    expect(mockGet).toHaveBeenNthCalledWith(2, '/sync/pull', { params: { query: { limit: 100, cursor: 'p1' } } });
    expect(await store.getValue('sync.cursor')).toBe('p0');
    expect((await store.row('body_metrics', B))?.data).toEqual(expect.objectContaining({ weight: 81 }));

    mockGet.mockResolvedValueOnce({
      changes: [
        {
          entity: 'body_metrics',
          client_uuid: B,
          updated_at: '2026-12-04T11:00:00Z',
          deleted_at: '2026-12-04T11:00:00Z',
          data: null,
        },
      ],
      next_cursor: 'p2',
      has_more: false,
    });
    await syncOnce(store);
    expect(mockGet).toHaveBeenLastCalledWith('/sync/pull', { params: { query: { limit: 100, cursor: 'p0' } } });
    expect((await store.row('body_metrics', B))?.deleted).toBe(true);
  });

  it('lets a pulled weigh-in replace the one of its day on the phone', async () => {
    await store.putRow({
      entity: 'body_metrics',
      client_uuid: W2,
      updated_at: '2026-12-01T00:00:00Z',
      on_server: true,
      deleted: false,
      day: DAY,
      data: { client_uuid: W2, id: 3, measured_on: DAY, weight: 90, recorded_at: '2026-12-01T00:00:00Z' },
    });
    mockGet.mockResolvedValueOnce({
      changes: [live(B, '2026-12-04T10:00:00Z', { weight: 81 })],
      next_cursor: 'p1',
      has_more: false,
    });
    await syncOnce(store);
    setDeviceOnline(false);
    expect(await getBodyMetrics()).toEqual([expect.objectContaining({ client_uuid: B, weight: 81 })]);
  });
});

describe('offline reads', () => {
  it('builds the day of the food log from the logs on the phone and the targets of the kept plan', async () => {
    await store.setValue(
      'get:/diet-plans/active',
      JSON.stringify({
        status: 200,
        body: JSON.stringify({ daily_cal_goal: 2000, protein_goal: 120, fat_goal: 60, carbs_goal: 240 }),
      }),
    );
    setDeviceOnline(false);
    await createNutritionLog({ ...mealInput, hunger_level_before: 6 });
    const summary = await getDailySummary(DAY);
    expect(summary.targets).toEqual({ kcal: 2000, protein: 120, fat: 60, carbs: 240 });
    expect(summary.totals).toEqual({ kcal: 244, protein: 4.3, fat: 12, carbs: 30.5 });
    expect(summary.remaining).toEqual({ kcal: 1756, protein: 115.7, fat: 48, carbs: 209.5 });
    expect(summary.avg_hunger_before).toBe(6);
    expect(summary.logs).toHaveLength(1);
    expect((await getDailySummary('2026-12-02')).logs).toEqual([]);
  });

  it('adds the meals not sent yet to the day from the server', async () => {
    setDeviceOnline(false);
    await createNutritionLog(mealInput);
    resetConnection();
    mockGet.mockResolvedValueOnce({
      date: DAY,
      targets: null,
      totals: { kcal: 100, protein: 1, fat: 1, carbs: 1 },
      remaining: null,
      avg_hunger_before: null,
      avg_hunger_after: null,
      logs: [
        {
          client_uuid: W2,
          actual_cals: 100,
          actual_protein: 1,
          actual_fat: 1,
          actual_carbs: 1,
          logged_at: '2026-12-03T08:00:00Z',
        },
      ],
    });
    const summary = await getDailySummary(DAY);
    expect(summary.logs.map((log) => log.client_uuid)).toEqual([W2, N]);
    expect(summary.totals.kcal).toBe(344);
  });
});
