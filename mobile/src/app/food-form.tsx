import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';

import { fieldErrors, toApiError, userMessage } from '@/api/errors';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { MultiOptionGroup, OptionGroup } from '@/components/option-group';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';
import { getFood, type FoodItem } from '@/diet/diet-api';
import {
  checkOwnFood,
  createOwnFood,
  deleteOwnFood,
  EMPTY_FOOD_FORM,
  FOOD_NAME_MAX,
  foodToForm,
  getAllergens,
  ownFoodSaveError,
  updateOwnFood,
  valuesPer100,
  type Allergen,
  type OwnFoodErrors,
  type OwnFoodField,
  type OwnFoodForm,
} from '@/foods/own-food';
import { useAppTheme } from '@/hooks/use-app-theme';
import { parseNumber } from '@/profile/validation';

type Load =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; allergens: Allergen[]; food: FoodItem | null };

const BASIS_OPTIONS = [
  { value: 'per100' as const, label: 'Per 100 g' },
  { value: 'serving' as const, label: 'Per serving' },
];

type Diet = 'vegetarian' | 'vegan';
const DIET_OPTIONS: { value: Diet; label: string }[] = [
  { value: 'vegetarian', label: 'Vegetarian' },
  { value: 'vegan', label: 'Vegan' },
];

/** Server field names of a 422 as the form's fields */
const FIELD_OF: Record<string, OwnFoodField> = {
  name: 'name',
  serving_g: 'serving',
  cals_per_100g: 'kcal',
  protein_per_100g: 'protein',
  fat_per_100g: 'fat',
  carbs_per_100g: 'carbs',
};

async function fetchForm(foodId: number | null): Promise<Load> {
  try {
    const [allergens, food] = await Promise.all([
      getAllergens(),
      foodId === null ? Promise.resolve(null) : getFood(foodId),
    ]);
    if (foodId !== null && (!food || !food.is_custom)) {
      return { status: 'error', message: 'Only your own foods can be changed.' };
    }
    return { status: 'ready', allergens, food };
  } catch (error) {
    return { status: 'error', message: userMessage(toApiError(error)) };
  }
}

// Own food (M-27, FR-P13): the values from a label, per 100 g or per serving (converted as algorithms.md 13.4)
export default function FoodFormScreen() {
  const { spacing } = useAppTheme();
  const { id } = useLocalSearchParams<{ id?: string }>();
  const foodId = id ? Number(id) : null;
  const [load, setLoad] = useState<Load>({ status: 'loading' });
  const [form, setForm] = useState<OwnFoodForm>(EMPTY_FOOD_FORM);
  const [errors, setErrors] = useState<OwnFoodErrors>({});
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    let current = true;
    fetchForm(foodId).then((next) => {
      if (!current) return;
      setLoad(next);
      if (next.status === 'ready' && next.food) setForm(foodToForm(next.food));
    });
    return () => {
      current = false;
    };
  }, [foodId]);

  function set(changes: Partial<OwnFoodForm>, fields: OwnFoodField[]) {
    setForm((now) => ({ ...now, ...changes }));
    setErrors((now) => {
      const next = { ...now };
      for (const field of [...fields, 'macros' as const]) delete next[field];
      return next;
    });
  }

  async function save() {
    setMessage(null);
    const checked = checkOwnFood(form);
    if ('errors' in checked) {
      setErrors(checked.errors);
      setMessage('Check the marked fields.');
      return;
    }
    setSaving(true);
    try {
      if (foodId === null) await createOwnFood(checked.input);
      else await updateOwnFood(foodId, checked.input);
      router.back();
    } catch (error) {
      const apiError = toApiError(error);
      const known = ownFoodSaveError(apiError);
      const byField: OwnFoodErrors = {};
      for (const [field, text] of Object.entries(fieldErrors(apiError))) {
        if (FIELD_OF[field]) byField[FIELD_OF[field]] = text;
      }
      if (known?.field) {
        setErrors({ [known.field]: known.message });
      } else if (known) {
        setMessage(known.message);
      } else if (Object.keys(byField).length > 0) {
        setErrors(byField);
        setMessage('Check the marked fields.');
      } else {
        setMessage(userMessage(apiError));
      }
      setSaving(false);
    }
  }

  async function confirmDelete() {
    setSaving(true);
    try {
      await deleteOwnFood(foodId!);
      router.back();
    } catch (error) {
      const apiError = toApiError(error);
      setDeleting(false);
      setMessage(ownFoodSaveError(apiError)?.message ?? userMessage(apiError));
      setSaving(false);
    }
  }

  if (load.status === 'loading') {
    return (
      <Screen>
        <ActivityIndicator accessibilityLabel="Loading the form" />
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

  const perServing = form.basis === 'serving';
  const unit = perServing ? 'per serving' : 'per 100 g';
  const serving = parseNumber(form.serving);
  const preview = perServing && serving ? valuesPer100(form, serving) : null;
  const diets: Diet[] = [
    ...(form.vegetarian ? ['vegetarian' as const] : []),
    ...(form.vegan ? ['vegan' as const] : []),
  ];

  return (
    <Screen>
      <AppText color="textMuted">
        Add a product from its label, for example a protein bar. It is listed with the food database, only for you, and
        you can log it or put it in your own diet plan.
      </AppText>

      <Card style={{ gap: spacing.md }}>
        <TextField
          label="Name"
          value={form.name}
          onChangeText={(name) => set({ name }, ['name'])}
          error={errors.name}
          maxLength={FOOD_NAME_MAX}
          placeholder="For example: Protein bar, chocolate"
        />
        <OptionGroup
          label="The label gives values"
          options={BASIS_OPTIONS}
          value={form.basis}
          onChange={(basis) => set({ basis }, ['serving', 'kcal', 'protein', 'fat', 'carbs'])}
        />
        <TextField
          label={perServing ? 'Serving size' : 'Usual portion (optional)'}
          unit="g"
          value={form.serving}
          onChangeText={(value) => set({ serving: value }, ['serving'])}
          error={errors.serving}
          keyboardType="decimal-pad"
          helper={perServing ? undefined : 'Left empty, 100 g is used when you add it.'}
        />
      </Card>

      <Card style={{ gap: spacing.md }}>
        <AppText variant="title">Nutrition {unit}</AppText>
        <TextField
          label={`Calories ${unit}`}
          unit="kcal"
          value={form.kcal}
          onChangeText={(value) => set({ kcal: value }, ['kcal'])}
          error={errors.kcal}
          keyboardType="decimal-pad"
        />
        <TextField
          label={`Protein ${unit}`}
          unit="g"
          value={form.protein}
          onChangeText={(value) => set({ protein: value }, ['protein'])}
          error={errors.protein}
          keyboardType="decimal-pad"
        />
        <TextField
          label={`Fat ${unit}`}
          unit="g"
          value={form.fat}
          onChangeText={(value) => set({ fat: value }, ['fat'])}
          error={errors.fat}
          keyboardType="decimal-pad"
        />
        <TextField
          label={`Carbs ${unit}`}
          unit="g"
          value={form.carbs}
          onChangeText={(value) => set({ carbs: value }, ['carbs'])}
          error={errors.carbs}
          keyboardType="decimal-pad"
        />
        {errors.macros ? <FormMessage message={errors.macros} /> : null}
        {preview && 'values' in preview ? (
          <AppText variant="caption" color="textMuted" accessibilityLiveRegion="polite">
            Saved per 100 g: {preview.values.kcal} kcal · protein {preview.values.protein} g · fat {preview.values.fat}{' '}
            g · carbs {preview.values.carbs} g
          </AppText>
        ) : null}
      </Card>

      <Card style={{ gap: spacing.md }}>
        <MultiOptionGroup
          label="Suitable for (optional)"
          options={DIET_OPTIONS}
          values={diets}
          onChange={(values) => {
            // Vegan implies vegetarian (13.4): choosing vegan adds vegetarian, leaving vegetarian drops vegan
            const vegan = values.includes('vegan');
            const vegetarian = values.includes('vegetarian');
            if (vegan && !form.vegan) set({ vegetarian: true, vegan: true }, ['vegan']);
            else if (!vegetarian && form.vegetarian) set({ vegetarian: false, vegan: false }, ['vegan']);
            else set({ vegetarian, vegan }, ['vegan']);
          }}
          error={errors.vegan}
        />
        {load.allergens.length > 0 ? (
          <MultiOptionGroup
            label="Contains allergens (optional)"
            options={load.allergens.map((allergen) => ({ value: allergen.id, label: allergen.name }))}
            values={form.allergen_ids}
            onChange={(allergen_ids) => set({ allergen_ids }, [])}
          />
        ) : null}
        <AppText variant="caption" color="textMuted">
          Your allergens are marked when this food is in a plan.
        </AppText>
      </Card>

      <FormMessage message={message} />
      <Button title={foodId === null ? 'Add food' : 'Save changes'} onPress={save} loading={saving && !deleting} />
      {foodId !== null ? (
        <Button title="Delete food" variant="ghost" onPress={() => setDeleting(true)} disabled={saving} />
      ) : null}

      <Dialog
        visible={deleting}
        title={`Delete ${load.food?.name ?? 'this food'}?`}
        onClose={() => !saving && setDeleting(false)}
        footer={
          <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
            <Button title="Delete" variant="danger" onPress={confirmDelete} loading={saving} />
            <Button title="Keep it" variant="ghost" onPress={() => setDeleting(false)} disabled={saving} />
          </View>
        }>
        <AppText>Your logs and plan meals with it keep its name and values.</AppText>
      </Dialog>
    </Screen>
  );
}
