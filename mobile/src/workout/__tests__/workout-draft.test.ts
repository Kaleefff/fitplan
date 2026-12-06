import { localStore } from '@/offline/store';
import type { TrainingSession } from '@/training/training-api';
import { DRAFT_MAX_AGE_MS, restoreDrafts, toDraft, workoutDraft } from '@/workout/workout-draft';
import { initialDrafts } from '@/workout/workout-form';

const exercise = (id: number, sort_order: number) => ({
  id,
  exercise_id: id + 100,
  exercise_name: `Exercise ${id}`,
  sort_order,
  planned_sets: 2,
  planned_reps: 10,
  planned_weight: 40,
  rest_seconds: 90,
});
const session = { id: 11, exercises: [exercise(1, 1), exercise(2, 2)] } as unknown as TrainingSession;
const STARTED = '2026-12-06T10:00:00.000Z';

describe('workout draft', () => {
  beforeEach(async () => {
    await (await localStore()).clear();
  });

  it('puts the saved sets back on the current session', () => {
    const drafts = initialDrafts(session);
    drafts[1].sets[0] = { reps: '8', weight: '42.5', rpe: '9', done: true };
    const draft = toDraft(11, 'uuid-1', STARTED, 8, drafts);

    expect(restoreDrafts(session, draft)?.[1].sets[0]).toEqual({ reps: '8', weight: '42.5', rpe: '9', done: true });
  });

  it('drops a draft when the exercises of the session changed', () => {
    const draft = toDraft(11, 'uuid-1', STARTED, null, initialDrafts(session));
    const changed = { ...session, exercises: [exercise(1, 1), exercise(3, 2)] } as unknown as TrainingSession;

    expect(restoreDrafts(changed, draft)).toBeNull();
  });

  it('keeps a draft for 12 hours, then forgets it', async () => {
    await workoutDraft.set(toDraft(11, 'uuid-1', STARTED, 7, initialDrafts(session)));
    const start = Date.parse(STARTED);

    expect((await workoutDraft.get(11, start + DRAFT_MAX_AGE_MS))?.clientUuid).toBe('uuid-1');
    expect(await workoutDraft.get(11, start + DRAFT_MAX_AGE_MS + 1)).toBeNull();
    expect(await workoutDraft.get(12, start)).toBeNull();

    await workoutDraft.clear(11);
    expect(await workoutDraft.get(11, start)).toBeNull();
  });
});
