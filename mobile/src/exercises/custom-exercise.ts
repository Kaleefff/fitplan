import { api, unwrap } from '@/api/client';
import type { ApiError } from '@/api/errors';
import type { components } from '@/api/schema';
import type { Exercise } from '@/exercises/exercise-api';

type Schemas = components['schemas'];
export type CustomExerciseInput = Schemas['CustomExerciseInput'];

/** Adds an own exercise, visible only to its author (FR-P10) */
export function createCustomExercise(input: CustomExerciseInput): Promise<Exercise> {
  return unwrap(api.POST('/exercises', { body: input }));
}

/** Changes an own exercise; sending the muscle groups replaces them */
export function updateCustomExercise(exerciseId: number, input: CustomExerciseInput): Promise<Exercise> {
  return unwrap(api.PATCH('/exercises/{exercise_id}', { params: { path: { exercise_id: exerciseId } }, body: input }));
}

/** Deletes it for real; 409 `in_use` while a plan, a workout or a record uses it */
export async function deleteCustomExercise(exerciseId: number): Promise<void> {
  await unwrap(api.DELETE('/exercises/{exercise_id}', { params: { path: { exercise_id: exerciseId } } }));
}

// CustomExerciseInput limits
export const NAME_MAX = 100;
export const TEXT_MAX = 2000;
export const SECONDARY_MAX = 9;

export type ExerciseForm = {
  name: string;
  difficulty_level: CustomExerciseInput['difficulty_level'] | null;
  equipment: CustomExerciseInput['equipment'] | null;
  is_compound: boolean;
  is_bodyweight: boolean;
  description: string;
  instruction: string;
  primary_muscle_group_id: number | null;
  secondary_muscle_group_ids: number[];
};

export const EMPTY_EXERCISE_FORM: ExerciseForm = {
  name: '',
  difficulty_level: null,
  equipment: null,
  is_compound: false,
  is_bodyweight: false,
  description: '',
  instruction: '',
  primary_muscle_group_id: null,
  secondary_muscle_group_ids: [],
};

/** A saved own exercise as the form, to edit it */
export function exerciseToForm(exercise: Exercise): ExerciseForm {
  return {
    name: exercise.name,
    difficulty_level: exercise.difficulty_level,
    equipment: exercise.equipment,
    is_compound: exercise.is_compound,
    is_bodyweight: exercise.is_bodyweight,
    description: exercise.description,
    instruction: exercise.instruction,
    primary_muscle_group_id: exercise.muscle_groups.find((g) => g.is_primary)?.muscle_group_id ?? null,
    secondary_muscle_group_ids: exercise.muscle_groups.filter((g) => !g.is_primary).map((g) => g.muscle_group_id),
  };
}

export type ExerciseErrors = Partial<Record<keyof ExerciseForm, string>>;

/** Checks the form as CustomExerciseInput does and builds the request, or returns the errors */
export function checkExerciseForm(form: ExerciseForm): { input: CustomExerciseInput } | { errors: ExerciseErrors } {
  const errors: ExerciseErrors = {};
  const name = form.name.trim();
  if (!name) errors.name = 'Enter a name.';
  else if (name.length > NAME_MAX) errors.name = `At most ${NAME_MAX} characters.`;
  if (!form.primary_muscle_group_id) errors.primary_muscle_group_id = 'Choose the main muscle group.';
  if (!form.difficulty_level) errors.difficulty_level = 'Choose an option.';
  if (!form.equipment) errors.equipment = 'Choose an option.';
  // The main group is never also a secondary one (api-rules.md Custom exercises)
  const secondary = form.secondary_muscle_group_ids.filter((id) => id !== form.primary_muscle_group_id);
  if (secondary.length > SECONDARY_MAX) errors.secondary_muscle_group_ids = `Choose at most ${SECONDARY_MAX}.`;
  if (form.description.length > TEXT_MAX) errors.description = `At most ${TEXT_MAX} characters.`;
  if (form.instruction.length > TEXT_MAX) errors.instruction = `At most ${TEXT_MAX} characters.`;
  if (Object.keys(errors).length > 0) {
    return { errors };
  }
  return {
    input: {
      name,
      difficulty_level: form.difficulty_level!,
      equipment: form.equipment!,
      is_compound: form.is_compound,
      is_bodyweight: form.is_bodyweight,
      description: form.description.trim(),
      instruction: form.instruction.trim(),
      primary_muscle_group_id: form.primary_muscle_group_id!,
      secondary_muscle_group_ids: secondary,
    },
  };
}

const detailCodes = (error: ApiError) => error.details.map((detail) => detail.code);

/** Where a refused save belongs: a field of the form, or a message above it */
export function saveError(error: ApiError): { field?: keyof ExerciseForm; message: string } | null {
  const codes = detailCodes(error);
  if (error.status === 409 && codes.includes('duplicate')) {
    return { field: 'name', message: 'You already have an exercise with this name.' };
  }
  if (error.status === 409 && codes.includes('limit_reached')) {
    return { message: 'You have reached the limit of your own exercises. Delete one to add a new one.' };
  }
  if (error.status === 422 && codes.includes('not_found')) {
    return { message: 'A muscle group is no longer available. Choose the groups again.' };
  }
  return null;
}

/** The message of a refused delete (FR-P10, M-24 Done) */
export function deleteErrorMessage(error: ApiError): string | null {
  if (error.status === 409) {
    return 'This exercise is used in a training plan, a logged workout or a personal record, so it cannot be deleted. You can still change it.';
  }
  if (error.status === 404) {
    return 'This exercise was already deleted.';
  }
  return null;
}
