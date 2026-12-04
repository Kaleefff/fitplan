import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';

import { toApiError, userMessage, type ApiError } from '@/api/errors';
import { useSession } from '@/auth/session';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { Screen } from '@/components/screen';
import { useAppTheme } from '@/hooks/use-app-theme';
import { DayEditor } from '@/training/day-editor';
import {
  checkDay,
  dayOfSession,
  dayTitle,
  emptyDay,
  firstFreeDay,
  hasErrors,
  MAX_DAYS,
  planSaveMessage,
  rowsChanged,
  toMergeInputs,
  toPlannedSession,
  type DayErrors,
  type DayForm,
} from '@/training/day-form';
import {
  addSession,
  deleteSession,
  getPlan,
  replaceSessionExercises,
  updateSession,
  type TrainingPlan,
  type TrainingSessionPatch,
} from '@/training/training-api';

const NO_ERRORS: DayErrors = { byRow: {} };
const WEEK = [1, 2, 3, 4, 5, 6, 7];
const ENDED = 'This plan has ended, so it can no longer be changed.';

type Load = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; plan: TrainingPlan };

/** The plan, or why its day cannot be edited */
async function fetchPlan(planId: number, sessionId: number | null): Promise<Load> {
  try {
    const plan = await getPlan(planId);
    if (!plan) return { status: 'error', message: 'This plan was not found.' };
    if (plan.status === 'archived') return { status: 'error', message: ENDED };
    if (sessionId !== null && !plan.sessions.some((s) => s.id === sessionId)) {
      return { status: 'error', message: 'This training day is no longer in your plan.' };
    }
    if (sessionId === null && plan.sessions.length >= MAX_DAYS) {
      return { status: 'error', message: `A plan has at most ${MAX_DAYS} training days.` };
    }
    return { status: 'ready', plan };
  } catch (error) {
    return { status: 'error', message: userMessage(toApiError(error)) };
  }
}

function startForm(plan: TrainingPlan, sessionId: number | null): DayForm {
  const session = plan.sessions.find((s) => s.id === sessionId);
  return session ? dayOfSession(session) : emptyDay(firstFreeDay(plan.sessions.map((s) => s.day_of_week)));
}

// A training day of a draft or active plan (M-25, FR-P16): add one, change its exercises, rename,
// move or delete it
export default function PlanSessionScreen() {
  const { spacing } = useAppTheme();
  const { profile } = useSession();
  const params = useLocalSearchParams<{ planId: string; sessionId?: string }>();
  const planId = Number(params.planId);
  const sessionId = params.sessionId ? Number(params.sessionId) : null;
  const [load, setLoad] = useState<Load>({ status: 'loading' });
  const [form, setForm] = useState<DayForm | null>(null);
  const [errors, setErrors] = useState<DayErrors>(NO_ERRORS);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    let current = true;
    fetchPlan(planId, sessionId).then((next) => {
      if (!current) return;
      setLoad(next);
      if (next.status === 'ready') setForm(startForm(next.plan, sessionId));
    });
    return () => {
      current = false;
    };
  }, [planId, sessionId]);

  if (load.status === 'loading' || (load.status === 'ready' && !form)) {
    return (
      <Screen>
        <ActivityIndicator accessibilityLabel="Loading the training day" />
      </Screen>
    );
  }
  if (load.status === 'error') {
    return (
      <Screen>
        <FormMessage message={load.message} />
        <Button title="Back" variant="secondary" onPress={() => router.back()} />
      </Screen>
    );
  }

  const { plan } = load;
  const day = form!;
  const session = plan.sessions.find((s) => s.id === sessionId) ?? null;
  const freeDays = WEEK.filter((d) => !plan.sessions.some((s) => s.id !== sessionId && s.day_of_week === d));

  /** A 409 is an ended plan, the last day or a weekday taken meanwhile: the plan as it is now tells which */
  async function conflictMessage(otherwise: string): Promise<string> {
    const fresh = await getPlan(plan.id).catch(() => null);
    return !fresh || fresh.status === 'archived' ? ENDED : otherwise;
  }

  async function failed(error: unknown, otherwise409: string, saved: string | null) {
    const apiError: ApiError = toApiError(error);
    let text: string;
    if (apiError.status === 409) text = await conflictMessage(otherwise409);
    else if (apiError.status === 404) text = 'This training day is no longer in your plan.';
    else text = planSaveMessage(apiError, [day]) ?? userMessage(apiError);
    setMessage(saved ? `${saved} ${text}` : text);
    setBusy(false);
  }

  async function save() {
    const found = checkDay(day, session !== null);
    setErrors(found);
    if (hasErrors(found)) {
      setMessage('Check the marked fields.');
      return;
    }
    setMessage(null);
    setBusy(true);
    if (!session) {
      try {
        await addSession(plan.id, toPlannedSession(day));
        router.back();
      } catch (error) {
        await failed(error, 'That weekday is already used by another day of this plan. Choose another one.', null);
      }
      return;
    }
    // The name and weekday first: a weekday taken meanwhile then changes nothing
    const patch: TrainingSessionPatch = {};
    if (day.name.trim() !== session.session_name) patch.session_name = day.name.trim();
    if (day.day !== session.day_of_week) patch.day_of_week = day.day!;
    let patched = false;
    try {
      if (Object.keys(patch).length > 0) {
        await updateSession(session.id, patch);
        patched = true;
      }
      if (rowsChanged(dayOfSession(session).rows, day.rows)) {
        await replaceSessionExercises(session.id, toMergeInputs(day.rows));
      }
      router.back();
    } catch (error) {
      await failed(
        error,
        'That weekday is already used by another day of this plan. Choose another one.',
        patched ? 'The name and weekday are saved, the exercises are not:' : null,
      );
    }
  }

  async function remove() {
    if (!session) return;
    setConfirmDelete(false);
    setBusy(true);
    try {
      await deleteSession(session.id);
      router.back();
    } catch (error) {
      await failed(error, 'This is the only training day of the plan, so it cannot be deleted.', null);
    }
  }

  return (
    <Screen>
      <View style={{ gap: spacing.xs }}>
        <AppText variant="title">{plan.plan_name}</AppText>
        <AppText color="textMuted">
          {plan.status === 'draft'
            ? 'Draft · not started yet'
            : 'Current plan · changes apply from your next workout; logged workouts stay as they are.'}
        </AppText>
      </View>

      <DayEditor
        title={session ? dayTitle(day) : 'New training day'}
        form={day}
        onChange={(next) => {
          setForm(next);
          setErrors(NO_ERRORS);
        }}
        errors={errors}
        freeDays={freeDays}
        goal={plan.goal}
        level={profile?.experience_level ?? plan.experience_level}
      />

      <FormMessage message={message} />
      <Button title={session ? 'Save changes' : 'Add this day'} onPress={save} loading={busy} />
      {session && plan.sessions.length > 1 ? (
        <Button title="Delete this day" variant="ghost" onPress={() => setConfirmDelete(true)} disabled={busy} />
      ) : null}
      {session && plan.sessions.length === 1 ? (
        <AppText variant="caption" color="textMuted">
          The only training day of a plan cannot be deleted.
        </AppText>
      ) : null}

      <Dialog
        visible={confirmDelete}
        title={`Delete ${session?.session_name ?? 'this day'}?`}
        onClose={() => setConfirmDelete(false)}
        footer={
          <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
            <Button title="Delete" variant="danger" onPress={remove} />
            <Button title="Keep it" variant="ghost" onPress={() => setConfirmDelete(false)} />
          </View>
        }>
        <AppText>Its exercises leave the plan. Workouts you already logged stay in your history.</AppText>
      </Dialog>
    </Screen>
  );
}
