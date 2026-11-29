import Ionicons from '@expo/vector-icons/Ionicons';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Linking, StyleSheet, Switch, View } from 'react-native';

import { toApiError, userMessage } from '@/api/errors';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { Screen } from '@/components/screen';
import { SelectField } from '@/components/select-field';
import { TextField } from '@/components/text-field';
import { getActiveDietPlan } from '@/diet/diet-api';
import { useAppTheme } from '@/hooks/use-app-theme';
import { getPermission, requestPermission, scheduleReminders, type Permission } from '@/reminders/notifications';
import {
  dayText,
  DEFAULT_TRAINING_TIME,
  getReminders,
  hhmm,
  MAX_REMINDERS,
  MESSAGE_MAX,
  parseTime,
  proposeReminders,
  saveReminders,
  sortReminders,
  toInput,
  type ReminderInput,
  type ReminderType,
} from '@/reminders/reminders-api';
import { getActivePlan } from '@/training/training-api';
import { WEEKDAYS } from '@/utils/dates';

type Load = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready' };

const TYPE_OPTIONS: { value: ReminderType; label: string }[] = [
  { value: 'training_reminder', label: 'Training' },
  { value: 'meal_reminder', label: 'Meal' },
];
const DAY_OPTIONS = [
  { value: 0, label: 'Every day' },
  ...[1, 2, 3, 4, 5, 6, 7].map((d) => ({ value: d, label: WEEKDAYS[d] })),
];

type Editing = { index: number | null; draft: { type: ReminderType; day: number; time: string; message: string } };

function PermissionCard({ permission, onAsk }: { permission: Permission; onAsk: () => void }) {
  const { colors, spacing } = useAppTheme();
  if (permission === 'granted') {
    return null;
  }
  return (
    <Card style={{ borderColor: colors.warning, borderLeftWidth: 4 }} accessibilityRole="alert">
      <View style={[styles.row, { gap: spacing.sm }]}>
        <Ionicons name="notifications-off-outline" size={22} color={colors.warning} />
        <AppText variant="bodyStrong" style={styles.fill}>
          Notifications are off
        </AppText>
      </View>
      {permission === 'undetermined' ? (
        <>
          <AppText color="textMuted">Allow notifications so your reminders can appear at their time.</AppText>
          <Button title="Allow notifications" onPress={onAsk} />
        </>
      ) : (
        <>
          <AppText color="textMuted">
            You turned notifications off for FitPlan Pro. Your reminders are saved, but this phone does not show them
            until you allow notifications in the system settings.
          </AppText>
          <Button title="Open system settings" variant="secondary" onPress={() => Linking.openSettings()} />
        </>
      )}
    </Card>
  );
}

function ReminderRow({
  reminder,
  onToggle,
  onEdit,
}: {
  reminder: ReminderInput;
  onToggle: (enabled: boolean) => void;
  onEdit: () => void;
}) {
  const { colors, spacing } = useAppTheme();
  const enabled = reminder.is_enabled !== false;
  const when = `${dayText(reminder.day_of_week)}, ${hhmm(reminder.time_of_day)}`;
  return (
    <View
      style={[styles.row, styles.item, { gap: spacing.md, borderColor: colors.border, paddingVertical: spacing.sm }]}>
      <Ionicons
        name={reminder.message_type === 'training_reminder' ? 'barbell-outline' : 'restaurant-outline'}
        size={22}
        color={colors.textMuted}
      />
      <View style={[styles.fill, { gap: spacing.xs }]}>
        <AppText variant="bodyStrong">{when}</AppText>
        <AppText color="textMuted">{reminder.message}</AppText>
        <Button title="Change" variant="ghost" onPress={onEdit} accessibilityLabel={`Change the reminder ${when}`} />
      </View>
      <Switch
        value={enabled}
        onValueChange={onToggle}
        accessibilityLabel={`Reminder ${when}: ${reminder.message}`}
        trackColor={{ true: colors.primary, false: colors.border }}
      />
    </View>
  );
}

// Reminders (M-12, FR-P9): training days and meal times as local notifications, saved on the server
export default function RemindersScreen() {
  const { spacing } = useAppTheme();
  const [load, setLoad] = useState<Load>({ status: 'loading' });
  const [reminders, setReminders] = useState<ReminderInput[]>([]);
  const [permission, setPermission] = useState<Permission>('granted');
  const [dirty, setDirty] = useState(false);
  const [trainingTime, setTrainingTime] = useState(DEFAULT_TRAINING_TIME);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [editError, setEditError] = useState<{ time?: string; message?: string }>({});
  const [busy, setBusy] = useState<'save' | 'suggest' | null>(null);
  const [message, setMessage] = useState<{ text: string; tone: 'info' | 'error' } | null>(null);

  useEffect(() => {
    let current = true;
    Promise.all([getReminders(), getPermission().catch((): Permission => 'undetermined')])
      .then(([list, allowed]) => {
        if (!current) return;
        setReminders(sortReminders(list.map(toInput)));
        setPermission(allowed);
        setLoad({ status: 'ready' });
      })
      .catch((error) => current && setLoad({ status: 'error', message: userMessage(toApiError(error)) }));
    return () => {
      current = false;
    };
  }, []);

  function change(next: ReminderInput[]) {
    setReminders(sortReminders(next));
    setDirty(true);
    setMessage(null);
  }

  async function ask() {
    const next = await requestPermission();
    setPermission(next);
    if (next === 'granted' && !dirty) {
      await scheduleReminders(reminders);
    }
  }

  async function suggest() {
    const time = parseTime(trainingTime);
    if (!time) {
      setMessage({ text: 'Enter the training time as HH:MM, for example 17:30.', tone: 'error' });
      return;
    }
    setBusy('suggest');
    setMessage(null);
    try {
      const [training, diet] = await Promise.all([getActivePlan(), getActiveDietPlan()]);
      const proposed = proposeReminders(training, diet, time);
      if (proposed.length === 0) {
        setMessage({
          text: 'Accept a training or diet plan first; reminders follow its days and meals.',
          tone: 'error',
        });
      } else {
        change(proposed.slice(0, MAX_REMINDERS));
        setMessage({ text: `${proposed.length} reminders from your plans. Save to keep them.`, tone: 'info' });
      }
    } catch (error) {
      setMessage({ text: userMessage(toApiError(error)), tone: 'error' });
    } finally {
      setBusy(null);
    }
  }

  async function save() {
    setBusy('save');
    setMessage(null);
    try {
      const saved = await saveReminders(reminders.map(toInput));
      setReminders(sortReminders(saved.map(toInput)));
      setDirty(false);
      let allowed = permission;
      if (allowed === 'undetermined' && saved.some((r) => r.is_enabled !== false)) {
        allowed = await requestPermission();
        setPermission(allowed);
      }
      const count = await scheduleReminders(saved);
      setMessage({
        text:
          allowed === 'granted'
            ? `Saved. ${count} ${count === 1 ? 'reminder is' : 'reminders are'} set on this phone.`
            : 'Saved. This phone shows them once notifications are allowed.',
        tone: 'info',
      });
    } catch (error) {
      setMessage({ text: userMessage(toApiError(error)), tone: 'error' });
    } finally {
      setBusy(null);
    }
  }

  function openEditor(index: number | null) {
    const reminder = index === null ? null : reminders[index];
    setEditError({});
    setEditing({
      index,
      draft: reminder
        ? {
            type: reminder.message_type,
            day: reminder.day_of_week ?? 0,
            time: hhmm(reminder.time_of_day),
            message: reminder.message,
          }
        : { type: 'training_reminder', day: 0, time: DEFAULT_TRAINING_TIME, message: '' },
    });
  }

  function applyEditor() {
    if (!editing) return;
    const { draft, index } = editing;
    const time = parseTime(draft.time);
    const text = draft.message.trim() || (draft.type === 'training_reminder' ? 'Time for your workout' : 'Time to eat');
    const errors = {
      time: time ? undefined : 'Enter the time as HH:MM, for example 07:30.',
      message: text.length > MESSAGE_MAX ? `At most ${MESSAGE_MAX} characters.` : undefined,
    };
    setEditError(errors);
    if (errors.time || errors.message) return;
    const reminder: ReminderInput = {
      message_type: draft.type,
      day_of_week: draft.day || null,
      time_of_day: time!,
      message: text,
      is_enabled: index === null ? true : reminders[index].is_enabled,
    };
    change(index === null ? [...reminders, reminder] : reminders.map((r, i) => (i === index ? reminder : r)));
    setEditing(null);
  }

  if (load.status !== 'ready') {
    return (
      <Screen>
        {load.status === 'loading' ? <ActivityIndicator accessibilityLabel="Loading your reminders" /> : null}
        {load.status === 'error' ? <FormMessage message={load.message} /> : null}
      </Screen>
    );
  }

  return (
    <Screen>
      <PermissionCard permission={permission} onAsk={ask} />

      <Card style={{ gap: spacing.md }}>
        <AppText variant="title">From your plans</AppText>
        <AppText color="textMuted">
          A reminder on each training day of your plan and at each planned meal time, every day.
        </AppText>
        <TextField
          label="Training reminder time"
          value={trainingTime}
          onChangeText={setTrainingTime}
          helper="HH:MM, your local time"
          keyboardType="numbers-and-punctuation"
        />
        <Button title="Suggest reminders" variant="secondary" onPress={suggest} loading={busy === 'suggest'} />
      </Card>

      <Card>
        <AppText variant="title">Your reminders</AppText>
        {reminders.length === 0 ? <AppText color="textMuted">No reminders yet.</AppText> : null}
        {reminders.map((reminder, index) => (
          <ReminderRow
            key={`${reminder.message_type}-${reminder.day_of_week}-${reminder.time_of_day}-${index}`}
            reminder={reminder}
            onToggle={(enabled) => change(reminders.map((r, i) => (i === index ? { ...r, is_enabled: enabled } : r)))}
            onEdit={() => openEditor(index)}
          />
        ))}
        <Button
          title="Add a reminder"
          variant="ghost"
          onPress={() => openEditor(null)}
          disabled={reminders.length >= MAX_REMINDERS}
        />
      </Card>

      <FormMessage message={message?.text} tone={message?.tone} />
      <Button title="Save reminders" onPress={save} loading={busy === 'save'} disabled={!dirty} />

      {editing ? (
        <Dialog
          visible
          title={editing.index === null ? 'New reminder' : 'Change reminder'}
          onClose={() => setEditing(null)}
          footer={
            <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
              <Button title="Done" onPress={applyEditor} />
              {editing.index !== null ? (
                <Button
                  title="Remove reminder"
                  variant="danger"
                  onPress={() => {
                    change(reminders.filter((_, i) => i !== editing.index));
                    setEditing(null);
                  }}
                />
              ) : null}
              <Button title="Cancel" variant="ghost" onPress={() => setEditing(null)} />
            </View>
          }>
          <OptionGroup
            label="For"
            options={TYPE_OPTIONS}
            value={editing.draft.type}
            onChange={(type) => setEditing({ ...editing, draft: { ...editing.draft, type } })}
          />
          <SelectField
            label="Day"
            options={DAY_OPTIONS}
            value={editing.draft.day}
            onChange={(day) => setEditing({ ...editing, draft: { ...editing.draft, day } })}
          />
          <TextField
            label="Time"
            value={editing.draft.time}
            onChangeText={(time) => setEditing({ ...editing, draft: { ...editing.draft, time } })}
            error={editError.time}
            helper="HH:MM"
            keyboardType="numbers-and-punctuation"
          />
          <TextField
            label="Message"
            value={editing.draft.message}
            onChangeText={(text) => setEditing({ ...editing, draft: { ...editing.draft, message: text } })}
            error={editError.message}
            maxLength={MESSAGE_MAX}
            placeholder="For example: Do the physio exercises"
          />
        </Dialog>
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center' },
  item: { borderBottomWidth: StyleSheet.hairlineWidth },
  fill: { flex: 1 },
});
