import { randomUUID } from 'expo-crypto';
import { useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { formatValue } from '@/analytics/analytics-api';
import { TimeChart } from '@/analytics/time-chart';
import { fieldErrors, toApiError, userMessage } from '@/api/errors';
import { useSession } from '@/auth/session';
import {
  bodyToForm,
  checkBodyForm,
  CIRCUMFERENCES,
  deleteBodyMetrics,
  emptyBodyForm,
  getBodyMetrics,
  getProfile,
  measurementsText,
  saveBodyMetrics,
  type BodyForm,
  type BodyMetrics,
} from '@/body/body-api';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';
import { useAppTheme } from '@/hooks/use-app-theme';
import { savedOffline } from '@/offline/local-logs';
import { formatDate, isoDate } from '@/utils/dates';

type Load = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; entries: BodyMetrics[] };

async function fetchHistory(): Promise<Load> {
  try {
    return { status: 'ready', entries: await getBodyMetrics() };
  } catch (error) {
    return { status: 'error', message: userMessage(toApiError(error)) };
  }
}

type Errors = Partial<Record<keyof BodyForm, string>>;

/** Rows of the history shown at first; years of daily weigh-ins stay quick to open (M-21) */
const HISTORY_ROWS = 30;

function EntryRow({ entry, onChange, onDelete }: { entry: BodyMetrics; onChange: () => void; onDelete: () => void }) {
  const { colors, spacing } = useAppTheme();
  const more = measurementsText(entry);
  return (
    <View style={[styles.entry, { gap: spacing.xs, borderColor: colors.border, paddingVertical: spacing.sm }]}>
      <View style={styles.row}>
        <AppText style={styles.fill}>{formatDate(entry.measured_on)}</AppText>
        <AppText variant="bodyStrong">{entry.weight} kg</AppText>
      </View>
      {more ? (
        <AppText variant="caption" color="textMuted">
          {more}
        </AppText>
      ) : null}
      <View style={[styles.row, { gap: spacing.sm }]}>
        <Button
          title="Change"
          variant="ghost"
          onPress={onChange}
          accessibilityLabel={`Change the measurement of ${formatDate(entry.measured_on)}`}
        />
        <Button
          title="Delete"
          variant="ghost"
          onPress={onDelete}
          accessibilityLabel={`Delete the measurement of ${formatDate(entry.measured_on)}`}
        />
      </View>
    </View>
  );
}

// Body metrics (M-17, FR-R1 data): add a measurement, its history and the weight chart
export default function BodyMetricsScreen() {
  const { spacing } = useAppTheme();
  const { completeProfile } = useSession();
  const today = isoDate();
  const [load, setLoad] = useState<Load>({ status: 'loading' });
  const [form, setForm] = useState<BodyForm>(() => emptyBodyForm(today));
  const [errors, setErrors] = useState<Errors>({});
  const [more, setMore] = useState(false);
  /** The entry being changed: its client_uuid moves it when the date changes */
  const [editing, setEditing] = useState<BodyMetrics | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState<BodyMetrics | null>(null);
  const [message, setMessage] = useState<{ text: string; tone: 'info' | 'error' } | null>(null);
  const [allHistory, setAllHistory] = useState(false);

  useEffect(() => {
    let current = true;
    fetchHistory().then((next) => current && setLoad(next));
    return () => {
      current = false;
    };
  }, []);

  /** History and the profile again: the newest weight is the profile's current weight */
  async function reload() {
    setLoad(await fetchHistory());
    try {
      completeProfile(await getProfile());
    } catch {
      // Home shows the old weight until the next launch; the measurement itself is saved
    }
  }

  const set = (key: keyof BodyForm) => (value: string) => {
    setForm((current) => ({ ...current, [key]: value }));
    setErrors((current) => ({ ...current, [key]: undefined }));
  };

  async function save() {
    setMessage(null);
    const checked = checkBodyForm(form, today);
    if ('errors' in checked) {
      setErrors(checked.errors);
      if (CIRCUMFERENCES.some(({ key }) => checked.errors[key]) || checked.errors.fat_percentage) setMore(true);
      return;
    }
    setSaving(true);
    try {
      const saved = await saveBodyMetrics({ ...checked.input, client_uuid: editing?.client_uuid ?? randomUUID() });
      setForm(emptyBodyForm(today));
      setEditing(null);
      setMore(false);
      const when = formatDate(checked.input.measured_on);
      setMessage({
        text: savedOffline(saved)
          ? `Saved the measurement of ${when} on this phone. It is sent when you are back online.`
          : `Saved the measurement of ${when}.`,
        tone: 'info',
      });
      await reload();
    } catch (error) {
      const apiError = toApiError(error);
      const byField = fieldErrors(apiError);
      if (Object.keys(byField).length > 0) {
        setErrors(byField as Errors);
      } else {
        setMessage({
          text:
            apiError.status === 409
              ? 'Another measurement already uses this date. Change that one instead.'
              : userMessage(apiError),
          tone: 'error',
        });
      }
    } finally {
      setSaving(false);
    }
  }

  function change(entry: BodyMetrics) {
    setEditing(entry);
    setForm(bodyToForm(entry));
    setErrors({});
    setMore(measurementsText(entry) !== null);
    setMessage(null);
  }

  async function confirmDelete() {
    if (!deleting) return;
    const entry = deleting;
    setDeleting(null);
    setMessage(null);
    try {
      await deleteBodyMetrics(entry);
      setMessage({ text: `Deleted the measurement of ${formatDate(entry.measured_on)}.`, tone: 'info' });
    } catch (error) {
      const apiError = toApiError(error);
      setMessage({
        text: apiError.status === 404 ? 'This measurement was already deleted.' : userMessage(apiError),
        tone: 'error',
      });
    }
    if (editing?.id === entry.id) {
      setEditing(null);
      setForm(emptyBodyForm(today));
    }
    await reload();
  }

  const entries = load.status === 'ready' ? load.entries : [];
  const replaces = !editing && entries.some((entry) => entry.measured_on === form.measured_on);
  const points = [...entries].reverse().map((entry) => ({ date: entry.measured_on, value: entry.weight }));

  return (
    <Screen>
      <Card style={{ gap: spacing.md }}>
        <AppText variant="title">{editing ? 'Change the measurement' : 'Add a measurement'}</AppText>
        <TextField
          label="Date"
          value={form.measured_on}
          onChangeText={set('measured_on')}
          error={errors.measured_on}
          helper={replaces ? 'This replaces the measurement saved for that day.' : 'YYYY-MM-DD, today or earlier.'}
          autoCorrect={false}
          keyboardType="numbers-and-punctuation"
        />
        <TextField
          label="Weight"
          unit="kg"
          value={form.weight}
          onChangeText={set('weight')}
          error={errors.weight}
          keyboardType="decimal-pad"
        />
        <Button
          title={more ? 'Hide other measurements' : 'Add other measurements (optional)'}
          variant="ghost"
          onPress={() => setMore((open) => !open)}
        />
        {more ? (
          <>
            {CIRCUMFERENCES.map(({ key, label }) => (
              <TextField
                key={key}
                label={label}
                unit="cm"
                value={form[key]}
                onChangeText={set(key)}
                error={errors[key]}
                keyboardType="decimal-pad"
              />
            ))}
            <TextField
              label="Body fat"
              unit="%"
              value={form.fat_percentage}
              onChangeText={set('fat_percentage')}
              error={errors.fat_percentage}
              keyboardType="decimal-pad"
            />
          </>
        ) : null}
        <AppText variant="caption" color="textMuted">
          Your newest weight updates your profile and your calorie targets.
        </AppText>
        <Button title="Save measurement" onPress={save} loading={saving} />
        {editing ? (
          <Button
            title="Cancel"
            variant="ghost"
            onPress={() => {
              setEditing(null);
              setForm(emptyBodyForm(today));
              setErrors({});
            }}
          />
        ) : null}
      </Card>
      <FormMessage message={message?.text} tone={message?.tone} />

      {load.status === 'loading' ? <ActivityIndicator accessibilityLabel="Loading your measurements" /> : null}
      {load.status === 'error' ? (
        <>
          <FormMessage message={load.message} />
          <Button
            title="Try again"
            variant="secondary"
            onPress={() => {
              setLoad({ status: 'loading' });
              fetchHistory().then(setLoad);
            }}
          />
        </>
      ) : null}

      {load.status === 'ready' && entries.length > 0 ? (
        <Card>
          <AppText variant="title" accessibilityRole="header">
            Weight
          </AppText>
          <AppText variant="caption" color="textMuted">
            Each measurement, kg
          </AppText>
          <TimeChart
            title="Weight"
            points={points}
            kind="line"
            color="chartAnalytics"
            from={points[0].date}
            to={today}
            format={(value) => formatValue('weight', value)}
          />
        </Card>
      ) : null}

      {load.status === 'ready' ? (
        <Card>
          <AppText variant="title">History</AppText>
          {entries.length === 0 ? (
            <AppText color="textMuted">No measurements yet. Add your weight above.</AppText>
          ) : null}
          {(allHistory ? entries : entries.slice(0, HISTORY_ROWS)).map((entry) => (
            <EntryRow key={entry.id} entry={entry} onChange={() => change(entry)} onDelete={() => setDeleting(entry)} />
          ))}
          {!allHistory && entries.length > HISTORY_ROWS ? (
            <Button
              title={`Show all ${entries.length} measurements`}
              variant="secondary"
              onPress={() => setAllHistory(true)}
            />
          ) : null}
        </Card>
      ) : null}

      <Dialog
        visible={deleting !== null}
        title="Delete this measurement?"
        onClose={() => setDeleting(null)}
        footer={
          <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
            <Button title="Delete" variant="danger" onPress={confirmDelete} />
            <Button title="Keep it" variant="ghost" onPress={() => setDeleting(null)} />
          </View>
        }>
        <AppText>
          {deleting
            ? `${formatDate(deleting.measured_on)}, ${deleting.weight} kg. If it is the newest one, your profile goes back to the weight before it.`
            : ''}
        </AppText>
      </Dialog>
    </Screen>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center' },
  fill: { flex: 1 },
  entry: { borderBottomWidth: StyleSheet.hairlineWidth },
});
