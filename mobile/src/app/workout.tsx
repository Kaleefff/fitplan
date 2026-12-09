import Ionicons from '@expo/vector-icons/Ionicons';
import { randomUUID } from 'expo-crypto';
import { router, useLocalSearchParams, usePreventRemove } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View, type TextInputInstance } from 'react-native';

import { toApiError, userMessage } from '@/api/errors';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { OptionGroup, type Option } from '@/components/option-group';
import { Screen } from '@/components/screen';
import { SelectField } from '@/components/select-field';
import { TextField } from '@/components/text-field';
import { WarningNote } from '@/components/warning-note';
import { useAppTheme } from '@/hooks/use-app-theme';
import { savedOffline } from '@/offline/local-logs';
import { minTouchSize } from '@/theme/tokens';
import { getActivePlan, type TrainingSession } from '@/training/training-api';
import { isoDate } from '@/utils/dates';
import { RestBar, useRestTimer } from '@/workout/rest-timer';
import { logWorkout } from '@/workout/workout-api';
import { restoreDrafts, toDraft, workoutDraft } from '@/workout/workout-draft';
import {
  countNotDone,
  describeAdjustment,
  extraSet,
  fieldKey,
  initialDrafts,
  toWorkoutInput,
  validateSets,
  type ExerciseDraft,
  type SetDraft,
  type WorkoutResult,
} from '@/workout/workout-form';

/** Local time of an ISO timestamp, as 14:05 */
function clockTime(iso: string) {
  const date = new Date(iso);
  return `${date.getHours()}:${String(date.getMinutes()).padStart(2, '0')}`;
}

/** RPE of one set, optional: "–" leaves it empty */
const SET_RPE_OPTIONS: Option<string>[] = [
  { value: '', label: '–', hint: 'Not rated' },
  { value: '1', label: '1', hint: 'Very easy' },
  ...['2', '3', '4'].map((value) => ({ value, label: value })),
  { value: '5', label: '5', hint: 'Moderate' },
  ...['6', '7', '8', '9'].map((value) => ({ value, label: value })),
  { value: '10', label: '10', hint: 'Maximum effort' },
];

const RPE_OPTIONS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((value) => ({ value, label: String(value) }));

type SetRowProps = {
  name: string;
  number: number;
  set: SetDraft;
  errors: Record<string, string | undefined>;
  onChange: (change: Partial<SetDraft>) => void;
  /** Lets the screen move to the first wrong value after a failed save */
  fieldRef: (field: SetField) => (node: TextInputInstance | null) => void;
};

type SetField = 'reps' | 'weight' | 'rpe';
const SET_FIELDS: SetField[] = ['reps', 'weight', 'rpe'];

function SetRow({ name, number, set, errors, onChange, fieldRef }: SetRowProps) {
  const { colors, radius, spacing } = useAppTheme();
  const label = `${name}, set ${number}`;
  return (
    <View style={{ gap: spacing.xs }}>
      <AppText variant="caption" color="textMuted">
        Set {number}
      </AppText>
      <View style={[styles.row, { gap: spacing.sm }]}>
        <View style={styles.field}>
          <TextField
            ref={fieldRef('reps')}
            label="Reps"
            accessibilityLabel={`${label}, reps`}
            value={set.reps}
            onChangeText={(reps) => onChange({ reps })}
            error={errors.reps}
            keyboardType="number-pad"
          />
        </View>
        <View style={styles.field}>
          <TextField
            ref={fieldRef('weight')}
            label="kg"
            accessibilityLabel={`${label}, weight in kg`}
            value={set.weight}
            onChangeText={(weight) => onChange({ weight })}
            error={errors.weight}
            keyboardType="decimal-pad"
            placeholder="0"
          />
        </View>
        <View style={styles.field}>
          {/* Picked from a list, so no keyboard is needed between sets */}
          <SelectField
            label="RPE"
            accessibilityLabel={`${label}, RPE (optional)`}
            dialogTitle={`Set ${number}: how hard was it?`}
            description={
              <AppText color="textMuted">
                Optional. Rate the set if you want to; the whole workout is rated at the end.
              </AppText>
            }
            options={SET_RPE_OPTIONS}
            value={set.rpe}
            onChange={(rpe) => onChange({ rpe })}
            placeholder="–"
            error={errors.rpe}
          />
        </View>
        <View style={[styles.doneColumn, { gap: spacing.xs }]}>
          {/* Column label like Reps, kg and RPE; the checkbox below carries its own name */}
          <AppText variant="bodyStrong" importantForAccessibility="no" accessibilityElementsHidden>
            Done
          </AppText>
          <Pressable
            accessibilityRole="checkbox"
            accessibilityState={{ checked: set.done }}
            accessibilityLabel={`${label}, done`}
            onPress={() => onChange({ done: !set.done })}
            style={({ pressed }) => [styles.doneTarget, { opacity: pressed ? 0.7 : 1 }]}>
            {/* A checkbox, not a field: a small square in the 48 dp touch target */}
            <View
              style={[
                styles.doneBox,
                {
                  borderRadius: radius.sm,
                  borderColor: set.done ? colors.success : colors.outline,
                  backgroundColor: set.done ? colors.success : colors.surface,
                },
              ]}>
              {set.done ? <Ionicons name="checkmark" size={22} color={colors.onPrimary} /> : null}
            </View>
          </Pressable>
        </View>
      </View>
    </View>
  );
}

function plannedText(exercise: ExerciseDraft['exercise']) {
  const weight = exercise.planned_weight === null ? '' : ` · ${exercise.planned_weight} kg`;
  return `Planned ${exercise.planned_sets} × ${exercise.planned_reps}${weight} · rest ${exercise.rest_seconds} s`;
}

function ResultView({ result, session }: { result: WorkoutResult; session: TrainingSession }) {
  const { spacing } = useAppTheme();
  const nameOfPlanned = (id: number) => session.exercises.find((e) => e.id === id)?.exercise_name ?? 'Exercise';
  const nameOfExercise = (id: number) =>
    session.exercises.find((e) => e.exercise_id === id)?.exercise_name ?? 'Exercise';

  if (savedOffline(result)) {
    // Synced later, a workout updates the records but never adapts the plan (api-rules.md Sync)
    return (
      <Screen>
        <Card style={{ gap: spacing.sm }}>
          <AppText variant="title">Workout saved on this phone</AppText>
          <AppText color="textMuted">
            {session.session_name} is sent to the server when you are back online. A workout sent later counts for your
            records, but your plan stays the same for the next workout.
          </AppText>
        </Card>
        <Button title="Back to plan" onPress={() => router.back()} />
      </Screen>
    );
  }

  return (
    <Screen>
      <Card>
        <AppText variant="title">Workout saved</AppText>
        <AppText color="textMuted">{session.session_name} is logged.</AppText>
      </Card>

      <Card style={{ gap: spacing.md }}>
        <AppText variant="title">Changes to your plan</AppText>
        {result.adjustments.length === 0 ? (
          <AppText color="textMuted">Your plan stays the same for the next workout.</AppText>
        ) : (
          result.adjustments.map((adjustment) => {
            const { reason, change } = describeAdjustment(adjustment);
            return (
              <View key={`${adjustment.session_exercise_id}-${adjustment.reason}`} accessible>
                <AppText variant="bodyStrong">
                  {nameOfPlanned(adjustment.session_exercise_id)}
                  {change ? `: ${change}` : ''}
                </AppText>
                <AppText variant="caption" color="textMuted">
                  {reason}
                </AppText>
              </View>
            );
          })
        )}
      </Card>

      {result.new_personal_records.length > 0 ? (
        <Card style={{ gap: spacing.md }}>
          <AppText variant="title">New personal records</AppText>
          {result.new_personal_records.map((record) => (
            <AppText key={record.id}>
              {nameOfExercise(record.exercise_id)}: {record.max_weight} kg × {record.max_reps}
            </AppText>
          ))}
        </Card>
      ) : null}

      <Button title="Back to plan" onPress={() => router.back()} />
    </Screen>
  );
}

type LoadState = { status: 'loading' } | { status: 'missing'; message: string } | { status: 'ready'; session: TrainingSession };

// Workout session (M-13): log sets with reps, weight, done and optional RPE, rest between sets,
// overall RPE at the end, then the plan changes and new records (FR-A2, A4, A5)
export default function WorkoutScreen() {
  const { colors, spacing } = useAppTheme();
  const { sessionId } = useLocalSearchParams<{ sessionId: string }>();
  const [state, setState] = useState<LoadState>({ status: 'loading' });
  const [drafts, setDrafts] = useState<ExerciseDraft[]>([]);
  const [rpe, setRpe] = useState<number | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<WorkoutResult | null>(null);
  // The same UUID on every retry, also after a restart from the draft, so a repeated save is stored once (api-rules.md)
  const [clientUuid, setClientUuid] = useState(() => randomUUID());
  // Time of the first change; null while nothing was entered, so leaving needs no question
  const [startedAt, setStartedAt] = useState<string | null>(null);
  const [restored, setRestored] = useState(false);
  const [confirmingNotDone, setConfirmingNotDone] = useState(false);
  const [askingLeave, setAskingLeave] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const leave = useRef<(() => void) | null>(null);
  const fields = useRef(new Map<string, TextInputInstance>());
  const rest = useRestTimer();
  const readySessionId = state.status === 'ready' ? state.session.id : null;

  useEffect(() => {
    Promise.all([getActivePlan(), workoutDraft.get(Number(sessionId))])
      .then(([plan, draft]) => {
        const session = plan?.sessions.find((s) => s.id === Number(sessionId));
        if (!session) {
          setState({ status: 'missing', message: 'This workout is not in your active plan any more.' });
          return;
        }
        // A workout left half-way continues where it stopped (critique F1)
        const kept = draft ? restoreDrafts(session, draft) : null;
        if (draft && kept) {
          setDrafts(kept);
          setRpe(draft.rpe);
          setClientUuid(draft.clientUuid);
          setStartedAt(draft.startedAt);
          setRestored(true);
        } else {
          setDrafts(initialDrafts(session));
        }
        setState({ status: 'ready', session });
      })
      .catch((error) => setState({ status: 'missing', message: userMessage(toApiError(error)) }));
  }, [sessionId]);

  // Every change is kept on the phone until the workout is saved
  useEffect(() => {
    if (startedAt === null || readySessionId === null || result || leaving) return;
    const id = setTimeout(() => workoutDraft.set(toDraft(readySessionId, clientUuid, startedAt, rpe, drafts)), 300);
    return () => clearTimeout(id);
  }, [drafts, rpe, startedAt, readySessionId, clientUuid, result, leaving]);

  // Back button, back gesture or header arrow with sets entered: ask first (critique F1)
  usePreventRemove(startedAt !== null && result === null && !leaving, ({ repeat }) => {
    leave.current = repeat;
    setAskingLeave(true);
  });
  useEffect(() => {
    if (leaving && leave.current) {
      const go = leave.current;
      leave.current = null;
      go();
    }
  }, [leaving]);

  if (state.status === 'loading') {
    return (
      <Screen>
        <ActivityIndicator accessibilityLabel="Loading the workout" />
      </Screen>
    );
  }
  if (state.status === 'missing') {
    return (
      <Screen>
        <FormMessage message={state.message} />
        <Button title="Back to plan" onPress={() => router.back()} />
      </Screen>
    );
  }
  const { session } = state;
  if (result) {
    return <ResultView result={result} session={session} />;
  }

  const touch = () => setStartedAt((time) => time ?? new Date().toISOString());

  function changeSet(e: number, s: number, change: Partial<SetDraft>) {
    touch();
    if (change.done) {
      rest.start(drafts[e].exercise.rest_seconds);
    }
    setDrafts((current) =>
      current.map((draft, i) =>
        i === e ? { ...draft, sets: draft.sets.map((set, j) => (j === s ? { ...set, ...change } : set)) } : draft,
      ),
    );
    setErrors(({ [fieldKey(e, s, 'reps')]: _r, [fieldKey(e, s, 'weight')]: _w, [fieldKey(e, s, 'rpe')]: _p, ...others }) => others);
  }

  function changeSetCount(e: number, add: boolean) {
    touch();
    setDrafts((current) =>
      current.map((draft, i) =>
        i !== e
          ? draft
          : { ...draft, sets: add ? [...draft.sets, extraSet(draft.sets.at(-1))] : draft.sets.slice(0, -1) },
      ),
    );
  }

  /** Opens the keyboard on the first wrong value, in screen order (audit A10) */
  function focusFirstError(found: Record<string, string>) {
    for (const [e, draft] of drafts.entries()) {
      for (const s of draft.sets.keys()) {
        const key = SET_FIELDS.map((field) => fieldKey(e, s, field)).find((k) => found[k]);
        if (key) {
          fields.current.get(key)?.focus();
          return;
        }
      }
    }
  }

  function save() {
    const found = validateSets(drafts);
    setErrors(found);
    if (Object.keys(found).length > 0 || rpe === null) {
      setMessage(rpe === null ? 'Rate the whole workout (RPE) before saving.' : 'Check the highlighted values.');
      focusFirstError(found);
      return;
    }
    // An unticked set lightens the plan (FR-A4), so it is never saved that way by accident (critique F2)
    if (countNotDone(drafts) > 0) {
      setConfirmingNotDone(true);
      return;
    }
    send(drafts);
  }

  async function send(sets: ExerciseDraft[]) {
    if (rpe === null) return;
    setConfirmingNotDone(false);
    setDrafts(sets);
    setBusy(true);
    setMessage(null);
    try {
      const input = toWorkoutInput({ clientUuid, sessionId: session.id, logDate: isoDate(), rpe, drafts: sets });
      const names = Object.fromEntries(session.exercises.map((e) => [e.exercise_id, e.exercise_name]));
      const saved = await logWorkout(input, names);
      await workoutDraft.clear(session.id);
      setResult(saved);
      rest.skip();
    } catch (error) {
      setMessage(userMessage(toApiError(error)));
    } finally {
      setBusy(false);
    }
  }

  const allDone = () => drafts.map((draft) => ({ ...draft, sets: draft.sets.map((set) => ({ ...set, done: true })) }));

  async function keepAndLeave() {
    if (startedAt !== null) await workoutDraft.set(toDraft(session.id, clientUuid, startedAt, rpe, drafts));
    setAskingLeave(false);
    setLeaving(true);
  }

  async function discardAndLeave() {
    await workoutDraft.clear(session.id);
    setAskingLeave(false);
    setLeaving(true);
  }

  function stay() {
    leave.current = null;
    setAskingLeave(false);
  }

  const notDone = countNotDone(drafts);

  return (
    <View style={styles.fill}>
      <Dialog
        visible={confirmingNotDone}
        title={notDone === 1 ? '1 set is not ticked' : `${notDone} sets are not ticked`}
        onClose={() => setConfirmingNotDone(false)}
        footer={
          <View style={{ gap: spacing.sm }}>
            <Button title="Mark all as done and save" onPress={() => send(allDone())} />
            <Button title="Save as not completed" variant="secondary" onPress={() => send(drafts)} />
            <Button title="Back to the workout" variant="ghost" onPress={() => setConfirmingNotDone(false)} />
          </View>
        }>
        <AppText>
          A set that is not ticked is saved as not completed, and that exercise gets lighter in your plan next time.
        </AppText>
      </Dialog>
      <Dialog
        visible={askingLeave}
        title="Leave the workout?"
        onClose={stay}
        footer={
          <View style={{ gap: spacing.sm }}>
            <Button title="Keep it and leave" onPress={keepAndLeave} />
            <Button title="Discard the workout" variant="danger" onPress={discardAndLeave} />
            <Button title="Stay" variant="ghost" onPress={stay} />
          </View>
        }>
        <AppText>
          Your sets stay on this phone for 12 hours. Open this workout from your plan to continue where you stopped.
        </AppText>
      </Dialog>
      <Screen>
        <Card>
          <AppText variant="title">{session.session_name}</AppText>
          <AppText color="textMuted">
            Tick each set when you finish it. Change the reps or weight if you did something else.
          </AppText>
          <AppText variant="caption" color="textMuted">
            RPE of a set is optional. Rating the whole workout at the end is required.
          </AppText>
        </Card>
        {restored && startedAt ? (
          <FormMessage
            tone="info"
            message={`Continuing the workout you started at ${clockTime(startedAt)}. Your sets were kept on this phone.`}
          />
        ) : null}

        {drafts.map((draft, e) => (
          <Card key={draft.exercise.id} style={{ gap: spacing.md }}>
            <View style={[styles.row, { gap: spacing.sm }]}>
              <View style={styles.fill}>
                <AppText variant="bodyStrong">{draft.exercise.exercise_name}</AppText>
                <AppText variant="caption" color="textMuted">
                  {plannedText(draft.exercise)}
                </AppText>
              </View>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`How to do ${draft.exercise.exercise_name}`}
                onPress={() =>
                  router.push({ pathname: '/exercise/[id]', params: { id: String(draft.exercise.exercise_id) } })
                }
                hitSlop={spacing.xs}
                style={({ pressed }) => [styles.info, { opacity: pressed ? 0.7 : 1 }]}>
                <Ionicons name="information-circle-outline" size={26} color={colors.primary} />
              </Pressable>
            </View>
            {draft.sets.map((set, s) => (
              <SetRow
                key={s}
                name={draft.exercise.exercise_name}
                number={s + 1}
                set={set}
                errors={{
                  reps: errors[fieldKey(e, s, 'reps')],
                  weight: errors[fieldKey(e, s, 'weight')],
                  rpe: errors[fieldKey(e, s, 'rpe')],
                }}
                onChange={(change) => changeSet(e, s, change)}
                fieldRef={(field) => (node) => {
                  const key = fieldKey(e, s, field);
                  if (node) fields.current.set(key, node);
                  else fields.current.delete(key);
                }}
              />
            ))}
            <View style={[styles.row, { gap: spacing.sm }]}>
              <Button title="Add a set" variant="ghost" onPress={() => changeSetCount(e, true)} style={styles.field} />
              {draft.sets.length > 1 ? (
                <Button
                  title="Remove last set"
                  variant="ghost"
                  onPress={() => changeSetCount(e, false)}
                  style={styles.field}
                />
              ) : null}
            </View>
          </Card>
        ))}

        <Card style={{ gap: spacing.md }}>
          <OptionGroup
            label="How hard was the whole workout? (RPE, required)"
            options={RPE_OPTIONS}
            value={rpe}
            onChange={(value) => {
              touch();
              setRpe(value);
              setMessage(null);
            }}
          />
          <AppText variant="caption" color="textMuted">
            1 = very easy, 10 = maximum effort. Your plan gets lighter after 9 or 10.
          </AppText>
          <FormMessage message={message} />
          {notDone > 0 ? (
            <WarningNote
              text={`${notDone === 1 ? '1 set is' : `${notDone} sets are`} not ticked and will be saved as not completed.`}
            />
          ) : null}
          <Button title="Save workout" onPress={save} loading={busy} />
        </Card>
      </Screen>
      {rest.endsAt !== null ? (
        <RestBar key={rest.endsAt} endsAt={rest.endsAt} onSkip={rest.skip} onDone={rest.skip} />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  row: { flexDirection: 'row', alignItems: 'flex-start' },
  field: { flex: 1 },
  info: { width: minTouchSize, height: minTouchSize, alignItems: 'center', justifyContent: 'center' },
  doneColumn: { alignItems: 'center' },
  doneTarget: { width: minTouchSize, height: minTouchSize, alignItems: 'center', justifyContent: 'center' },
  doneBox: { width: 30, height: 30, borderWidth: 2, alignItems: 'center', justifyContent: 'center' },
});
