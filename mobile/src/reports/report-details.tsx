import Ionicons from '@expo/vector-icons/Ionicons';
import { StyleSheet, View } from 'react-native';

import { compactNumber, oneDecimal, shortDate, signedKg } from '@/analytics/analytics-api';
import { AppText } from '@/components/app-text';
import { Card } from '@/components/card';
import { MetricTile } from '@/components/metric-tile';
import { useAppTheme } from '@/hooks/use-app-theme';
import { periodText, reportTitle, type Report } from '@/reports/reports-api';
import { formatDate } from '@/utils/dates';

const orDash = (value: number | null | undefined, show: (value: number) => string) =>
  value === null || value === undefined ? '–' : show(value);

/** Every figure of a stored report, as the API gives it (M-19 Done) */
export function ReportDetails({ report }: { report: Report }) {
  const { colors, spacing } = useAppTheme();
  const generated = report.generated_at.slice(0, 10);
  return (
    <>
      <Card>
        <AppText variant="title" accessibilityRole="header">
          {reportTitle(report)}
        </AppText>
        <AppText>{periodText(report.report_period_start, report.report_period_end)}</AppText>
        <AppText variant="caption" color="textMuted">
          {report.is_auto ? 'Made automatically' : 'Generated'} on {formatDate(generated)}
        </AppText>
      </Card>

      <View style={[styles.tiles, { gap: spacing.md }]}>
        <MetricTile
          icon="scale-outline"
          color="analytics"
          label="Weight change"
          value={orDash(report.weight_difference, signedKg)}
        />
        <MetricTile
          icon="barbell-outline"
          color="training"
          label="Workouts done"
          value={
            report.training_sessions_planned > 0
              ? `${report.training_sessions_completed} of ${report.training_sessions_planned}`
              : String(report.training_sessions_completed)
          }
        />
        <MetricTile
          icon="checkmark-done-outline"
          color="success"
          label="Workout plan done"
          value={orDash(report.workout_compliance_pct, (v) => `${oneDecimal(v)} %`)}
        />
        <MetricTile
          icon="nutrition-outline"
          color="diet"
          label="Diet days on target"
          value={orDash(report.diet_compliance_pct, (v) => `${oneDecimal(v)} %`)}
        />
        <MetricTile
          icon="flame-outline"
          color="kcal"
          label="Average calories"
          value={orDash(report.avg_cals_daily, (v) => `${compactNumber(v)} kcal`)}
        />
        <MetricTile
          icon="trending-up-outline"
          color="analytics"
          label="Tonnage"
          value={`${compactNumber(report.training_volume)} kg`}
        />
      </View>

      <Card style={{ gap: spacing.sm }}>
        <AppText variant="title">Goal</AppText>
        <AppText>
          {report.estimated_goal_completion_date
            ? `Target weight around ${shortDate(report.estimated_goal_completion_date)} ${report.estimated_goal_completion_date.slice(0, 4)}`
            : 'No date for reaching the target weight.'}
        </AppText>
        <AppText variant="caption" color="textMuted">
          As predicted on {formatDate(generated)}.
        </AppText>
        {report.irregular_data ? (
          <View style={[styles.row, { gap: spacing.sm }]} accessible>
            <Ionicons name="warning-outline" size={20} color={colors.warning} />
            <AppText style={styles.fill}>Irregular data: the date is only a rough guess.</AppText>
          </View>
        ) : null}
      </Card>

      {report.key_lifts.length > 0 ? (
        <Card style={{ gap: spacing.sm }}>
          <AppText variant="title">Key lifts</AppText>
          <AppText variant="caption" color="textMuted">
            Estimated one-rep max (e1RM): first in this period → best
          </AppText>
          {report.key_lifts.map((lift) => (
            <View key={lift.exercise_id} style={styles.row} accessible>
              <AppText style={styles.fill}>{lift.exercise_name}</AppText>
              <AppText variant="bodyStrong">
                {oneDecimal(lift.first_e1rm)} → {oneDecimal(lift.best_e1rm)} kg
              </AppText>
            </View>
          ))}
        </Card>
      ) : null}
    </>
  );
}

const styles = StyleSheet.create({
  tiles: { flexDirection: 'row', flexWrap: 'wrap' },
  row: { flexDirection: 'row', alignItems: 'center' },
  fill: { flex: 1 },
});
