import Ionicons from '@expo/vector-icons/Ionicons';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { toApiError, userMessage } from '@/api/errors';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { Screen } from '@/components/screen';
import { useAppTheme } from '@/hooks/use-app-theme';
import { MacroBar } from '@/nutrition/macro-bar';
import { SuggestionsCard } from '@/nutrition/suggestions-card';
import {
  deleteNutritionLog,
  getDailySummary,
  mealTypeLabel,
  rounded,
  type DailySummary,
  type NutritionLog,
} from '@/nutrition/nutrition-api';
import { minTouchSize } from '@/theme/tokens';
import { addDays, formatDayAndDate, isoDate } from '@/utils/dates';

type Load = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; summary: DailySummary };

/** "Today", "Yesterday" or "Thu, 12 Nov" */
function dayTitle(date: string, today: string): string {
  if (date === today) return 'Today';
  if (date === addDays(today, -1)) return 'Yesterday';
  return formatDayAndDate(date);
}

function DayButton({
  icon,
  label,
  disabled,
  onPress,
}: {
  icon: 'chevron-back' | 'chevron-forward';
  label: string;
  disabled: boolean;
  onPress: () => void;
}) {
  const { colors } = useAppTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      hitSlop={8}
      style={({ pressed }) => [styles.dayButton, { opacity: disabled ? 0.3 : pressed ? 0.6 : 1 }]}>
      <Ionicons name={icon} size={24} color={colors.primary} />
    </Pressable>
  );
}

function hungerText(log: NutritionLog): string | null {
  const { hunger_level_before: before, hunger_level_after: after } = log;
  if (before === null && after === null) return null;
  return `Hunger ${before ?? '–'} before · ${after ?? '–'} after`;
}

function LogCard({ log, onDelete }: { log: NutritionLog; onDelete: () => void }) {
  const { spacing } = useAppTheme();
  const hunger = hungerText(log);
  const source =
    log.meal_photo_url || log.ai_confidence != null ? 'Scanned' : log.planned_meal_id ? 'From your plan' : null;
  return (
    <Card>
      <View style={[styles.row, { gap: spacing.sm }]}>
        <AppText variant="bodyStrong" style={styles.fill}>
          {mealTypeLabel(log.meal_type)}
        </AppText>
        <AppText variant="bodyStrong" color="kcal">
          {Math.round(log.actual_cals)} kcal
        </AppText>
      </View>
      {source ? (
        <AppText variant="caption" color="textMuted">
          {source}
        </AppText>
      ) : null}
      <AppText color="textMuted">
        {[
          ...log.items.map((item) => `${item.name} ${rounded(item.grams)} g`),
          // One-off products (FR-P14): grams are optional, the values are the eaten amount
          ...log.custom_items.map(
            (item) => `${item.name}${item.grams === null ? '' : ` ${rounded(item.grams)} g`} (one-off)`,
          ),
        ].join(' · ')}
      </AppText>
      <AppText variant="caption" color="textMuted">
        Protein {rounded(log.actual_protein)} g · fat {rounded(log.actual_fat)} g · carbs {rounded(log.actual_carbs)} g
      </AppText>
      {hunger ? (
        <AppText variant="caption" color="textMuted">
          {hunger}
        </AppText>
      ) : null}
      <Button title={`Delete ${mealTypeLabel(log.meal_type).toLowerCase()}`} variant="ghost" onPress={onDelete} />
    </Card>
  );
}

// Food log (M-14, FR-A3): the meals of a day and its totals against the diet plan targets
export default function FoodLogScreen() {
  const { spacing } = useAppTheme();
  const params = useLocalSearchParams<{ date?: string }>();
  const today = isoDate();
  const [date, setDate] = useState(params.date && params.date <= today ? params.date : today);
  const [load, setLoad] = useState<Load>({ status: 'loading' });
  const [deleting, setDeleting] = useState<NutritionLog | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const fetchDay = useCallback(async (day: string) => {
    try {
      setLoad({ status: 'ready', summary: await getDailySummary(day) });
    } catch (error) {
      setLoad({ status: 'error', message: userMessage(toApiError(error)) });
    }
  }, []);

  // Loads again when the screen comes back from "Log a meal"
  useFocusEffect(
    useCallback(() => {
      fetchDay(date);
    }, [fetchDay, date]),
  );

  function go(days: number) {
    setMessage(null);
    setLoad({ status: 'loading' });
    setDate((current) => addDays(current, days));
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await deleteNutritionLog(deleting.id);
      setMessage(`The ${mealTypeLabel(deleting.meal_type).toLowerCase()} was deleted.`);
    } catch (error) {
      const apiError = toApiError(error);
      // 404: it was already deleted, for example on another phone
      setMessage(apiError.status === 404 ? 'This meal was already deleted.' : userMessage(apiError));
    } finally {
      setBusy(false);
      setDeleting(null);
      fetchDay(date);
    }
  }

  return (
    <Screen>
      <View style={[styles.row, { gap: spacing.sm }]}>
        <DayButton icon="chevron-back" label="Previous day" disabled={false} onPress={() => go(-1)} />
        <AppText variant="title" style={[styles.fill, styles.center]} accessibilityRole="header">
          {dayTitle(date, today)}
        </AppText>
        <DayButton icon="chevron-forward" label="Next day" disabled={date >= today} onPress={() => go(1)} />
      </View>

      <Button title="Log a meal" onPress={() => router.push({ pathname: '/log-meal', params: { date } })} />
      <FormMessage message={message} tone="info" />

      {load.status === 'loading' ? <ActivityIndicator accessibilityLabel="Loading the food log" /> : null}
      {load.status === 'error' ? (
        <>
          <FormMessage message={load.message} />
          <Button title="Try again" variant="secondary" onPress={() => fetchDay(date)} />
        </>
      ) : null}

      {load.status === 'ready' ? <DayTotals summary={load.summary} /> : null}
      {load.status === 'ready' && date === today ? (
        <SuggestionsCard
          summary={load.summary}
          onLogged={(name) => {
            setMessage(`${name} was added to today's log.`);
            fetchDay(date);
          }}
        />
      ) : null}

      {load.status === 'ready' && load.summary.logs.length === 0 ? (
        <AppText color="textMuted">No meals logged on this day yet.</AppText>
      ) : null}
      {load.status === 'ready'
        ? load.summary.logs.map((log) => <LogCard key={log.id} log={log} onDelete={() => setDeleting(log)} />)
        : null}

      <Dialog
        visible={deleting !== null}
        title="Delete this meal?"
        onClose={() => !busy && setDeleting(null)}
        footer={
          <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
            <Button title="Delete" variant="danger" onPress={confirmDelete} loading={busy} />
            <Button title="Keep it" variant="ghost" onPress={() => setDeleting(null)} disabled={busy} />
          </View>
        }>
        <AppText>
          {deleting
            ? `${mealTypeLabel(deleting.meal_type)}, ${Math.round(deleting.actual_cals)} kcal. It no longer counts towards the day's totals.`
            : ''}
        </AppText>
      </Dialog>
    </Screen>
  );
}

function DayTotals({ summary }: { summary: DailySummary }) {
  const { spacing } = useAppTheme();
  const { totals, targets } = summary;
  const hunger = [
    summary.avg_hunger_before != null ? `before ${summary.avg_hunger_before}` : null,
    summary.avg_hunger_after != null ? `after ${summary.avg_hunger_after}` : null,
  ].filter(Boolean);
  return (
    <Card style={{ gap: spacing.md }}>
      <AppText variant="title">Totals</AppText>
      {!targets ? (
        <AppText variant="caption" color="textMuted">
          Accept a diet plan to compare the day with your targets.
        </AppText>
      ) : null}
      <MacroBar label="Calories" eaten={totals.kcal} target={targets?.kcal ?? null} unit="kcal" color="kcal" />
      <MacroBar label="Protein" eaten={totals.protein} target={targets?.protein ?? null} unit="g" color="protein" />
      <MacroBar label="Carbs" eaten={totals.carbs} target={targets?.carbs ?? null} unit="g" color="carbs" />
      <MacroBar label="Fat" eaten={totals.fat} target={targets?.fat ?? null} unit="g" color="fat" />
      {hunger.length > 0 ? (
        <AppText variant="caption" color="textMuted">
          Average hunger: {hunger.join(', ')}
        </AppText>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center' },
  fill: { flex: 1 },
  center: { textAlign: 'center' },
  dayButton: { minWidth: minTouchSize, minHeight: minTouchSize, alignItems: 'center', justifyContent: 'center' },
});
