import type { ApiError } from '@/api/errors';
import type { components } from '@/api/schema';
import type {
  CreateDietPlanRequest,
  DayMealInput,
  DietPlan,
  DietPlanPatch,
  DietType,
  FoodItem,
  Meal,
} from '@/diet/diet-api';
import { MEAL_TYPE_LABELS } from '@/diet/labels';
import { parseNumber } from '@/profile/validation';

type Goal = components['schemas']['Goal'];
type Sex = components['schemas']['Sex'];
type MealType = components['schemas']['MealType'];

// algorithms.md 0 "Own targets" and "Own plans"
export const KCAL_RANGE = { min: 1000, max: 6000 };
export const MACRO_MAX = 600;
export const MEAL_ITEMS_MAX = 10;
export const GRAMS_RANGE = { min: 1, max: 2000 };
export const PLAN_NAME_MAX = 45;

/** Section 2 step 1 floor the plan is compared with (algorithms.md 13.2): 1500 male, else 1200 */
export const recommendedMinimum = (sex: Sex | null | undefined) => (sex === 'male' ? 1500 : 1200);

/** Own targets while the user types: the numbers stay text until they are checked */
export type TargetsForm = {
  name: string;
  kcal: string;
  /** 'auto': the server splits the macros from the calories and the profile's goal (section 2 steps 2–4) */
  macros: 'auto' | 'own';
  protein: string;
  fat: string;
  carbs: string;
  meals_per_day: number;
  diet_type: DietType;
};
export type TargetsField = 'name' | 'kcal' | 'protein' | 'fat' | 'carbs' | 'macros';
export type TargetsErrors = Partial<Record<TargetsField, string>>;

export const newTargetsForm = (kcal: number | null): TargetsForm => ({
  name: '',
  kcal: kcal === null ? '' : String(kcal),
  macros: 'auto',
  protein: '',
  fat: '',
  carbs: '',
  meals_per_day: 3,
  diet_type: 'omnivore',
});

/** A saved plan as the form; its macros are shown as own values, so nothing changes until the user edits */
export const targetsFormOf = (plan: DietPlan): TargetsForm => ({
  name: plan.name,
  kcal: String(plan.daily_cal_goal),
  macros: 'own',
  protein: String(plan.protein_goal),
  fat: String(plan.fat_goal),
  carbs: String(plan.carbs_goal),
  meals_per_day: plan.meals_per_day,
  diet_type: plan.diet_type,
});

/** kcal of the macros: 4 per g of protein and carbs, 9 per g of fat */
export const macroKcal = (protein: number, fat: number, carbs: number) => 4 * protein + 4 * carbs + 9 * fat;

/** The largest allowed gap between the macros' kcal and the target: max(10 % of kcal, 50 kcal) (13.2) */
export const macroTolerance = (kcal: number) => Math.max(kcal * 0.1, 50);

function checkMacro(text: string): string | undefined {
  const value = parseNumber(text);
  if (value === null || !/^\d+([.,]\d{1,2})?$/.test(text.trim())) return 'Enter grams, at most 2 decimals.';
  if (value > MACRO_MAX) return `Enter 0 to ${MACRO_MAX} g.`;
  return undefined;
}

export function checkTargets(form: TargetsForm, nameRequired = false): TargetsErrors {
  const errors: TargetsErrors = {};
  const name = form.name.trim();
  if (nameRequired && !name) errors.name = 'Enter a name.';
  if (name.length > PLAN_NAME_MAX) errors.name = `At most ${PLAN_NAME_MAX} characters.`;
  const kcal = parseNumber(form.kcal);
  if (kcal === null || !Number.isInteger(kcal)) errors.kcal = 'Enter whole kcal.';
  else if (kcal < KCAL_RANGE.min || kcal > KCAL_RANGE.max) {
    errors.kcal = `Enter ${KCAL_RANGE.min} to ${KCAL_RANGE.max} kcal.`;
  }
  if (form.macros === 'own') {
    errors.protein = checkMacro(form.protein);
    errors.fat = checkMacro(form.fat);
    errors.carbs = checkMacro(form.carbs);
    if (!errors.kcal && !errors.protein && !errors.fat && !errors.carbs) {
      const fromMacros = macroKcal(parseNumber(form.protein)!, parseNumber(form.fat)!, parseNumber(form.carbs)!);
      if (Math.abs(fromMacros - kcal!) > macroTolerance(kcal!)) {
        errors.macros =
          `These macros give ${Math.round(fromMacros)} kcal (4 per g of protein and carbs, 9 per g of fat). ` +
          `Bring them within ${Math.round(macroTolerance(kcal!))} kcal of ${kcal} kcal, or let the app split them.`;
      }
    }
  }
  return Object.fromEntries(Object.entries(errors).filter(([, error]) => error)) as TargetsErrors;
}

const macrosOf = (form: TargetsForm) => ({
  protein_goal: parseNumber(form.protein)!,
  fat_goal: parseNumber(form.fat)!,
  carbs_goal: parseNumber(form.carbs)!,
});

/**
 * A checked form as POST /diet-plans takes it; a targets-only plan has no meals. The goal is left out,
 * so the server takes the profile's (13.2): it is set in the profile, not per plan.
 */
export function toCreateRequest(form: TargetsForm): CreateDietPlanRequest {
  const name = form.name.trim();
  return {
    ...(name ? { name } : {}),
    daily_cal_goal: parseNumber(form.kcal)!,
    ...(form.macros === 'own' ? macrosOf(form) : {}),
    meals_per_day: form.meals_per_day,
    diet_type: form.diet_type,
    meals: [],
  };
}

/**
 * Only what changed, as PATCH /diet-plans/{id} takes it. The macros go all three or none; calories sent
 * without macros make the server split them again, so "let the app split them" always sends the calories,
 * with the profile's goal when the plan was made for another one (the split depends on the goal).
 */
export function toPatch(plan: DietPlan, form: TargetsForm, profileGoal: Goal | null): DietPlanPatch {
  const patch: DietPlanPatch = {};
  const name = form.name.trim();
  if (name !== plan.name) patch.name = name;
  const kcal = parseNumber(form.kcal)!;
  if (form.macros === 'auto') {
    if (profileGoal && profileGoal !== plan.goal) patch.goal = profileGoal;
    patch.daily_cal_goal = kcal;
    return patch;
  }
  if (kcal !== plan.daily_cal_goal) patch.daily_cal_goal = kcal;
  const macros = macrosOf(form);
  const changed =
    macros.protein_goal !== plan.protein_goal ||
    macros.fat_goal !== plan.fat_goal ||
    macros.carbs_goal !== plan.carbs_goal;
  if (changed || patch.daily_cal_goal !== undefined) Object.assign(patch, macros);
  return patch;
}

// ---------------------------------------------------------------- meals of a day

export type MealItemForm = { food_item_id: number; name: string; grams: string; allergy: boolean };
export type MealForm = { key: string; id?: number; meal_type: MealType; time: string; items: MealItemForm[] };
export type MealErrors = { time?: string; items?: string; byFood: Record<number, string> };
export type DayErrors = { meals?: string; byMeal: Record<string, MealErrors> };

let lastKey = 0;
const newKey = () => `meal-${++lastKey}`;

/** The day's meals as the form, in their order; the stored time is kept unless the user changes it */
export function mealsOfDay(plan: DietPlan, day: number): MealForm[] {
  return plan.meals
    .filter((meal) => meal.day_index === day)
    .sort((a, b) => a.meal_order - b.meal_order)
    .map((meal: Meal) => ({
      key: `meal-id-${meal.id}`,
      id: meal.id,
      meal_type: meal.meal_type,
      time: meal.planned_time.slice(0, 5),
      items: meal.items.map((item) => ({
        food_item_id: item.food_item_id,
        name: item.name,
        grams: String(item.grams),
        allergy: item.allergy_warning,
      })),
    }));
}

export const newMeal = (mealType: MealType): MealForm => ({ key: newKey(), meal_type: mealType, time: '', items: [] });

/** The meal types of the algorithms.md 5.1 slots, in order, per `meals_per_day` */
const SLOT_TYPES: Record<number, MealType[]> = {
  3: ['breakfast', 'lunch', 'dinner'],
  4: ['breakfast', 'lunch', 'snack', 'dinner'],
  5: ['breakfast', 'snack', 'lunch', 'snack', 'dinner'],
};

/** The type a new meal starts with: the first slot of the plan's row that the day does not fill yet */
export function nextMealType(meals: MealForm[], mealsPerDay: number): MealType {
  const left = [...meals.map((meal) => meal.meal_type)];
  for (const type of SLOT_TYPES[mealsPerDay] ?? SLOT_TYPES[3]) {
    const used = left.indexOf(type);
    if (used === -1) return type;
    left.splice(used, 1);
  }
  return 'snack';
}

/** Adds a picked food; the same food again in a meal adds its grams to the first one (each food once, 13.2) */
export function addFood(meal: MealForm, food: FoodItem, grams: number, allergenIds: number[]): MealForm {
  const existing = meal.items.find((item) => item.food_item_id === food.id);
  if (existing) {
    const total = Math.min((parseNumber(existing.grams) ?? 0) + grams, GRAMS_RANGE.max);
    return {
      ...meal,
      items: meal.items.map((item) =>
        item.food_item_id === food.id ? { ...item, grams: String(Math.round(total * 10) / 10) } : item,
      ),
    };
  }
  const allergy = food.allergen_ids.some((id) => allergenIds.includes(id));
  return {
    ...meal,
    items: [...meal.items, { food_item_id: food.id, name: food.name, grams: String(grams), allergy }],
  };
}

const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

export function checkDayMeals(meals: MealForm[], mealsPerDay: number): DayErrors {
  const errors: DayErrors = { byMeal: {} };
  if (meals.length > mealsPerDay) errors.meals = `This plan has at most ${mealsPerDay} meals a day.`;
  for (const meal of meals) {
    const mealErrors: MealErrors = { byFood: {} };
    if (meal.time.trim() && !TIME.test(meal.time.trim()))
      mealErrors.time = 'Enter the time as HH:MM, for example 08:00.';
    if (meal.items.length === 0) mealErrors.items = 'Add at least one food, or remove the meal.';
    if (meal.items.length > MEAL_ITEMS_MAX) mealErrors.items = `At most ${MEAL_ITEMS_MAX} foods a meal.`;
    for (const item of meal.items) {
      const grams = parseNumber(item.grams);
      if (grams === null || !/^\d+([.,]\d)?$/.test(item.grams.trim())) {
        mealErrors.byFood[item.food_item_id] = 'Enter grams, at most 1 decimal.';
      } else if (grams < GRAMS_RANGE.min || grams > GRAMS_RANGE.max) {
        mealErrors.byFood[item.food_item_id] = `Enter ${GRAMS_RANGE.min} to ${GRAMS_RANGE.max} g.`;
      }
    }
    if (mealErrors.time || mealErrors.items || Object.keys(mealErrors.byFood).length > 0) {
      errors.byMeal[meal.key] = mealErrors;
    }
  }
  return errors;
}

export const dayHasErrors = (errors: DayErrors) => Boolean(errors.meals || Object.keys(errors.byMeal).length > 0);

/**
 * The checked meals as PUT /diet-plans/{id}/days/{day} takes them (merged by id). An empty time leaves
 * `planned_time` out, so the server uses the meal type's slot of algorithms.md 5.1.
 */
export function toDayInput(meals: MealForm[]): DayMealInput[] {
  return meals.map((meal) => ({
    ...(meal.id ? { id: meal.id } : {}),
    meal_type: meal.meal_type,
    ...(meal.time.trim() ? { planned_time: meal.time.trim() } : {}),
    items: meal.items.map((item) => ({ food_item_id: item.food_item_id, grams: parseNumber(item.grams)! })),
  }));
}

/** Text for a 422 of own targets or a day of meals (api-rules.md Own plans); null for other errors */
export function dietSaveMessage(error: ApiError, meals: MealForm[] = []): string | null {
  if (error.status !== 422) return null;
  for (const detail of error.details) {
    const field = detail.field ?? '';
    const mealMatch = /meals\.(\d+)/.exec(field);
    const itemMatch = /items\.(\d+)/.exec(field);
    const meal = mealMatch ? meals[Number(mealMatch[1])] : undefined;
    const item = meal && itemMatch ? meal.items[Number(itemMatch[1])] : undefined;
    const where = meal ? `${MEAL_TYPE_LABELS[meal.meal_type]}: ` : '';
    switch (detail.code) {
      case 'macros_mismatch':
        return 'Protein, fat and carbs do not match the calories. Change them, or let the app split them.';
      case 'unknown_food':
        return `${where}${item?.name ?? 'A food'} is no longer available. Remove it and pick another food.`;
      case 'duplicate':
        return `${where}${item?.name ?? 'A food'} is in the meal twice. Keep it once with the total grams.`;
      case 'too_large':
        return `${where}this meal is too large. Lower the grams.`;
      case 'too_long':
        return 'There are more meals than this plan has a day. Remove one.';
      case 'unknown_id':
        return 'This day was changed meanwhile. Open it again and repeat your change.';
    }
  }
  return null;
}
