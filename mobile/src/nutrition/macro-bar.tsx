import { StyleSheet, View } from 'react-native';

import { AppText } from '@/components/app-text';
import { useAppTheme } from '@/hooks/use-app-theme';
import { rounded, share } from '@/nutrition/nutrition-api';
import type { ColorName } from '@/theme/tokens';

type MacroBarProps = {
  label: string;
  eaten: number;
  /** null without an active diet plan: only the eaten amount is shown */
  target: number | null;
  unit: 'kcal' | 'g';
  color: ColorName;
};

/** Eaten against the target of the day; the text says what is left or how much is over */
export function MacroBar({ label, eaten, target, unit, color }: MacroBarProps) {
  const { colors, radius, spacing } = useAppTheme();
  const amount = (value: number) => (unit === 'kcal' ? `${Math.round(value)} kcal` : `${rounded(value)} g`);
  const left = target === null ? null : target - eaten;
  const status = left === null ? null : left >= 0 ? `${amount(left)} left` : `${amount(-left)} over`;
  const fraction = target === null ? 0 : share(eaten, target);
  const summary = target === null ? amount(eaten) : `${amount(eaten)} of ${amount(target)}, ${status}`;

  return (
    <View style={{ gap: spacing.xs }} accessible accessibilityLabel={`${label}: ${summary}`}>
      <View style={styles.row}>
        <AppText variant="bodyStrong" style={styles.fill}>
          {label}
        </AppText>
        <AppText>{target === null ? amount(eaten) : `${amount(eaten)} / ${amount(target)}`}</AppText>
      </View>
      {target !== null ? (
        <>
          <View style={[styles.track, { backgroundColor: colors.surfaceAlt, borderRadius: radius.md }]}>
            <View
              style={[
                styles.bar,
                {
                  width: `${Math.round(fraction * 100)}%`,
                  backgroundColor: left !== null && left < 0 ? colors.warning : colors[color],
                  borderRadius: radius.md,
                },
              ]}
            />
          </View>
          <AppText variant="caption" color="textMuted">
            {status}
          </AppText>
        </>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'baseline' },
  fill: { flex: 1 },
  track: { height: 8, width: '100%', overflow: 'hidden' },
  bar: { height: 8 },
});
