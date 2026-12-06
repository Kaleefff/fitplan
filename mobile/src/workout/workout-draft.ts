import { localStore } from '@/offline/store';
import type { TrainingSession } from '@/training/training-api';
import { initialDrafts, type ExerciseDraft, type SetDraft } from '@/workout/workout-form';

/**
 * A workout in progress, kept on the phone so that leaving the screen, a call or Android closing
 * the app loses no sets. It goes with the other local data on sign-out (FR-U5).
 */
export type WorkoutDraft = {
  sessionId: number;
  /** The same client_uuid after a restart, so a repeated save is stored once (api-rules.md) */
  clientUuid: string;
  /** ISO time of the first change */
  startedAt: string;
  rpe: number | null;
  /** The sets per session exercise id */
  sets: Record<string, SetDraft[]>;
};

/** A workout is done in one go; an older draft is not offered any more */
export const DRAFT_MAX_AGE_MS = 12 * 60 * 60 * 1000;

const keyOf = (sessionId: number) => `workout-draft/${sessionId}`;

export function toDraft(
  sessionId: number,
  clientUuid: string,
  startedAt: string,
  rpe: number | null,
  drafts: ExerciseDraft[],
): WorkoutDraft {
  return {
    sessionId,
    clientUuid,
    startedAt,
    rpe,
    sets: Object.fromEntries(drafts.map((draft) => [String(draft.exercise.id), draft.sets])),
  };
}

/**
 * The saved sets laid over the current session, or null when the plan changed since then
 * (another exercise list) and the draft no longer fits.
 */
export function restoreDrafts(session: TrainingSession, draft: WorkoutDraft): ExerciseDraft[] | null {
  const fresh = initialDrafts(session);
  const ids = Object.keys(draft.sets);
  if (ids.length !== fresh.length || fresh.some((d) => !draft.sets[String(d.exercise.id)]?.length)) {
    return null;
  }
  return fresh.map((d) => ({ ...d, sets: draft.sets[String(d.exercise.id)] }));
}

export const workoutDraft = {
  async get(sessionId: number, now = Date.now()): Promise<WorkoutDraft | null> {
    try {
      const text = await (await localStore()).getValue(keyOf(sessionId));
      if (!text) return null;
      const draft = JSON.parse(text) as WorkoutDraft;
      const age = now - Date.parse(draft.startedAt);
      return draft.sessionId === sessionId && age >= 0 && age <= DRAFT_MAX_AGE_MS ? draft : null;
    } catch {
      return null;
    }
  },
  /** The sessions with a workout in progress, so the plan offers "Continue" instead of "Start" */
  async inProgress(sessionIds: number[], now = Date.now()): Promise<number[]> {
    const drafts = await Promise.all(sessionIds.map((id) => workoutDraft.get(id, now)));
    return sessionIds.filter((_, i) => drafts[i] !== null);
  },
  async set(draft: WorkoutDraft): Promise<void> {
    try {
      await (await localStore()).setValue(keyOf(draft.sessionId), JSON.stringify(draft));
    } catch {
      // The workout still works without the draft; only the restart safety is lost
    }
  },
  async clear(sessionId: number): Promise<void> {
    try {
      await (await localStore()).setValue(keyOf(sessionId), null);
    } catch {
      // Nothing to do: an old draft expires by itself
    }
  },
};
