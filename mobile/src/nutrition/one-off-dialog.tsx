import { useState } from 'react';
import { View } from 'react-native';

import { toApiError, userMessage } from '@/api/errors';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { MultiOptionGroup } from '@/components/option-group';
import { TextField } from '@/components/text-field';
import type { FoodItem } from '@/diet/diet-api';
import {
  checkOneOff,
  createOwnFood,
  EMPTY_ONE_OFF,
  FOOD_NAME_MAX,
  oneOffToForm,
  ownFoodSaveError,
  type OneOffErrors,
  type OneOffForm,
  type OneOffItem,
} from '@/foods/own-food';
import { useAppTheme } from '@/hooks/use-app-theme';

type OneOffDialogProps = {
  /** The one-off item being changed; absent for a new one */
  item?: OneOffItem;
  /** A one-off item to log as entered (FR-P14) */
  onAdd: (item: OneOffItem) => void;
  /** "Save for later": the own food is created, and is logged as a normal food item (api-rules.md Own foods) */
  onSavedAsFood: (food: FoodItem, grams: number) => void;
  onRemove?: () => void;
  onClose: () => void;
};

/** A product that is not in the database, with the values of the amount eaten (algorithms.md 13.5) */
export function OneOffDialog({ item, onAdd, onSavedAsFood, onRemove, onClose }: OneOffDialogProps) {
  const { spacing } = useAppTheme();
  const [form, setForm] = useState<OneOffForm>(item ? oneOffToForm(item) : EMPTY_ONE_OFF);
  const [saveAsFood, setSaveAsFood] = useState(false);
  const [errors, setErrors] = useState<OneOffErrors>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function set(key: keyof OneOffForm, value: string) {
    setForm((now) => ({ ...now, [key]: value }));
    setErrors((now) => ({ ...now, [key]: undefined, food: undefined }));
  }

  async function add() {
    setMessage(null);
    const checked = checkOneOff(form, saveAsFood);
    if ('errors' in checked) {
      setErrors(checked.errors);
      return;
    }
    if (!checked.food) {
      onAdd(item ? { ...checked.item, key: item.key } : checked.item);
      return;
    }
    setBusy(true);
    try {
      const food = await createOwnFood(checked.food);
      onSavedAsFood(food, checked.item.grams!);
    } catch (error) {
      const apiError = toApiError(error);
      const known = ownFoodSaveError(apiError);
      if (known?.field === 'name') setErrors({ name: known.message });
      else setMessage(known?.message ?? userMessage(apiError));
      setBusy(false);
    }
  }

  const field = (key: 'kcal' | 'protein' | 'fat' | 'carbs', label: string, unit: string) => (
    <TextField
      label={label}
      unit={unit}
      value={form[key]}
      onChangeText={(value) => set(key, value)}
      error={errors[key]}
      keyboardType="decimal-pad"
    />
  );

  return (
    <Dialog
      visible
      title={item ? item.name : 'Add a one-off product'}
      onClose={onClose}
      footer={
        <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
          <Button
            title={saveAsFood ? 'Save and add' : item ? 'Save product' : 'Add product'}
            onPress={add}
            loading={busy}
          />
          {onRemove ? <Button title="Remove from meal" variant="danger" onPress={onRemove} disabled={busy} /> : null}
          <Button title="Cancel" variant="ghost" onPress={onClose} disabled={busy} />
        </View>
      }>
      <AppText variant="caption" color="textMuted">
        For something not in the food database. Enter the values of the amount you ate, for example from the label.
      </AppText>
      <TextField
        label="Product name"
        value={form.name}
        onChangeText={(value) => set('name', value)}
        error={errors.name}
        maxLength={FOOD_NAME_MAX}
        placeholder="For example: Chocolate bar"
      />
      <TextField
        label={saveAsFood ? 'Grams you ate' : 'Grams you ate (optional)'}
        unit="g"
        value={form.grams}
        onChangeText={(value) => set('grams', value)}
        error={errors.grams}
        keyboardType="decimal-pad"
      />
      {field('kcal', 'Calories', 'kcal')}
      {field('protein', 'Protein', 'g')}
      {field('fat', 'Fat', 'g')}
      {field('carbs', 'Carbs', 'g')}
      {!item ? (
        <MultiOptionGroup
          label="Later"
          options={[{ value: 'save', label: 'Save as my food', hint: 'Find it next time in the food search' }]}
          values={saveAsFood ? ['save'] : []}
          onChange={(values) => {
            setSaveAsFood(values.includes('save'));
            setErrors({});
          }}
        />
      ) : null}
      <FormMessage message={errors.food ?? message} />
    </Dialog>
  );
}
