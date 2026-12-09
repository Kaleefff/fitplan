import { api, unwrap } from '@/api/client';
import type { ApiError } from '@/api/errors';
import type { components } from '@/api/schema';
import type { FoodItem } from '@/diet/diet-api';
import { parseNumber } from '@/profile/validation';

type Schemas = components['schemas'];
export type CustomFoodInput = Schemas['CustomFoodInput'];
export type Allergen = Schemas['Allergen'];
export type CustomItemInput = Schemas['NutritionLogCustomItemInput'];

// algorithms.md 0 "Own foods" (per 100 g) and "One-off items" (the eaten amount)
export const FOOD_NAME_MAX = 150;
export const KCAL_100G_MAX = 900;
export const MACRO_100G_MAX = 100;
export const SERVING_RANGE = { min: 1, max: 2000 };
export const OWN_FOODS_MAX = 500;
export const ONE_OFF_MAX = 20;
export const ONE_OFF_KCAL_MAX = 5000;
export const ONE_OFF_MACRO_MAX = 500;
export const ONE_OFF_GRAMS = { min: 0.1, max: 5000 };

/** Half up to 2 places on the decimal value, so 0.125 → 0.13 despite binary floats */
export const roundHalfUp2 = (value: number) => Math.floor(Number((value * 100).toFixed(6)) + 0.5) / 100;

/** A per-serving value as per 100 g: value × 100 ÷ serving_g, half up to 2 places (13.4) */
export const perHundred = (value: number, servingG: number) => roundHalfUp2((value * 100) / servingG);

// ---------------------------------------------------------------- the API

export function createOwnFood(input: CustomFoodInput): Promise<FoodItem> {
  return unwrap(api.POST('/foods', { body: input }));
}

/** The whole food as changed; the checks apply to the food after the change (api-rules.md Own foods) */
export function updateOwnFood(foodId: number, input: CustomFoodInput): Promise<FoodItem> {
  return unwrap(api.PATCH('/foods/{food_id}', { params: { path: { food_id: foodId } }, body: input }));
}

/** 204 whether it is deleted or deactivated; logs and plan meals keep its name */
export async function deleteOwnFood(foodId: number): Promise<void> {
  await unwrap(api.DELETE('/foods/{food_id}', { params: { path: { food_id: foodId } } }));
}

export function getAllergens(): Promise<Allergen[]> {
  return unwrap(api.GET('/allergens'));
}

// ---------------------------------------------------------------- the own-food form

/** The values the user typed: per 100 g, or per serving of `serving` grams */
export type FoodValues = { kcal: string; protein: string; fat: string; carbs: string };
export type OwnFoodForm = FoodValues & {
  name: string;
  basis: 'per100' | 'serving';
  /** The usual portion; required per serving, optional per 100 g */
  serving: string;
  vegetarian: boolean;
  vegan: boolean;
  allergen_ids: number[];
};
export type OwnFoodField = 'name' | 'serving' | 'kcal' | 'protein' | 'fat' | 'carbs' | 'macros' | 'vegan';
export type OwnFoodErrors = Partial<Record<OwnFoodField, string>>;

export const EMPTY_FOOD_FORM: OwnFoodForm = {
  name: '',
  basis: 'per100',
  serving: '',
  kcal: '',
  protein: '',
  fat: '',
  carbs: '',
  vegetarian: false,
  vegan: false,
  allergen_ids: [],
};

/** A stored own food as the form, per 100 g; a usual portion of 100 g is shown as none */
export const foodToForm = (food: FoodItem): OwnFoodForm => ({
  name: food.name,
  basis: 'per100',
  serving: food.default_portion_g === 100 ? '' : String(food.default_portion_g),
  kcal: String(food.cals_per_100g),
  protein: String(food.protein_per_100g),
  fat: String(food.fat_per_100g),
  carbs: String(food.carbs_per_100g),
  vegetarian: food.is_vegetarian,
  vegan: food.is_vegan,
  allergen_ids: food.allergen_ids,
});

const DECIMALS_2 = /^\d+([.,]\d{1,2})?$/;
const DECIMALS_1 = /^\d+([.,]\d)?$/;

function readValue(text: string, pattern: RegExp, message: string): number | string {
  const value = parseNumber(text);
  return value === null || !pattern.test(text.trim()) ? message : value;
}

export type Per100 = { kcal: number; protein: number; fat: number; carbs: number };

/** The typed values per 100 g, or the errors; per serving they are converted first (13.4) */
export function valuesPer100(
  form: Pick<OwnFoodForm, keyof FoodValues | 'basis'>,
  servingG: number | null,
): { errors: OwnFoodErrors } | { values: Per100 } {
  const errors: OwnFoodErrors = {};
  const read: Partial<Per100> = {};
  for (const key of ['kcal', 'protein', 'fat', 'carbs'] as const) {
    const value = readValue(form[key], DECIMALS_2, 'Enter a number, at most 2 decimals.');
    if (typeof value === 'string') errors[key] = value;
    else read[key] = form.basis === 'serving' && servingG ? perHundred(value, servingG) : value;
  }
  if (Object.keys(errors).length > 0) return { errors };
  const values = read as Per100;
  const per = form.basis === 'serving' ? ' (per 100 g)' : '';
  if (values.kcal > KCAL_100G_MAX) {
    errors.kcal = `That is ${values.kcal} kcal per 100 g; at most ${KCAL_100G_MAX}.`;
  }
  for (const key of ['protein', 'fat', 'carbs'] as const) {
    if (values[key] > MACRO_100G_MAX) errors[key] = `That is ${values[key]} g${per}; at most ${MACRO_100G_MAX} g.`;
  }
  const sum = roundHalfUp2(values.protein + values.fat + values.carbs);
  if (!errors.protein && !errors.fat && !errors.carbs && sum > MACRO_100G_MAX) {
    errors.macros = `Protein, fat and carbs add up to ${sum} g per 100 g; 100 g of food holds at most ${MACRO_100G_MAX} g.`;
  }
  return Object.keys(errors).length > 0 ? { errors } : { values };
}

/** The checked form as POST or PATCH /foods take it, or the errors */
export function checkOwnFood(form: OwnFoodForm): { input: CustomFoodInput } | { errors: OwnFoodErrors } {
  const errors: OwnFoodErrors = {};
  const name = form.name.trim();
  if (!name) errors.name = 'Enter a name.';
  else if (name.length > FOOD_NAME_MAX) errors.name = `At most ${FOOD_NAME_MAX} characters.`;

  let serving: number | null = null;
  if (form.serving.trim() || form.basis === 'serving') {
    const value = readValue(form.serving, DECIMALS_1, 'Enter grams, at most 1 decimal.');
    if (typeof value === 'string') errors.serving = value;
    else if (value < SERVING_RANGE.min || value > SERVING_RANGE.max) {
      errors.serving = `Enter ${SERVING_RANGE.min} to ${SERVING_RANGE.max} g.`;
    } else serving = value;
  }
  if (form.vegan && !form.vegetarian) errors.vegan = 'A vegan food is also vegetarian.';

  const checked = form.basis === 'serving' && serving === null ? { errors: {} } : valuesPer100(form, serving);
  if ('errors' in checked) Object.assign(errors, checked.errors);
  if (Object.keys(errors).length > 0 || 'errors' in checked) return { errors };
  const { kcal, protein, fat, carbs } = checked.values;
  return {
    input: {
      name,
      cals_per_100g: kcal,
      protein_per_100g: protein,
      fat_per_100g: fat,
      carbs_per_100g: carbs,
      serving_g: serving,
      is_vegetarian: form.vegetarian,
      is_vegan: form.vegan,
      allergen_ids: [...form.allergen_ids].sort((a, b) => a - b),
    },
  };
}

const codesOf = (error: ApiError) => error.details.map((detail) => detail.code);

/** Text for a failed save of an own food; `field` puts it under that field */
export function ownFoodSaveError(error: ApiError): { field?: OwnFoodField; message: string } | null {
  const codes = codesOf(error);
  if (error.status === 409 && codes.includes('duplicate')) {
    return { field: 'name', message: 'You already have a food with this name.' };
  }
  if (error.status === 409 && codes.includes('limit_reached')) {
    return { message: `You have ${OWN_FOODS_MAX} own foods. Delete one to add a new one.` };
  }
  if (error.status === 404) {
    return { message: 'This food is no longer in your foods.' };
  }
  if (codes.includes('macros_over_100')) {
    return { field: 'macros', message: 'Protein, fat and carbs add up to more than 100 g per 100 g.' };
  }
  if (codes.includes('vegan_not_vegetarian')) {
    return { field: 'vegan', message: 'A vegan food is also vegetarian.' };
  }
  if (error.status === 422 && codes.includes('not_found')) {
    return { message: 'An allergen is no longer available. Choose the allergens again.' };
  }
  return null;
}

// ---------------------------------------------------------------- one-off items (13.5)

/** A one-off product of the meal being logged: the values of the amount eaten, as entered */
export type OneOffItem = CustomItemInput & { key: string };
export type OneOffForm = FoodValues & { name: string; grams: string };
/** `food`: the values per 100 g fail the own-food checks, so it cannot be saved for later */
export type OneOffErrors = Partial<Record<'name' | 'grams' | 'food' | keyof FoodValues, string>>;

export const EMPTY_ONE_OFF: OneOffForm = { name: '', grams: '', kcal: '', protein: '', fat: '', carbs: '' };

export const oneOffToForm = (item: OneOffItem): OneOffForm => ({
  name: item.name,
  grams: item.grams == null ? '' : String(item.grams),
  kcal: String(item.kcal),
  protein: String(item.protein),
  fat: String(item.fat),
  carbs: String(item.carbs),
});

let lastKey = 0;

/**
 * The checked one-off item, or the errors. To save it as an own food for later the grams are needed,
 * within a serving (1–2000 g), and the values per 100 g must pass the own-food checks.
 */
export function checkOneOff(
  form: OneOffForm,
  saveAsFood: boolean,
): { item: OneOffItem; food: CustomFoodInput | null } | { errors: OneOffErrors } {
  const errors: OneOffErrors = {};
  const name = form.name.trim();
  if (!name) errors.name = 'Enter a name.';
  else if (name.length > FOOD_NAME_MAX) errors.name = `At most ${FOOD_NAME_MAX} characters.`;

  let grams: number | null = null;
  if (form.grams.trim()) {
    const value = readValue(form.grams, DECIMALS_1, 'Enter grams, at most 1 decimal.');
    if (typeof value === 'string') errors.grams = value;
    else if (saveAsFood && (value < SERVING_RANGE.min || value > SERVING_RANGE.max)) {
      errors.grams = `To save it as your food, enter ${SERVING_RANGE.min} to ${SERVING_RANGE.max} g.`;
    } else if (value < ONE_OFF_GRAMS.min || value > ONE_OFF_GRAMS.max) {
      errors.grams = `Enter ${ONE_OFF_GRAMS.min} to ${ONE_OFF_GRAMS.max} g.`;
    } else grams = value;
  } else if (saveAsFood) {
    errors.grams = 'Enter the grams you ate, to save it as your food.';
  }

  const values: Partial<Per100> = {};
  for (const key of ['kcal', 'protein', 'fat', 'carbs'] as const) {
    const value = readValue(form[key], DECIMALS_2, 'Enter a number, at most 2 decimals.');
    const max = key === 'kcal' ? ONE_OFF_KCAL_MAX : ONE_OFF_MACRO_MAX;
    if (typeof value === 'string') errors[key] = value;
    else if (value > max) errors[key] = `Enter 0 to ${max}.`;
    else values[key] = value;
  }
  if (Object.keys(errors).length > 0) return { errors };

  const { kcal, protein, fat, carbs } = values as Per100;
  const item: OneOffItem = { key: `one-off-${++lastKey}`, name, grams, kcal, protein, fat, carbs };
  if (!saveAsFood) return { item, food: null };

  const per100 = valuesPer100(
    { basis: 'serving', kcal: form.kcal, protein: form.protein, fat: form.fat, carbs: form.carbs },
    grams,
  );
  if ('errors' in per100) {
    const first = Object.values(per100.errors)[0];
    return { errors: { food: `It cannot be saved as your food: ${first}` } };
  }
  const food: CustomFoodInput = {
    name,
    cals_per_100g: per100.values.kcal,
    protein_per_100g: per100.values.protein,
    fat_per_100g: per100.values.fat,
    carbs_per_100g: per100.values.carbs,
    serving_g: grams,
    is_vegetarian: false,
    is_vegan: false,
    allergen_ids: [],
  };
  return { item, food };
}

export const toCustomItemInput = ({ key: _key, ...item }: OneOffItem): CustomItemInput => item;
