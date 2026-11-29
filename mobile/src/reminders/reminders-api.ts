import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';
import type { DietPlan } from '@/diet/diet-api';
import { mealTypeLabel } from '@/nutrition/nutrition-api';
import { WEEKDAYS } from '@/utils/dates';

type Schemas = components['schemas'];
export type Reminder = Schemas['Reminder'];
export type ReminderInput = Schemas['ReminderInput'];
export type ReminderType = ReminderInput['message_type'];
type TrainingPlan = Schemas['TrainingPlan'];

/** PUT /reminders replaces the whole list, at most 50 (api-rules.md Reports and notifications) */
export const MAX_REMINDERS = 50;
export const MESSAGE_MAX = 250;
/** When a training day is reminded unless the user picks another time */
export const DEFAULT_TRAINING_TIME = '17:00';

export function getReminders(): Promise<Reminder[]> {
  return unwrap(api.GET('/reminders'));
}

export function saveReminders(reminders: ReminderInput[]): Promise<Reminder[]> {
  return unwrap(api.PUT('/reminders', { body: reminders }));
}

/** "07:30:00" or "07:30" -> "07:30" */
export const hhmm = (time: string) => time.slice(0, 5);

/** Typed "7:30" -> "07:30:00", or null when it is not a time of day */
export function parseTime(text: string): string | null {
  const match = /^(\d{1,2})[:.](\d{2})$/.exec(text.trim());
  if (!match) return null;
  const hour = Number(match[1]);
  const minute = Number(match[2]);
  if (hour > 23 || minute > 59) return null;
  return `${String(hour).padStart(2, '0')}:${match[2]}:00`;
}

/** "Every day" or the weekday (1 = Monday, as day_of_week) */
export const dayText = (day: number | null | undefined) => (day ? WEEKDAYS[day] : 'Every day');

/**
 * Reminders the app proposes from the accepted plans (FR-P9): each training weekday at the given
 * time, and each meal of the diet plan at its planned time, every day. The server creates none.
 */
export function proposeReminders(
  training: TrainingPlan | null,
  diet: DietPlan | null,
  trainingTime: string = `${DEFAULT_TRAINING_TIME}:00`,
): ReminderInput[] {
  const workouts: ReminderInput[] = (training?.sessions ?? [])
    .slice()
    .sort((a, b) => a.day_of_week - b.day_of_week)
    .map((session) => ({
      message_type: 'training_reminder',
      day_of_week: session.day_of_week,
      time_of_day: trainingTime,
      message: `Time for your workout: ${session.session_name}`.slice(0, MESSAGE_MAX),
      is_enabled: true,
    }));
  // The meals of day 1 give the times; the plan keeps the same meals at the same times every day
  const meals: ReminderInput[] = (diet?.meals ?? [])
    .filter((meal) => meal.day_index === 1)
    .sort((a, b) => a.meal_order - b.meal_order)
    .map((meal) => ({
      message_type: 'meal_reminder',
      day_of_week: null,
      time_of_day: meal.planned_time.length === 5 ? `${meal.planned_time}:00` : meal.planned_time,
      message: `Time for ${mealTypeLabel(meal.meal_type).toLowerCase()}`,
      is_enabled: true,
    }));
  return [...workouts, ...meals];
}

/** The saved reminders as the request that keeps them (PUT replaces the whole list) */
export const toInput = (reminder: ReminderInput): ReminderInput => ({
  message_type: reminder.message_type,
  day_of_week: reminder.day_of_week ?? null,
  time_of_day: reminder.time_of_day,
  message: reminder.message,
  is_enabled: reminder.is_enabled ?? true,
});

/** In the order the user reads them: by type, then day (every day first), then time */
export function sortReminders<T extends ReminderInput>(reminders: T[]): T[] {
  const typeOrder = (r: ReminderInput) => (r.message_type === 'training_reminder' ? 0 : 1);
  return [...reminders].sort(
    (a, b) =>
      typeOrder(a) - typeOrder(b) ||
      (a.day_of_week ?? 0) - (b.day_of_week ?? 0) ||
      a.time_of_day.localeCompare(b.time_of_day),
  );
}
