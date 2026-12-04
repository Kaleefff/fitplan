import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';

import { fieldErrors, toApiError, userMessage, type ApiError } from '@/api/errors';
import { useSession } from '@/auth/session';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';
import { WarningNote } from '@/components/warning-note';
import { createOwnDietPlan, getDietPlan, getDraftDietPlan, updateDietPlan, type DietPlan } from '@/diet/diet-api';
import { DIET_TYPE_OPTIONS, MEAL_OPTIONS } from '@/diet/diet-form';
import {
  checkTargets,
  dietSaveMessage,
  macroKcal,
  newTargetsForm,
  PLAN_NAME_MAX,
  recommendedMinimum,
  targetsFormOf,
  toCreateRequest,
  toPatch,
  type TargetsErrors,
  type TargetsField,
  type TargetsForm,
} from '@/diet/own-diet';
import { useAppTheme } from '@/hooks/use-app-theme';
import { useNutritionTargets, type TargetsState } from '@/hooks/use-nutrition-targets';
import { GOAL_OPTIONS, labelOf } from '@/profile/options';
import { parseNumber } from '@/profile/validation';

type Load =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; plan: DietPlan | null; draftSource: DietPlan['source'] | null };

/** Server field names of a 422 as the form's fields */
const FIELD_OF: Record<string, TargetsField> = {
  name: 'name',
  daily_cal_goal: 'kcal',
  protein_goal: 'protein',
  fat_goal: 'fat',
  carbs_goal: 'carbs',
};

const ENDED = 'This plan has ended, so it can no longer be changed.';

/** The plan's targets, or for a new plan the app's target for the profile; null while the target loads */
function startForm(plan: DietPlan | null, targets: TargetsState): TargetsForm | null {
  if (plan) return targetsFormOf(plan);
  if (targets.status === 'loading') return null;
  return newTargetsForm(targets.status === 'ready' ? targets.targets.target_kcal : null);
}

// Own targets (M-26, FR-P12, P16): a new diet plan from own calories and macros, or the targets of a plan
export default function DietTargetsScreen() {
  const { planId } = useLocalSearchParams<{ planId?: string }>();
  const editId = planId ? Number(planId) : null;
  const { spacing } = useAppTheme();
  const { profile } = useSession();
  const { state: targets } = useNutritionTargets(profile?.profile_update);
  const [load, setLoad] = useState<Load>({ status: 'loading' });
  /** null until the user changes something: the form then starts from the plan or the app's target */
  const [edited, setForm] = useState<TargetsForm | null>(null);
  const [errors, setErrors] = useState<TargetsErrors>({});
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    let current = true;
    const request = editId
      ? getDietPlan(editId).then((plan) => ({ plan, draftSource: null }))
      : getDraftDietPlan().then((draft) => ({ plan: null, draftSource: draft?.source ?? null }));
    request
      .then((found) => {
        if (!current) return;
        if (editId && (!found.plan || found.plan.status === 'archived')) {
          setLoad({ status: 'error', message: ENDED });
          return;
        }
        setLoad({ status: 'ready', ...found });
      })
      .catch((error) => current && setLoad({ status: 'error', message: userMessage(toApiError(error)) }));
    return () => {
      current = false;
    };
  }, [editId]);

  if (load.status === 'error') {
    return (
      <Screen>
        <FormMessage message={load.message} />
        <Button title="Back" variant="secondary" onPress={() => router.back()} />
      </Screen>
    );
  }
  // A new plan starts at the app's target for the profile
  const form = edited ?? (load.status === 'ready' ? startForm(load.plan, targets) : null);
  if (load.status === 'loading' || !form) {
    return (
      <Screen>
        <ActivityIndicator accessibilityLabel="Loading your targets" />
      </Screen>
    );
  }

  const plan = load.plan;
  const kcal = parseNumber(form.kcal);
  const minimum = recommendedMinimum(profile?.sex);
  const own = form.macros === 'own';
  const protein = parseNumber(form.protein);
  const fat = parseNumber(form.fat);
  const carbs = parseNumber(form.carbs);
  const macrosKcal =
    own && protein !== null && fat !== null && carbs !== null ? Math.round(macroKcal(protein, fat, carbs)) : null;

  function change(changes: Partial<TargetsForm>, fields: TargetsField[]) {
    setForm((now) => ({ ...(now ?? form!), ...changes }));
    setErrors((now) => {
      const next = { ...now };
      for (const field of [...fields, 'macros' as const]) delete next[field];
      return next;
    });
  }

  function showError(error: ApiError) {
    if (error.status === 409 || error.status === 404) {
      setMessage(ENDED);
      return;
    }
    const byField: TargetsErrors = {};
    for (const [field, text] of Object.entries(fieldErrors(error))) {
      const name = FIELD_OF[field];
      if (name) byField[name] = text;
    }
    setErrors(byField);
    setMessage(
      dietSaveMessage(error) ?? (Object.keys(byField).length > 0 ? 'Check the marked fields.' : userMessage(error)),
    );
  }

  async function save(confirmed = false) {
    const found = checkTargets(form!, Boolean(plan));
    setErrors(found);
    if (Object.keys(found).length > 0) {
      setMessage('Check the marked fields.');
      return;
    }
    setMessage(null);
    if (!plan && load.status === 'ready' && load.draftSource === 'custom' && !confirmed) {
      setConfirming(true);
      return;
    }
    setConfirming(false);
    setSaving(true);
    try {
      if (plan) {
        const patch = toPatch(plan, form!, profile?.goal ?? null);
        if (Object.keys(patch).length > 0) await updateDietPlan(plan.id, patch);
      } else {
        await createOwnDietPlan(toCreateRequest(form!));
      }
      router.back();
    } catch (error) {
      showError(toApiError(error));
      setSaving(false);
    }
  }

  return (
    <Screen>
      <AppText color="textMuted">
        {plan
          ? 'Change the name or the daily targets. The meals stay as they are.'
          : 'Set your own daily calories and, if you like, protein, fat and carbs. The plan is saved as a draft without meals: add your own meals to its days, then accept it on the Diet tab.'}
      </AppText>

      <Card style={{ gap: spacing.md }}>
        <TextField
          label={plan ? 'Plan name' : 'Plan name (optional)'}
          value={form.name}
          onChangeText={(name) => change({ name }, ['name'])}
          error={errors.name}
          placeholder={kcal !== null ? `Custom diet, ${kcal} kcal` : undefined}
          maxLength={PLAN_NAME_MAX}
        />
      </Card>

      <Card style={{ gap: spacing.md }}>
        <AppText variant="title">Daily targets</AppText>
        <TextField
          label="Calories a day"
          unit="kcal"
          value={form.kcal}
          onChangeText={(value) => change({ kcal: value }, ['kcal'])}
          error={errors.kcal}
          keyboardType="number-pad"
          helper={
            targets.status === 'ready'
              ? `Your energy need (TDEE) is ${targets.targets.tdee} kcal; the app's target for you is ${targets.targets.target_kcal} kcal.`
              : undefined
          }
        />
        {kcal !== null && kcal >= 1000 && kcal < minimum ? (
          <WarningNote
            text={`This is below the recommended minimum of ${minimum} kcal a day. You can still save it.`}
          />
        ) : null}
        <OptionGroup
          label="Protein, fat and carbs"
          options={[
            { value: 'auto' as const, label: 'Let the app split them' },
            { value: 'own' as const, label: 'Set them myself' },
          ]}
          value={form.macros}
          onChange={(macros) => change({ macros }, ['protein', 'fat', 'carbs'])}
        />
        {own ? (
          <View style={{ gap: spacing.sm }}>
            <TextField
              label="Protein"
              unit="g"
              value={form.protein}
              onChangeText={(value) => change({ protein: value }, ['protein'])}
              error={errors.protein}
              keyboardType="decimal-pad"
            />
            <TextField
              label="Fat"
              unit="g"
              value={form.fat}
              onChangeText={(value) => change({ fat: value }, ['fat'])}
              error={errors.fat}
              keyboardType="decimal-pad"
            />
            <TextField
              label="Carbs"
              unit="g"
              value={form.carbs}
              onChangeText={(value) => change({ carbs: value }, ['carbs'])}
              error={errors.carbs}
              keyboardType="decimal-pad"
            />
            {macrosKcal !== null ? (
              <AppText variant="caption" color="textMuted">
                These give {macrosKcal} kcal (4 per g of protein and carbs, 9 per g of fat).
              </AppText>
            ) : null}
            {errors.macros ? <FormMessage message={errors.macros} /> : null}
          </View>
        ) : (
          <AppText variant="caption" color="textMuted">
            The app splits the calories for your weight and the goal of your profile
            {profile?.goal ? ` (${labelOf(GOAL_OPTIONS, profile.goal).toLowerCase()})` : ''}, as for a generated plan.
            Change the goal in your profile.
          </AppText>
        )}
      </Card>

      {plan ? (
        <Card>
          <AppText variant="caption" color="textMuted">
            {labelOf(DIET_TYPE_OPTIONS, plan.diet_type)} · {plan.meals_per_day} meals a day. These stay as the plan was
            made.
          </AppText>
        </Card>
      ) : (
        <Card style={{ gap: spacing.md }}>
          <View style={{ gap: spacing.xs }}>
            <OptionGroup
              label="Meals per day"
              options={MEAL_OPTIONS.map(({ value, label }) => ({ value, label }))}
              value={form.meals_per_day}
              onChange={(meals_per_day) => change({ meals_per_day }, [])}
            />
            <AppText variant="caption" color="textMuted">
              {MEAL_OPTIONS.find((option) => option.value === form.meals_per_day)?.hint}
            </AppText>
          </View>
          <OptionGroup
            label="Diet type"
            options={DIET_TYPE_OPTIONS}
            value={form.diet_type}
            onChange={(diet_type) => change({ diet_type }, [])}
          />
          <AppText variant="caption" color="textMuted">
            Your own meals are not checked against the diet type or your excluded foods. Foods with your allergens are
            marked.
          </AppText>
        </Card>
      )}

      {!plan && load.draftSource ? (
        <AppText variant="caption" color="textMuted">
          Saving replaces the draft you have not accepted yet.
        </AppText>
      ) : null}
      <FormMessage message={message} />
      <Button title={plan ? 'Save changes' : 'Save as draft'} onPress={() => save()} loading={saving} />

      <Dialog
        visible={confirming}
        title="Replace your unsaved custom plan?"
        onClose={() => setConfirming(false)}
        footer={
          <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
            <Button title="Replace it" variant="danger" onPress={() => save(true)} />
            <Button title="Keep it" variant="ghost" onPress={() => setConfirming(false)} />
          </View>
        }>
        <AppText>You have a custom diet plan that is not accepted yet. Saving this one replaces it.</AppText>
      </Dialog>
    </Screen>
  );
}
