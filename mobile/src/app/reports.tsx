import Ionicons from '@expo/vector-icons/Ionicons';
import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { signedKg } from '@/analytics/analytics-api';
import { toApiError, userMessage, type ApiError } from '@/api/errors';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';
import { useAppTheme } from '@/hooks/use-app-theme';
import {
  generateReport,
  lastMonth,
  lastWeek,
  listReports,
  periodProblem,
  periodText,
  reportTitle,
  thisMonth,
  type GenerateReportRequest,
  type Report,
} from '@/reports/reports-api';
import { minTouchSize } from '@/theme/tokens';
import { isoDate } from '@/utils/dates';

type Choice = 'last_week' | 'last_month' | 'this_month' | 'custom';

const CHOICES: { value: Choice; label: string }[] = [
  { value: 'last_week', label: 'Last week' },
  { value: 'last_month', label: 'Last month' },
  { value: 'this_month', label: 'This month' },
  { value: 'custom', label: 'Other dates' },
];

type Load =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; reports: Report[]; total: number; more: boolean };

async function fetchFirstPage(): Promise<Load> {
  try {
    const page = await listReports(0);
    return { status: 'ready', reports: page.items, total: page.total, more: page.items.length < page.total };
  } catch (error) {
    return { status: 'error', message: userMessage(toApiError(error)) };
  }
}

function generateMessage(error: ApiError): string {
  if (error.code === 'insufficient_data') {
    return 'Reports start after 7 days with any record: a workout, a logged meal or a weigh-in.';
  }
  return userMessage(error);
}

function ReportRow({ report }: { report: Report }) {
  const { colors, radius, spacing } = useAppTheme();
  const period = periodText(report.report_period_start, report.report_period_end);
  const facts = [
    report.weight_difference !== null ? signedKg(report.weight_difference) : null,
    `${report.training_sessions_completed} ${report.training_sessions_completed === 1 ? 'workout' : 'workouts'}`,
  ].filter(Boolean);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${reportTitle(report)}, ${period}, ${facts.join(', ')}`}
      onPress={() => router.push({ pathname: '/report/[id]', params: { id: String(report.id) } })}
      style={({ pressed }) => [
        styles.report,
        { borderColor: colors.border, borderRadius: radius.md, padding: spacing.md, opacity: pressed ? 0.7 : 1 },
      ]}>
      <View style={[styles.fill, { gap: spacing.xs }]}>
        <AppText variant="bodyStrong">{reportTitle(report)}</AppText>
        <AppText>{period}</AppText>
        <AppText variant="caption" color="textMuted">
          {facts.join(' · ')}
        </AppText>
      </View>
      <Ionicons name="chevron-forward" size={20} color={colors.textMuted} />
    </Pressable>
  );
}

// Reports (M-19, FR-R1): generate the report of a period and read the stored ones
export default function ReportsScreen() {
  const { spacing } = useAppTheme();
  const today = isoDate();
  const [load, setLoad] = useState<Load>({ status: 'loading' });
  const [choice, setChoice] = useState<Choice>('last_week');
  const [custom, setCustom] = useState({ period_start: '', period_end: today });
  const [generating, setGenerating] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    fetchFirstPage().then((next) => current && setLoad(next));
    return () => {
      current = false;
    };
  }, []);

  const period: GenerateReportRequest =
    choice === 'last_week'
      ? lastWeek(today)
      : choice === 'last_month'
        ? lastMonth(today)
        : choice === 'this_month'
          ? thisMonth(today)
          : custom;

  async function generate() {
    const problem = periodProblem(period, today);
    if (problem) {
      setMessage(problem);
      return;
    }
    setGenerating(true);
    setMessage(null);
    try {
      const report = await generateReport(period);
      setLoad(await fetchFirstPage());
      router.push({ pathname: '/report/[id]', params: { id: String(report.id) } });
    } catch (error) {
      setMessage(generateMessage(toApiError(error)));
    } finally {
      setGenerating(false);
    }
  }

  async function loadMore() {
    if (load.status !== 'ready') return;
    setLoadingMore(true);
    try {
      const page = await listReports(load.reports.length);
      const reports = [...load.reports, ...page.items.filter((r) => !load.reports.some((known) => known.id === r.id))];
      setLoad({
        status: 'ready',
        reports,
        total: page.total,
        more: page.items.length > 0 && reports.length < page.total,
      });
    } catch (error) {
      setMessage(userMessage(toApiError(error)));
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <Screen>
      <Card style={{ gap: spacing.md }}>
        <AppText variant="title">New report</AppText>
        <AppText color="textMuted">
          Weight change, workouts, plan compliance, calories and your key lifts over a period.
        </AppText>
        <OptionGroup label="Period" options={CHOICES} value={choice} onChange={setChoice} />
        {choice === 'custom' ? (
          <>
            <TextField
              label="First day"
              value={custom.period_start}
              onChangeText={(value) => setCustom((c) => ({ ...c, period_start: value }))}
              helper="YYYY-MM-DD"
              keyboardType="numbers-and-punctuation"
              autoCorrect={false}
            />
            <TextField
              label="Last day"
              value={custom.period_end}
              onChangeText={(value) => setCustom((c) => ({ ...c, period_end: value }))}
              helper="YYYY-MM-DD, today at the latest"
              keyboardType="numbers-and-punctuation"
              autoCorrect={false}
            />
          </>
        ) : (
          <AppText variant="caption" color="textMuted">
            {periodText(period.period_start, period.period_end)}
          </AppText>
        )}
        <AppText variant="caption" color="textMuted">
          A report of the same period again replaces the stored one.
        </AppText>
        <Button title="Generate report" onPress={generate} loading={generating} />
      </Card>
      <FormMessage message={message} />

      <AppText variant="title">Your reports</AppText>
      {load.status === 'loading' ? <ActivityIndicator accessibilityLabel="Loading your reports" /> : null}
      {load.status === 'error' ? (
        <>
          <FormMessage message={load.message} />
          <Button
            title="Try again"
            variant="secondary"
            onPress={() => {
              setLoad({ status: 'loading' });
              fetchFirstPage().then(setLoad);
            }}
          />
        </>
      ) : null}
      {load.status === 'ready' && load.reports.length === 0 ? (
        <AppText color="textMuted">No reports yet. Generate your first one above.</AppText>
      ) : null}
      {load.status === 'ready' ? (
        <View style={{ gap: spacing.sm }}>
          {load.reports.map((report) => (
            <ReportRow key={report.id} report={report} />
          ))}
        </View>
      ) : null}
      {load.status === 'ready' && load.more ? (
        <Button title="Show more reports" variant="secondary" onPress={loadMore} loading={loadingMore} />
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  report: { minHeight: minTouchSize, borderWidth: 1, flexDirection: 'row', alignItems: 'center' },
  fill: { flex: 1 },
});
