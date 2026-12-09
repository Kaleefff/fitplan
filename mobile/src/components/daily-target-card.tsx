import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import type { DietPlan } from '@/diet/diet-api';
import type { TargetsState } from '@/hooks/use-nutrition-targets';
import { useAppTheme } from '@/hooks/use-app-theme';
import type { ColorName } from '@/theme/tokens';

type DailyTargetCardProps = {
  state: TargetsState;
  onRetry: () => void;
  /** The active diet plan when it is the user's own: its targets are the ones the food log counts (FR-P12) */
  ownPlan?: DietPlan | null;
};

function Macro({ label, grams, color }: { label: string; grams: number; color: ColorName }) {
  return (
    <View style={styles.macro} accessible accessibilityLabel={`${label} ${Math.round(grams)} grams`}>
      <AppText variant="caption" color="textMuted">
        {label}
      </AppText>
      <AppText variant="title" color={color}>
        {Math.round(grams)} g
      </AppText>
    </View>
  );
}

// Calorie target and macros of the profile goal (FR-P4, FR-P5), colours as the diet mockup (Rys. 7.8);
// with an own active diet plan, that plan's targets (FR-P12)
export function DailyTargetCard({ state, onRetry, ownPlan = null }: DailyTargetCardProps) {
  const { spacing } = useAppTheme();

  if (ownPlan) {
    return (
      <Card style={{ gap: spacing.md }}>
        <AppText variant="title">Daily target</AppText>
        <View style={styles.kcalRow}>
          <AppText variant="display" color="kcal">
            {ownPlan.daily_cal_goal}
          </AppText>
          <AppText color="textMuted"> kcal / day</AppText>
        </View>
        <AppText variant="caption" color="textMuted">
          Your own targets, from {ownPlan.name}
          {state.status === 'ready' ? `. Your energy need (TDEE) is ${state.targets.tdee} kcal` : ''}
        </AppText>
        <View style={styles.macros}>
          <Macro label="Protein" grams={ownPlan.protein_goal} color="protein" />
          <Macro label="Carbs" grams={ownPlan.carbs_goal} color="carbs" />
          <Macro label="Fats" grams={ownPlan.fat_goal} color="fat" />
        </View>
      </Card>
    );
  }

  if (state.status === 'unavailable') {
    return null;
  }

  return (
    <Card style={{ gap: spacing.md }}>
      <AppText variant="title">Daily target</AppText>
      {state.status === 'loading' ? <ActivityIndicator accessibilityLabel="Loading daily target" /> : null}
      {state.status === 'error' ? (
        <>
          <AppText color="textMuted">{state.message}</AppText>
          <Button title="Try again" variant="secondary" onPress={onRetry} />
        </>
      ) : null}
      {state.status === 'ready' ? (
        <>
          <View style={styles.kcalRow}>
            <AppText variant="display" color="kcal">
              {state.targets.target_kcal}
            </AppText>
            <AppText color="textMuted"> kcal / day</AppText>
          </View>
          <AppText variant="caption" color="textMuted">
            Your energy need (TDEE) is {state.targets.tdee} kcal
          </AppText>
          <View style={styles.macros}>
            <Macro label="Protein" grams={state.targets.protein_g} color="protein" />
            <Macro label="Carbs" grams={state.targets.carbs_g} color="carbs" />
            <Macro label="Fats" grams={state.targets.fat_g} color="fat" />
          </View>
        </>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  kcalRow: { flexDirection: 'row', alignItems: 'baseline' },
  macros: { flexDirection: 'row', justifyContent: 'space-between' },
  macro: { alignItems: 'center', flex: 1 },
});
