import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { View } from 'react-native';

import { fieldErrors, toApiError, userMessage } from '@/api/errors';
import type { components } from '@/api/schema';
import { useSession } from '@/auth/session';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';
import { useAppTheme } from '@/hooks/use-app-theme';
import { GOAL_OPTIONS } from '@/profile/options';
import { DayEditor } from '@/training/day-editor';
import {
  checkDay,
  dayTitle,
  emptyDay,
  firstFreeDay,
  hasErrors,
  MAX_DAYS,
  PLAN_NAME_MAX,
  planSaveMessage,
  toPlannedSession,
  type DayErrors,
  type DayForm,
} from '@/training/day-form';
import { createOwnPlan, getDraftPlan, type TrainingPlan } from '@/training/training-api';

type Goal = components['schemas']['Goal'];

const NO_ERRORS: DayErrors = { byRow: {} };
const WEEK = [1, 2, 3, 4, 5, 6, 7];

// Training plan builder (M-25, FR-P11): an own plan from library and own exercises, saved as a draft
export default function PlanBuilderScreen() {
  const { spacing } = useAppTheme();
  const { profile } = useSession();
  const [name, setName] = useState('');
  const [goal, setGoal] = useState<Goal | null>(profile?.goal ?? null);
  const [days, setDays] = useState<DayForm[]>(() => [emptyDay(1)]);
  const [dayErrors, setDayErrors] = useState<Record<string, DayErrors>>({});
  const [fieldError, setFieldError] = useState<{ name?: string; goal?: string }>({});
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  /** The draft a save replaces; an own one is not dropped without asking (api-rules.md Own plans) */
  const [draft, setDraft] = useState<TrainingPlan['source'] | null>(null);
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    let current = true;
    getDraftPlan()
      .then((plan) => current && setDraft(plan?.source ?? null))
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, []);

  function changeDay(form: DayForm) {
    setDays((now) => now.map((day) => (day.key === form.key ? form : day)));
    setDayErrors((now) => ({ ...now, [form.key]: NO_ERRORS }));
  }

  function addDay() {
    const used = days.map((day) => day.day).filter((day): day is number => day !== null);
    setDays([...days, emptyDay(firstFreeDay(used))]);
  }

  /** Weekdays a day may take: its own and those no other day uses */
  const freeDaysOf = (form: DayForm) =>
    WEEK.filter((day) => day === form.day || !days.some((other) => other.key !== form.key && other.day === day));

  function check(): boolean {
    const found = Object.fromEntries(days.map((day) => [day.key, checkDay(day)]));
    const fields: { name?: string; goal?: string } = {};
    if (name.trim().length > PLAN_NAME_MAX) fields.name = `At most ${PLAN_NAME_MAX} characters.`;
    if (!goal) fields.goal = 'Choose a goal.';
    setDayErrors(found);
    setFieldError(fields);
    const ok = !Object.values(found).some(hasErrors) && !fields.name && !fields.goal;
    setMessage(ok ? null : 'Check the marked fields.');
    return ok;
  }

  async function save(confirmed = false) {
    if (!check()) return;
    if (draft === 'custom' && !confirmed) {
      setConfirming(true);
      return;
    }
    setConfirming(false);
    setSaving(true);
    try {
      const planName = name.trim();
      await createOwnPlan({
        ...(planName ? { plan_name: planName } : {}),
        goal: goal!,
        sessions: days.map(toPlannedSession),
      });
      router.back();
    } catch (error) {
      const apiError = toApiError(error);
      const byField = fieldErrors(apiError);
      if (byField.plan_name) setFieldError({ name: byField.plan_name });
      setMessage(
        planSaveMessage(apiError, days) ?? (byField.plan_name ? 'Check the marked fields.' : userMessage(apiError)),
      );
      setSaving(false);
    }
  }

  return (
    <Screen>
      <AppText color="textMuted">
        Choose your training days and their exercises, from the library or your own. The plan is saved as a draft: you
        review it on the Training tab and accept it like a generated one. It then adapts to your workouts the same way.
      </AppText>

      <Card style={{ gap: spacing.md }}>
        <TextField
          label="Plan name (optional)"
          value={name}
          onChangeText={(value) => {
            setName(value);
            setFieldError((now) => ({ ...now, name: undefined }));
          }}
          error={fieldError.name}
          placeholder={`Custom, ${days.length} ${days.length === 1 ? 'day' : 'days'} per week`}
          maxLength={PLAN_NAME_MAX}
        />
        <OptionGroup
          label="Goal"
          options={GOAL_OPTIONS}
          value={goal}
          onChange={(value) => {
            setGoal(value);
            setFieldError((now) => ({ ...now, goal: undefined }));
          }}
          error={fieldError.goal}
        />
        <AppText variant="caption" color="textMuted">
          Your level and equipment come from your profile. New exercises start with the sets, reps and rest of this
          goal; change them as you like.
        </AppText>
      </Card>

      {days.map((day) => (
        <DayEditor
          key={day.key}
          title={dayTitle(day)}
          form={day}
          onChange={changeDay}
          errors={dayErrors[day.key] ?? NO_ERRORS}
          freeDays={freeDaysOf(day)}
          goal={goal ?? profile?.goal ?? 'general_fitness'}
          level={profile?.experience_level ?? null}
          footer={
            days.length > 1 ? (
              <Button
                title={`Remove ${dayTitle(day)}`}
                variant="ghost"
                onPress={() => setDays((now) => now.filter((other) => other.key !== day.key))}
              />
            ) : null
          }
        />
      ))}

      {days.length < MAX_DAYS ? (
        <Button title="Add a training day" variant="secondary" onPress={addDay} />
      ) : (
        <AppText variant="caption" color="textMuted">
          A plan has at most {MAX_DAYS} training days.
        </AppText>
      )}

      {draft ? (
        <AppText variant="caption" color="textMuted">
          Saving replaces the draft you have not accepted yet.
        </AppText>
      ) : null}
      <FormMessage message={message} />
      <Button title="Save as draft" onPress={() => save()} loading={saving} />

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
        <AppText>You have a custom plan that is not accepted yet. Saving this one replaces it.</AppText>
      </Dialog>
    </Screen>
  );
}
