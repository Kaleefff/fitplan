import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';
import type { Exercise } from '@/exercises/exercise-api';
import type { Page } from '@/library/use-paged-list';

type Schemas = components['schemas'];
export type FoodItem = Schemas['FoodItem'];
export type MuscleGroup = Schemas['MuscleGroup'];
export type FoodCategory = Schemas['FoodCategory'];
export type DifficultyLevel = Schemas['DifficultyLevel'];

/** Rows per request; a phone screen shows about 8, so one page fills it twice */
export const LIBRARY_PAGE_SIZE = 20;

export type ExerciseFilters = {
  q: string;
  muscleGroupId: number | null;
  difficulty: DifficultyLevel | null;
  customOnly: boolean;
};

/** A page of the exercise library and the user's own exercises, by name (FR-P8, FR-P10) */
export function listExercises(filters: ExerciseFilters, offset: number): Promise<Page<Exercise>> {
  const q = filters.q.trim();
  return unwrap(
    api.GET('/exercises', {
      params: {
        query: {
          ...(q ? { q } : {}),
          ...(filters.muscleGroupId ? { muscle_group_id: filters.muscleGroupId } : {}),
          ...(filters.difficulty ? { difficulty_level: filters.difficulty } : {}),
          ...(filters.customOnly ? { custom_only: true } : {}),
          limit: LIBRARY_PAGE_SIZE,
          offset,
        },
      },
    }),
  );
}

export type FoodFilters = { q: string; categoryId: number | null; customOnly: boolean };

/** A page of the food database and the user's own foods, with nutrition per 100 g (FR-P8, FR-P13) */
export function listFoods(filters: FoodFilters, offset: number): Promise<Page<FoodItem>> {
  const q = filters.q.trim();
  return unwrap(
    api.GET('/foods', {
      params: {
        query: {
          ...(q ? { q } : {}),
          ...(filters.categoryId ? { category_id: filters.categoryId } : {}),
          ...(filters.customOnly ? { custom_only: true } : {}),
          limit: LIBRARY_PAGE_SIZE,
          offset,
        },
      },
    }),
  );
}

export function getMuscleGroups(): Promise<MuscleGroup[]> {
  return unwrap(api.GET('/muscle-groups'));
}

export function getFoodCategories(): Promise<FoodCategory[]> {
  return unwrap(api.GET('/food-categories'));
}

/** The query of a list as one key: a new key loads the first page again; extra fields are ignored by the request */
export const queryKey = (filters: object) => JSON.stringify(filters);

/** "1 exercise" / "120 exercises" */
export const countText = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;
