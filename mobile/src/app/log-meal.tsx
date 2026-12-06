import Ionicons from '@expo/vector-icons/Ionicons';
import { randomUUID } from 'expo-crypto';
import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { toApiError, userMessage } from '@/api/errors';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';
import { getActiveDietPlan, type Meal } from '@/diet/diet-api';
import { ONE_OFF_MAX, toCustomItemInput, type OneOffItem } from '@/foods/own-food';
import { useAppTheme } from '@/hooks/use-app-theme';
import { HungerFields, type Hunger } from '@/nutrition/hunger-fields';
import { addFood, estimateKcal, itemsOfMeal, removeItem, setGrams, type DraftItem } from '@/nutrition/meal-form';
import { OneOffDialog } from '@/nutrition/one-off-dialog';
import {
  createNutritionLog,
  defaultMealType,
  getDailySummary,
  loggedMealIds,
  logErrorMessage,
  MEAL_TYPE_OPTIONS,
  mealTypeLabel,
  plannedMealsOn,
  rounded,
  type MealType,
} from '@/nutrition/nutrition-api';
import { FoodPicker } from '@/scanner/food-picker';
import { checkGrams, parseGrams } from '@/scanner/review-form';
import { minTouchSize } from '@/theme/tokens';
import { formatDayAndDate, isoDate } from '@/utils/dates';

type Planned =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; meals: Meal[]; logged: Set<number> };

function PlannedMealRow({
  meal,
  selected,
  logged,
  onPress,
}: {
  meal: Meal;
  selected: boolean;
  logged: boolean;
  onPress: () => void;
}) {
  const { colors, radius, spacing } = useAppTheme();
  const foods = meal.items.map((item) => item.name).join(', ');
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{ selected }}
      accessibilityLabel={`${mealTypeLabel(meal.meal_type)} at ${meal.planned_time.slice(0, 5)}, ${meal.planned_cals} kcal${logged ? ', already logged' : ''}: ${foods}`}
      onPress={onPress}
      style={({ pressed }) => [
        styles.planned,
        {
          borderColor: selected ? colors.primary : colors.border,
          borderWidth: selected ? 2 : 1,
          borderRadius: radius.md,
          padding: spacing.md,
          gap: spacing.xs,
          opacity: pressed ? 0.7 : 1,
        },
      ]}>
      <View style={[styles.row, { gap: spacing.sm }]}>
        <AppText variant="bodyStrong" style={styles.fill}>
          {mealTypeLabel(meal.meal_type)} · {meal.planned_time.slice(0, 5)}
        </AppText>
        <AppText color="kcal">{meal.planned_cals} kcal</AppText>
      </View>
      <AppText variant="caption" color="textMuted">
        {foods}
      </AppText>
      {logged ? (
        <View style={[styles.row, { gap: spacing.xs }]}>
          <Ionicons name="checkmark-circle-outline" size={16} color={colors.success} />
          <AppText variant="caption" color="textMuted">
            Already logged
          </AppText>
        </View>
      ) : null}
    </Pressable>
  );
}

function ItemRow({ item, onPress }: { item: DraftItem; onPress: () => void }) {
  const { colors, spacing } = useAppTheme();
  const kcal = item.kcalPer100g === null ? null : Math.round((item.kcalPer100g * item.grams) / 100);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${item.name}, ${rounded(item.grams)} grams${kcal === null ? '' : `, about ${kcal} kcal`}`}
      accessibilityHint="Change the grams or remove the food"
      onPress={onPress}
      style={({ pressed }) => [
        styles.item,
        { gap: spacing.sm, borderColor: colors.border, opacity: pressed ? 0.7 : 1 },
      ]}>
      <AppText style={styles.fill}>{item.name}</AppText>
      <AppText color="textMuted">{rounded(item.grams)} g</AppText>
      <Ionicons name="create-outline" size={20} color={colors.primary} />
    </Pressable>
  );
}

function GramsDialog({
  item,
  onSave,
  onRemove,
  onClose,
}: {
  item: DraftItem;
  onSave: (grams: number) => void;
  onRemove: () => void;
  onClose: () => void;
}) {
  const { spacing } = useAppTheme();
  const [text, setText] = useState(rounded(item.grams));
  const [error, setError] = useState<string | undefined>(undefined);
  function save() {
    const problem = checkGrams(text);
    setError(problem ?? undefined);
    if (!problem) onSave(parseGrams(text));
  }
  return (
    <Dialog
      visible
      title={item.name}
      onClose={onClose}
      footer={
        <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
          <Button title="Save grams" onPress={save} />
          <Button title="Remove from meal" variant="danger" onPress={onRemove} />
          <Button title="Cancel" variant="ghost" onPress={onClose} />
        </View>
      }>
      <TextField
        label="Grams"
        unit="g"
        value={text}
        onChangeText={(value) => {
          setText(value);
          setError(undefined);
        }}
        error={error}
        keyboardType="decimal-pad"
      />
    </Dialog>
  );
}

function OneOffRow({ item, onPress }: { item: OneOffItem; onPress: () => void }) {
  const { colors, spacing } = useAppTheme();
  const grams = item.grams == null ? '' : `, ${rounded(item.grams)} grams`;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${item.name}, one-off${grams}, ${Math.round(item.kcal)} kcal`}
      accessibilityHint="Change or remove the product"
      onPress={onPress}
      style={({ pressed }) => [
        styles.item,
        { gap: spacing.sm, borderColor: colors.border, opacity: pressed ? 0.7 : 1 },
      ]}>
      <View style={styles.fill}>
        <AppText>{item.name}</AppText>
        <AppText variant="caption" color="textMuted">
          One-off{item.grams == null ? '' : ` · ${rounded(item.grams)} g`}
        </AppText>
      </View>
      <AppText color="textMuted">{Math.round(item.kcal)} kcal</AppText>
      <Ionicons name="create-outline" size={20} color={colors.primary} />
    </Pressable>
  );
}

/** Planned meals of the day and which of them are logged already */
async function fetchPlanned(date: string): Promise<Planned> {
  try {
    const [plan, summary] = await Promise.all([getActiveDietPlan(), getDailySummary(date)]);
    return { status: 'ready', meals: plan ? plannedMealsOn(plan, date) : [], logged: loggedMealIds(summary) };
  } catch (error) {
    return { status: 'error', message: userMessage(toApiError(error)) };
  }
}

// Log a meal by hand (M-14, FR-A3): a planned meal, foods from the database and one-off products (M-27, FR-P14),
// with hunger levels
export default function LogMealScreen() {
  const { spacing } = useAppTheme();
  const params = useLocalSearchParams<{ date?: string }>();
  const today = isoDate();
  const date = params.date && params.date <= today ? params.date : today;
  const [planned, setPlanned] = useState<Planned>({ status: 'loading' });
  const [mealType, setMealType] = useState<MealType>(() => defaultMealType());
  const [plannedMealId, setPlannedMealId] = useState<number | null>(null);
  const [items, setItems] = useState<DraftItem[]>([]);
  const [oneOffs, setOneOffs] = useState<OneOffItem[]>([]);
  /** The one-off product being added ('new') or changed (its key) */
  const [oneOff, setOneOff] = useState<string | null>(null);
  const [hunger, setHunger] = useState<Hunger>({ before: null, after: null });
  const [editing, setEditing] = useState<number | 'add' | null>(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // One id per meal being logged: a retry after a lost answer returns the first log (api-rules.md Logs)
  const [clientUuid] = useState(() => randomUUID());

  useEffect(() => {
    let current = true;
    fetchPlanned(date).then((next) => current && setPlanned(next));
    return () => {
      current = false;
    };
  }, [date]);

  function retryPlanned() {
    setPlanned({ status: 'loading' });
    fetchPlanned(date).then(setPlanned);
  }

  function choosePlanned(meal: Meal) {
    setMessage(null);
    if (plannedMealId === meal.id) {
      setPlannedMealId(null);
      setItems([]);
      return;
    }
    setPlannedMealId(meal.id);
    setMealType(meal.meal_type);
    setItems(itemsOfMeal(meal));
  }

  async function save() {
    if (items.length === 0 && oneOffs.length === 0) {
      setMessage('Add at least one food or product, or pick a meal from your plan.');
      return;
    }
    setSaving(true);
    setMessage(null);
    try {
      const names = Object.fromEntries(items.map((item) => [item.food_item_id, item.name]));
      await createNutritionLog(
        {
          client_uuid: clientUuid,
          log_date: date,
          meal_type: mealType,
          planned_meal_id: plannedMealId,
          hunger_level_before: hunger.before,
          hunger_level_after: hunger.after,
          items: items.map((item) => ({ food_item_id: item.food_item_id, grams: item.grams })),
          ...(oneOffs.length > 0 ? { custom_items: oneOffs.map(toCustomItemInput) } : {}),
        },
        names,
      );
      router.back();
    } catch (error) {
      setMessage(logErrorMessage(toApiError(error)));
      setSaving(false);
    }
  }

  const foodsKcal = estimateKcal(items);
  const kcal = foodsKcal === null ? null : foodsKcal + Math.round(oneOffs.reduce((sum, item) => sum + item.kcal, 0));
  const editedItem = typeof editing === 'number' ? items[editing] : null;
  const editedOneOff = oneOffs.find((item) => item.key === oneOff);

  return (
    <Screen>
      <AppText color="textMuted">Logging for {date === today ? 'today' : formatDayAndDate(date)}</AppText>

      <Card style={{ gap: spacing.md }}>
        <AppText variant="title">From your diet plan</AppText>
        {planned.status === 'ready' && planned.meals.length > 0 ? (
          <AppText variant="caption" color="textMuted">
            Tap a planned meal to fill in its foods. Tap it again to clear them.
          </AppText>
        ) : null}
        {planned.status === 'loading' ? <ActivityIndicator accessibilityLabel="Loading your planned meals" /> : null}
        {planned.status === 'error' ? (
          <>
            <AppText color="textMuted">{planned.message}</AppText>
            <Button title="Try again" variant="secondary" onPress={retryPlanned} />
          </>
        ) : null}
        {planned.status === 'ready' && planned.meals.length === 0 ? (
          <AppText color="textMuted">No planned meals on this day. Add the foods below.</AppText>
        ) : null}
        {planned.status === 'ready' && planned.meals.length > 0 ? (
          <View accessibilityRole="radiogroup" accessibilityLabel="Planned meals" style={{ gap: spacing.sm }}>
            {planned.meals.map((meal) => (
              <PlannedMealRow
                key={meal.id}
                meal={meal}
                selected={plannedMealId === meal.id}
                logged={planned.logged.has(meal.id)}
                onPress={() => choosePlanned(meal)}
              />
            ))}
          </View>
        ) : null}
        {planned.status === 'ready' && plannedMealId !== null && planned.logged.has(plannedMealId) ? (
          <FormMessage message="This meal is already logged for this day. Saving logs it a second time." tone="info" />
        ) : null}
      </Card>

      <Card style={{ gap: spacing.md }}>
        <OptionGroup label="Meal" options={MEAL_TYPE_OPTIONS} value={mealType} onChange={setMealType} />
        <View style={[styles.row, { gap: spacing.sm }]}>
          <AppText variant="title" style={styles.fill}>
            Foods
          </AppText>
          {kcal !== null && items.length + oneOffs.length > 0 ? (
            <AppText color="kcal">about {kcal} kcal</AppText>
          ) : null}
        </View>
        {items.length + oneOffs.length === 0 ? (
          <AppText color="textMuted">
            {planned.status === 'ready' && planned.meals.length > 0
              ? 'No foods yet. Pick a planned meal above or add a food.'
              : 'No foods yet.'}
          </AppText>
        ) : null}
        {items.map((item, index) => (
          <ItemRow key={item.food_item_id} item={item} onPress={() => setEditing(index)} />
        ))}
        {oneOffs.map((item) => (
          <OneOffRow key={item.key} item={item} onPress={() => setOneOff(item.key)} />
        ))}
        <Button title="Add a food" variant="secondary" onPress={() => setEditing('add')} />
        {oneOffs.length < ONE_OFF_MAX ? (
          <Button title="Add a one-off product" variant="ghost" onPress={() => setOneOff('new')} />
        ) : (
          <AppText variant="caption" color="textMuted">
            A meal has at most {ONE_OFF_MAX} one-off products.
          </AppText>
        )}
      </Card>

      <Card style={{ gap: spacing.md }}>
        <AppText variant="title">Hunger (optional)</AppText>
        <HungerFields value={hunger} onChange={setHunger} />
      </Card>

      <FormMessage message={notice} tone="info" />
      <FormMessage message={message} />
      <Button title="Save meal" onPress={save} loading={saving} />

      {editing === 'add' ? (
        <FoodPicker
          title="Add a food"
          askGrams
          busy={false}
          onPick={(food, grams) => {
            setItems((current) => addFood(current, food, grams ?? food.default_portion_g));
            setEditing(null);
            setMessage(null);
          }}
          onClose={() => setEditing(null)}
        />
      ) : null}
      {oneOff === 'new' || editedOneOff ? (
        <OneOffDialog
          item={editedOneOff}
          onAdd={(item) => {
            setOneOffs((current) =>
              editedOneOff ? current.map((other) => (other.key === item.key ? item : other)) : [...current, item],
            );
            setOneOff(null);
            setMessage(null);
          }}
          onSavedAsFood={(food, grams) => {
            setItems((current) => addFood(current, food, grams));
            setOneOff(null);
            setMessage(null);
            setNotice(`${food.name} is saved in your foods and added to this meal.`);
          }}
          onRemove={
            editedOneOff
              ? () => {
                  setOneOffs((current) => current.filter((other) => other.key !== editedOneOff.key));
                  setOneOff(null);
                }
              : undefined
          }
          onClose={() => setOneOff(null)}
        />
      ) : null}
      {editedItem ? (
        <GramsDialog
          item={editedItem}
          onSave={(grams) => {
            setItems((current) => setGrams(current, editing as number, grams));
            setEditing(null);
          }}
          onRemove={() => {
            setItems((current) => removeItem(current, editing as number));
            setEditing(null);
          }}
          onClose={() => setEditing(null)}
        />
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center' },
  fill: { flex: 1 },
  planned: { minHeight: minTouchSize },
  item: {
    minHeight: minTouchSize,
    flexDirection: 'row',
    alignItems: 'center',
    borderBottomWidth: StyleSheet.hairlineWidth,
  },
});
