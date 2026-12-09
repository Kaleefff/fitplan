import { api, unwrap } from '@/api/client';
import { localId, saveLog } from '@/offline/local-logs';
import type { WorkoutInput, WorkoutResult } from '@/workout/workout-form';

/**
 * Saves the workout; the plan adapts and the changes come back (FR-A2, A4, A5). Without a
 * connection it is saved on the phone and sent by the sync (M-20): a synced workout updates
 * the personal records but never adapts the plan (api-rules.md Sync), so the result is empty.
 */
export function logWorkout(input: WorkoutInput, exerciseNames: Record<number, string> = {}): Promise<WorkoutResult> {
  return saveLog<WorkoutResult>({
    entity: 'workout',
    clientUuid: input.client_uuid!,
    input,
    online: () => unwrap(api.POST('/workouts', { body: input })),
    offline: (_uuid, known) => ({
      workout: {
        id: (known?.data as { id?: number } | null)?.id ?? localId(),
        training_session_id: input.training_session_id ?? null,
        log_date: input.log_date,
        rpe_rating: input.rpe_rating,
        logged_at: new Date().toISOString(),
        exercises: input.exercises.map((exercise) => ({
          ...exercise,
          exercise_name: exerciseNames[exercise.exercise_id] ?? '',
        })),
      },
      adjustments: [],
      new_personal_records: [],
    }),
    shapeOf: (result) => result.workout,
  });
}
