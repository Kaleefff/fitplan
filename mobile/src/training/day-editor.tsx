import Ionicons from '@expo/vector-icons/Ionicons';
import { useState, type ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { components } from '@/api/schema';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { OptionGroup } from '@/components/option-group';
import { TextField } from '@/components/text-field';
import { useAppTheme } from '@/hooks/use-app-theme';
import { minTouchSize } from '@/theme/tokens';
import {
  DAY_NAME_MAX,
  MAX_EXERCISES,
  moveRow,
  newRow,
  type DayErrors,
  type DayForm,
  type ExerciseRow,
  type RowErrors,
} from '@/training/day-form';
import { ExercisePicker } from '@/training/exercise-picker';
import { InjuryWarning } from '@/training/injury-warning';
import { WEEKDAYS_SHORT } from '@/utils/dates';

type Goal = components['schemas']['Goal'];
type Level = components['schemas']['DifficultyLevel'];

function IconButton({
  icon,
  label,
  disabled = false,
  onPress,
}: {
  icon: keyof typeof Ionicons.glyphMap;
  label: string;
  disabled?: boolean;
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
      style={({ pressed }) => [styles.icon, { opacity: disabled ? 0.3 : pressed ? 0.6 : 1 }]}>
      <Ionicons name={icon} size={22} color={colors.primary} />
    </Pressable>
  );
}

type RowEditorProps = {
  row: ExerciseRow;
  index: number;
  count: number;
  errors: RowErrors | undefined;
  onChange: (row: ExerciseRow) => void;
  onMove: (by: -1 | 1) => void;
  onRemove: () => void;
};

function RowEditor({ row, index, count, errors, onChange, onMove, onRemove }: RowEditorProps) {
  const { colors, spacing } = useAppTheme();
  const field = (key: 'sets' | 'reps' | 'rest' | 'weight') => (text: string) => onChange({ ...row, [key]: text });
  return (
    <View style={[styles.exercise, { gap: spacing.sm, borderColor: colors.border, paddingBottom: spacing.md }]}>
      <View style={[styles.line, { gap: spacing.xs }]}>
        <AppText variant="bodyStrong" style={styles.fill}>
          {index + 1}. {row.name}
        </AppText>
        <IconButton icon="arrow-up" label={`Move ${row.name} up`} disabled={index === 0} onPress={() => onMove(-1)} />
        <IconButton
          icon="arrow-down"
          label={`Move ${row.name} down`}
          disabled={index === count - 1}
          onPress={() => onMove(1)}
        />
        <IconButton icon="trash-outline" label={`Remove ${row.name}`} onPress={onRemove} />
      </View>
      {row.injuryWarning ? <InjuryWarning /> : null}
      <View style={[styles.line, styles.top, { gap: spacing.sm }]}>
        <View style={styles.fill}>
          <TextField
            label="Sets"
            accessibilityLabel={`Sets of ${row.name}`}
            value={row.sets}
            onChangeText={field('sets')}
            error={errors?.sets}
            keyboardType="number-pad"
          />
        </View>
        <View style={styles.fill}>
          <TextField
            label="Reps"
            accessibilityLabel={`Reps of ${row.name}`}
            value={row.reps}
            onChangeText={field('reps')}
            error={errors?.reps}
            keyboardType="number-pad"
          />
        </View>
      </View>
      <View style={[styles.line, styles.top, { gap: spacing.sm }]}>
        <View style={styles.fill}>
          <TextField
            label="Weight"
            accessibilityLabel={`Weight of ${row.name}`}
            unit="kg"
            value={row.weight}
            onChangeText={field('weight')}
            error={errors?.weight}
            helper={row.weight.trim() ? undefined : 'Optional: your first workout sets it'}
            keyboardType="decimal-pad"
          />
        </View>
        <View style={styles.fill}>
          <TextField
            label="Rest"
            accessibilityLabel={`Rest of ${row.name}`}
            unit="s"
            value={row.rest}
            onChangeText={field('rest')}
            error={errors?.rest}
            keyboardType="number-pad"
          />
        </View>
      </View>
    </View>
  );
}

type DayEditorProps = {
  /** Heading of the card, for example "Monday" */
  title?: string;
  form: DayForm;
  onChange: (form: DayForm) => void;
  errors: DayErrors;
  /** Weekdays the day may take: those no other day of the plan uses */
  freeDays: number[];
  /** Fill new exercises as the generator would (algorithms.md 4.7) */
  goal: Goal;
  level: Level | null;
  /** Shown at the bottom, for example "Remove this day" */
  footer?: ReactNode;
};

/** One training day of an own plan (FR-P11, FR-P16): weekday, name and its 1–15 exercises in order */
export function DayEditor({ title, form, onChange, errors, freeDays, goal, level, footer }: DayEditorProps) {
  const { spacing } = useAppTheme();
  const [picking, setPicking] = useState(false);
  const setRows = (rows: ExerciseRow[]) => onChange({ ...form, rows });

  return (
    <Card style={{ gap: spacing.md }}>
      {title ? (
        <AppText variant="title" accessibilityRole="header">
          {title}
        </AppText>
      ) : null}
      <OptionGroup
        label="Weekday"
        options={freeDays.map((day) => ({ value: day, label: WEEKDAYS_SHORT[day] }))}
        value={form.day}
        onChange={(day) => onChange({ ...form, day })}
        error={errors.day}
      />
      <TextField
        label="Name (optional)"
        value={form.name}
        onChangeText={(name) => onChange({ ...form, name })}
        error={errors.name}
        placeholder="For example: Upper body"
        maxLength={DAY_NAME_MAX}
      />
      <AppText variant="bodyStrong">Exercises</AppText>
      {form.rows.length === 0 ? <AppText color="textMuted">No exercises yet.</AppText> : null}
      {form.rows.map((row, index) => (
        <RowEditor
          key={row.key}
          row={row}
          index={index}
          count={form.rows.length}
          errors={errors.byRow[row.key]}
          onChange={(next) => setRows(form.rows.map((r) => (r.key === row.key ? next : r)))}
          onMove={(by) => setRows(moveRow(form.rows, index, by))}
          onRemove={() => setRows(form.rows.filter((r) => r.key !== row.key))}
        />
      ))}
      {errors.rows ? (
        <AppText variant="caption" color="danger" accessibilityLiveRegion="polite">
          {errors.rows}
        </AppText>
      ) : null}
      {form.rows.length < MAX_EXERCISES ? (
        <Button title="Add an exercise" variant="secondary" onPress={() => setPicking(true)} />
      ) : (
        <AppText variant="caption" color="textMuted">
          A day has at most {MAX_EXERCISES} exercises.
        </AppText>
      )}
      {footer}
      {picking ? (
        <ExercisePicker
          excludeIds={form.rows.map((row) => row.exercise_id)}
          onPick={(exercise) => {
            setRows([...form.rows, newRow(exercise, goal, level)]);
            setPicking(false);
          }}
          onClose={() => setPicking(false)}
        />
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  line: { flexDirection: 'row', alignItems: 'center' },
  top: { alignItems: 'flex-start' },
  fill: { flex: 1 },
  exercise: { borderBottomWidth: StyleSheet.hairlineWidth },
  icon: { minWidth: minTouchSize, minHeight: minTouchSize, alignItems: 'center', justifyContent: 'center' },
});
