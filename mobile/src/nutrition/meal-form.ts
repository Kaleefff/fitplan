import type { FoodItem, Meal } from '@/diet/diet-api';

// NutritionLogItemInput: grams > 0, at most 99999.9
const MAX_GRAMS = 99999.9;

/** A food of the meal being logged; kcal per 100 g is known for foods picked from the database */
export type DraftItem = { food_item_id: number; name: string; grams: number; kcalPer100g: number | null };

const toTenth = (value: number) => Math.round(value * 10) / 10;

/** Adds a food; the same food again adds its grams to the first one (one food per log, api-rules.md Logs) */
export function addFood(items: DraftItem[], food: FoodItem, grams: number): DraftItem[] {
  const index = items.findIndex((item) => item.food_item_id === food.id);
  if (index === -1) {
    return [...items, { food_item_id: food.id, name: food.name, grams, kcalPer100g: food.cals_per_100g }];
  }
  return items.map((item, i) =>
    i === index
      ? { ...item, grams: Math.min(toTenth(item.grams + grams), MAX_GRAMS), kcalPer100g: food.cals_per_100g }
      : item,
  );
}

export const setGrams = (items: DraftItem[], index: number, grams: number) =>
  items.map((item, i) => (i === index ? { ...item, grams } : item));

export const removeItem = (items: DraftItem[], index: number) => items.filter((_, i) => i !== index);

/** The foods of a planned meal; their kcal per 100 g are not in the plan */
export const itemsOfMeal = (meal: Meal): DraftItem[] =>
  meal.items.map((item) => ({
    food_item_id: item.food_item_id,
    name: item.name,
    grams: item.grams,
    kcalPer100g: null,
  }));

/** Rough kcal while editing, or null when a food's value is not known; the server computes the real one */
export function estimateKcal(items: DraftItem[]): number | null {
  let total = 0;
  for (const item of items) {
    if (item.kcalPer100g === null) return null;
    total += (item.kcalPer100g * item.grams) / 100;
  }
  return Math.round(total);
}
