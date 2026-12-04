import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { toApiError, userMessage } from '@/api/errors';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';
import { WarningNote } from '@/components/warning-note';
import { getDietPlan, replaceDietDay, type DietPlan } from '@/diet/diet-api';
import { MEAL_TYPE_LABELS } from '@/diet/labels';
import {
  addFood,
  checkDayMeals,
  dayHasErrors,
  dietSaveMessage,
  mealsOfDay,
  MEAL_ITEMS_MAX,
  newMeal,
  nextMealType,
  toDayInput,
  type DayErrors,
  type MealErrors,
  type MealForm,
} from '@/diet/own-diet';
import { useAppTheme } from '@/hooks/use-app-theme';
import { getAllergies } from '@/profile/profile-api';
import { FoodPicker } from '@/scanner/food-picker';

const NO_ERRORS: DayErrors = { byMeal: {} };
const NO_MEAL_ERRORS: MealErrors = { byFood: {} };
const ENDED = 'This plan has ended, so it can no longer be changed.';
const ALLERGY = 'Has one of your allergens.';

const MEAL_TYPE_OPTIONS = (Object.keys(MEAL_TYPE_LABELS) as (keyof typeof MEAL_TYPE_LABELS)[]).map((value) => ({
  value,
  label: MEAL_TYPE_LABELS[value],
}));

type Load =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; plan: DietPlan; allergenIds: number[] };

const mealTitle = (meal: MealForm, index: number) => `Meal ${index + 1}: ${MEAL_TYPE_LABELS[meal.meal_type]}`;

type MealEditorProps = {
  meal: MealForm;
  index: number;
  errors: MealErrors;
  onChange: (meal: MealForm) => void;
  onAddFood: () => void;
  onRemove: () => void;
};

function MealEditor({ meal, index, errors, onChange, onAddFood, onRemove }: MealEditorProps) {
  const { spacing } = useAppTheme();
  const title = mealTitle(meal, index);
  return (
    <Card style={{ gap: spacing.md }}>
      <AppText variant="title" accessibilityRole="header">
        {title}
      </AppText>
      <OptionGroup
        label={`Type of meal ${index + 1}`}
        options={MEAL_TYPE_OPTIONS}
        value={meal.meal_type}
        onChange={(meal_type) => onChange({ ...meal, meal_type })}
      />
      <TextField
        label={`Time of meal ${index + 1} (optional)`}
        value={meal.time}
        onChangeText={(time) => onChange({ ...meal, time })}
        error={errors.time}
        placeholder="HH:MM"
        helper={meal.time.trim() ? undefined : 'Left empty, the usual time of this meal type is used.'}
        keyboardType="numbers-and-punctuation"
        maxLength={5}
      />
      {meal.items.map((item) => (
        <View key={item.food_item_id} style={{ gap: spacing.xs }}>
          <View style={[styles.row, { gap: spacing.sm }]}>
            <View style={styles.fill}>
              <TextField
                label={item.name}
                accessibilityLabel={`Grams of ${item.name}`}
                unit="g"
                value={item.grams}
                onChangeText={(grams) =>
                  onChange({
                    ...meal,
                    items: meal.items.map((other) =>
                      other.food_item_id === item.food_item_id ? { ...other, grams } : other,
                    ),
                  })
                }
                error={errors.byFood[item.food_item_id]}
                keyboardType="decimal-pad"
              />
            </View>
            <Button
              title="Remove"
              accessibilityLabel={`Remove ${item.name} from meal ${index + 1}`}
              variant="ghost"
              onPress={() =>
                onChange({ ...meal, items: meal.items.filter((other) => other.food_item_id !== item.food_item_id) })
              }
            />
          </View>
          {item.allergy ? <WarningNote text={`${item.name}: ${ALLERGY}`} /> : null}
        </View>
      ))}
      {errors.items ? <FormMessage message={errors.items} /> : null}
      {meal.items.length < MEAL_ITEMS_MAX ? (
        <Button
          title="Add a food"
          accessibilityLabel={`Add a food to meal ${index + 1}`}
          variant="secondary"
          onPress={onAddFood}
        />
      ) : null}
      <Button title={`Remove meal ${index + 1}`} variant="ghost" onPress={onRemove} />
    </Card>
  );
}

// The meals of one day of a diet plan (M-26, FR-P12, P16): own foods or database foods with grams,
// saved as the whole day (merged by id)
export default function DietDayScreen() {
  const { spacing } = useAppTheme();
  const params = useLocalSearchParams<{ planId: string; day: string }>();
  const planId = Number(params.planId);
  const day = Number(params.day);
  const [load, setLoad] = useState<Load>({ status: 'loading' });
  const [meals, setMeals] = useState<MealForm[]>([]);
  const [errors, setErrors] = useState<DayErrors>(NO_ERRORS);
  const [message, setMessage] = useState<string | null>(null);
  const [picking, setPicking] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let current = true;
    Promise.all([getDietPlan(planId), getAllergies().catch(() => [])])
      .then(([plan, allergies]) => {
        if (!current) return;
        if (!plan || plan.status === 'archived') {
          setLoad({ status: 'error', message: ENDED });
          return;
        }
        setMeals(mealsOfDay(plan, day));
        setLoad({ status: 'ready', plan, allergenIds: allergies.map((allergen) => allergen.id) });
      })
      .catch((error) => current && setLoad({ status: 'error', message: userMessage(toApiError(error)) }));
    return () => {
      current = false;
    };
  }, [planId, day]);

  if (load.status === 'loading') {
    return (
      <Screen>
        <ActivityIndicator accessibilityLabel="Loading the meals" />
      </Screen>
    );
  }
  if (load.status === 'error') {
    return (
      <Screen>
        <FormMessage message={load.message} />
        <Button title="Back" variant="secondary" onPress={() => router.back()} />
      </Screen>
    );
  }

  const { plan, allergenIds } = load;

  function changeMeal(meal: MealForm) {
    setMeals((now) => now.map((other) => (other.key === meal.key ? meal : other)));
    setErrors((now) => ({ ...now, meals: undefined, byMeal: { ...now.byMeal, [meal.key]: NO_MEAL_ERRORS } }));
  }

  async function save() {
    const found = checkDayMeals(meals, plan.meals_per_day);
    setErrors(found);
    if (dayHasErrors(found)) {
      setMessage(found.meals ?? 'Check the marked fields.');
      return;
    }
    setMessage(null);
    setSaving(true);
    try {
      await replaceDietDay(plan.id, day, toDayInput(meals));
      router.back();
    } catch (error) {
      const apiError = toApiError(error);
      setMessage(
        apiError.status === 409 || apiError.status === 404
          ? ENDED
          : (dietSaveMessage(apiError, meals) ?? userMessage(apiError)),
      );
      setSaving(false);
    }
  }

  const pickingMeal = meals.find((meal) => meal.key === picking);

  return (
    <Screen>
      <AppText color="textMuted">
        Day {day} of {plan.name}. Target {plan.daily_cal_goal} kcal a day; the app adds up each meal when you save.
        Leave the day without meals to clear it.
      </AppText>

      {meals.map((meal, index) => (
        <MealEditor
          key={meal.key}
          meal={meal}
          index={index}
          errors={errors.byMeal[meal.key] ?? NO_MEAL_ERRORS}
          onChange={changeMeal}
          onAddFood={() => setPicking(meal.key)}
          onRemove={() => setMeals((now) => now.filter((other) => other.key !== meal.key))}
        />
      ))}

      {meals.length === 0 ? <AppText color="textMuted">No meals on this day yet.</AppText> : null}
      {meals.length < plan.meals_per_day ? (
        <Button
          title="Add a meal"
          variant="secondary"
          onPress={() => setMeals((now) => [...now, newMeal(nextMealType(now, plan.meals_per_day))])}
        />
      ) : (
        <AppText variant="caption" color="textMuted">
          This plan has {plan.meals_per_day} meals a day.
        </AppText>
      )}

      <FormMessage message={message} />
      <View style={{ gap: spacing.sm }}>
        <Button title="Save this day" onPress={save} loading={saving} />
        <Button title="Cancel" variant="ghost" onPress={() => router.back()} disabled={saving} />
      </View>

      {pickingMeal ? (
        <FoodPicker
          title={`Add a food to ${MEAL_TYPE_LABELS[pickingMeal.meal_type].toLowerCase()}`}
          askGrams
          busy={false}
          onPick={(food, grams) => {
            changeMeal(addFood(pickingMeal, food, grams ?? food.default_portion_g, allergenIds));
            setPicking(null);
          }}
          onClose={() => setPicking(null)}
        />
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'flex-end' },
  fill: { flex: 1 },
});
