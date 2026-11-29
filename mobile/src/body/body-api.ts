import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';
import { parseNumber, WEIGHT_RANGE } from '@/profile/validation';

type Schemas = components['schemas'];
export type BodyMetrics = Schemas['BodyMetrics'];
export type BodyMetricsInput = Schemas['BodyMetricsInput'];
export type Profile = Schemas['Profile'];

/** Measurements newest first (api-rules.md Logs) */
export function getBodyMetrics(): Promise<BodyMetrics[]> {
  return unwrap(api.GET('/body-metrics'));
}

/**
 * Saves the measurement of a day; saving again for that day replaces it. The newest one
 * becomes the profile's current weight and the calorie targets follow (api-rules.md Logs).
 */
export function saveBodyMetrics(input: BodyMetricsInput): Promise<BodyMetrics> {
  return unwrap(api.POST('/body-metrics', { body: input }));
}

/** Soft delete; deleting the newest restores the previous weight in the profile */
export async function deleteBodyMetrics(id: number): Promise<void> {
  await unwrap(api.DELETE('/body-metrics/{body_metrics_id}', { params: { path: { body_metrics_id: id } } }));
}

/** The profile after a save or delete changed its current weight */
export function getProfile(): Promise<Profile> {
  return unwrap(api.GET('/users/me/profile'));
}

/** Optional measurements in cm, in the order of the form */
export const CIRCUMFERENCES = [
  { key: 'waist', label: 'Waist' },
  { key: 'hip', label: 'Hips' },
  { key: 'chest', label: 'Chest' },
  { key: 'bicep', label: 'Biceps' },
  { key: 'thigh', label: 'Thigh' },
  { key: 'calf', label: 'Calf' },
] as const;

type Circumference = (typeof CIRCUMFERENCES)[number]['key'];

export type BodyForm = { measured_on: string; weight: string; fat_percentage: string } & Record<Circumference, string>;

export const emptyBodyForm = (date: string): BodyForm => ({
  measured_on: date,
  weight: '',
  fat_percentage: '',
  waist: '',
  hip: '',
  chest: '',
  bicep: '',
  thigh: '',
  calf: '',
});

/** The saved measurement as form text, to change it */
export function bodyToForm(entry: BodyMetrics): BodyForm {
  const text = (value: number | null | undefined) => (value === null || value === undefined ? '' : String(value));
  return {
    measured_on: entry.measured_on,
    weight: String(entry.weight),
    fat_percentage: text(entry.fat_percentage),
    waist: text(entry.waist),
    hip: text(entry.hip),
    chest: text(entry.chest),
    bicep: text(entry.bicep),
    thigh: text(entry.thigh),
    calf: text(entry.calf),
  };
}

const NUMBER = 'Enter a number, for example 80.5.';
// The database keeps body values to 2 decimals and below 1000 (NUMERIC(5,2))
const MAX_CM = 999.99;

/**
 * Checks the form as BodyMetricsInput does (weight 30–300 kg, measurements above 0, fat 0–100 %,
 * a date not after today) and builds the request, or returns one message per wrong field.
 */
export function checkBodyForm(
  form: BodyForm,
  today: string,
): { input: Omit<BodyMetricsInput, 'client_uuid'> } | { errors: Partial<Record<keyof BodyForm, string>> } {
  const errors: Partial<Record<keyof BodyForm, string>> = {};
  if (!/^\d{4}-\d{2}-\d{2}$/.test(form.measured_on) || Number.isNaN(Date.parse(form.measured_on))) {
    errors.measured_on = 'Enter the date as YYYY-MM-DD.';
  } else if (form.measured_on > today) {
    errors.measured_on = 'The date cannot be in the future.';
  }

  const weight = parseNumber(form.weight);
  if (!form.weight.trim()) {
    errors.weight = 'Enter your weight.';
  } else if (weight === null) {
    errors.weight = NUMBER;
  } else if (weight < WEIGHT_RANGE.min || weight > WEIGHT_RANGE.max) {
    errors.weight = `Enter from ${WEIGHT_RANGE.min} to ${WEIGHT_RANGE.max} kg.`;
  }

  const optional = (key: keyof BodyForm, max: number, min: number, minIncluded: boolean): number | null => {
    const text = form[key].trim();
    if (!text) return null;
    const value = parseNumber(text);
    if (value === null) {
      errors[key] = NUMBER;
    } else if ((minIncluded ? value < min : value <= min) || value > max) {
      errors[key] = minIncluded ? `Enter from ${min} to ${max}.` : `Enter more than ${min}, at most ${max}.`;
    }
    return value;
  };
  const circumferences = Object.fromEntries(
    CIRCUMFERENCES.map(({ key }) => [key, optional(key, MAX_CM, 0, false)]),
  ) as Record<Circumference, number | null>;
  const fat = optional('fat_percentage', 100, 0, true);

  if (Object.keys(errors).length > 0) {
    return { errors };
  }
  return { input: { measured_on: form.measured_on, weight: weight!, fat_percentage: fat, ...circumferences } };
}

/** "Waist 82 cm · Fat 18 %", or null without optional values */
export function measurementsText(entry: BodyMetrics): string | null {
  const parts: string[] = CIRCUMFERENCES.flatMap(({ key, label }) => {
    const value = entry[key];
    return value === null || value === undefined ? [] : [`${label} ${value} cm`];
  });
  if (entry.fat_percentage !== null && entry.fat_percentage !== undefined) {
    parts.push(`Fat ${entry.fat_percentage} %`);
  }
  return parts.length > 0 ? parts.join(' · ') : null;
}
