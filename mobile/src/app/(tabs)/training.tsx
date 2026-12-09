import { router, useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';

import { toApiError, userMessage } from '@/api/errors';
import { useSession } from '@/auth/session';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { Screen } from '@/components/screen';
import { useAppTheme } from '@/hooks/use-app-theme';
import { GenerateForm } from '@/training/generate-form';
import { ExerciseEditor } from '@/training/exercise-editor';
import { PlanDetailsDialog } from '@/training/plan-details-dialog';
import { describeSettings } from '@/training/plan-labels';
import { PlanView } from '@/training/plan-view';
import { SPLIT_WEEKDAYS } from '@/training/schedule';
import { ScheduleEditor } from '@/training/schedule-editor';
import {
  acceptPlan,
  getActivePlan,
  getDraftPlan,
  getNextSession,
  weekdaysOf,
  withExercise,
  type NextSession,
  type PlanSettings,
  type SessionExercise,
  type TrainingPlan,
} from '@/training/training-api';
import { formatDate, formatDayAndDate } from '@/utils/dates';
import { workoutDraft } from '@/workout/workout-draft';

type Plans = { active: TrainingPlan | null; draft: TrainingPlan | null; next: NextSession | null };

const openExercise = (exerciseId: number) =>
  router.push({ pathname: '/exercise/[id]', params: { id: String(exerciseId) } });
const startWorkout = (sessionId: number) =>
  router.push({ pathname: '/workout', params: { sessionId: String(sessionId) } });
const buildPlan = () => router.push('/plan-builder');
/** A day of the plan; without a session id a new day is added */
const editDay = (planId: number, sessionId?: number) =>
  router.push({
    pathname: '/plan-session',
    params: sessionId ? { planId: String(planId), sessionId: String(sessionId) } : { planId: String(planId) },
  });
type LoadState = { status: 'loading' } | { status: 'error'; message: string } | ({ status: 'ready' } & Plans);

// Training plan (M-10): generate a draft, review it day by day and accept it (FR-P1, P3, P7)
export default function TrainingScreen() {
  const { spacing } = useAppTheme();
  const { profile } = useSession();
  const [state, setState] = useState<LoadState>({ status: 'loading' });
  /** Weekdays the open generation form starts with; null when the form is closed */
  const [formDays, setFormDays] = useState<number[] | null>(null);
  const [editingDays, setEditingDays] = useState(false);
  /** The planned exercise whose editor is open */
  const [editingExercise, setEditingExercise] = useState<SessionExercise | null>(null);
  const [showing, setShowing] = useState<'draft' | 'active'>('draft');
  const [message, setMessage] = useState<string | null>(null);
  const [accepting, setAccepting] = useState(false);
  const [editingDetails, setEditingDetails] = useState(false);
  /** Sessions with a workout left half-way (kept on the phone) */
  const [inProgress, setInProgress] = useState<number[]>([]);

  const load = useCallback(async () => {
    try {
      const [active, draft] = await Promise.all([getActivePlan(), getDraftPlan()]);
      const next = active ? await getNextSession() : null;
      setInProgress(active ? await workoutDraft.inProgress(active.sessions.map((s) => s.id)) : []);
      setState({ status: 'ready', active, draft, next });
    } catch (error) {
      setState({ status: 'error', message: userMessage(toApiError(error)) });
    }
  }, []);

  // Reloads whenever the tab is opened: a draft may come from Settings, a workout may change the plan
  useFocusEffect(
    useCallback(() => {
      load();
    }, [load]),
  );

  if (state.status === 'loading') {
    return (
      <Screen>
        <ActivityIndicator accessibilityLabel="Loading your plan" />
      </Screen>
    );
  }
  if (state.status === 'error') {
    return (
      <Screen>
        <FormMessage message={state.message} />
        <Button title="Try again" onPress={load} />
      </Screen>
    );
  }

  const { active, draft, next } = state;
  const settings: PlanSettings | null = profile
    ? { goal: profile.goal, experience_level: profile.experience_level, equipment: profile.equipment }
    : null;

  if (formDays || (!active && !draft)) {
    return (
      <Screen>
        {!active && !draft ? (
          <Card>
            <AppText variant="title">Create your training plan</AppText>
            <AppText color="textMuted">
              Choose the days you can train. Your goal, experience and equipment come from your profile. You review the
              plan before it starts.
            </AppText>
            <Button title="Build your own plan" variant="secondary" onPress={buildPlan} />
          </Card>
        ) : null}
        <GenerateForm
          settings={settings}
          initialWeekdays={formDays ?? SPLIT_WEEKDAYS[3]}
          replacesCustomDraft={draft?.source === 'custom'}
          onGenerated={(plan, notice) => {
            setState({ status: 'ready', active, draft: plan, next });
            setShowing('draft');
            setFormDays(null);
            setEditingDays(false);
            setMessage(notice);
          }}
          onCancel={active || draft ? () => setFormDays(null) : undefined}
        />
        <Button title="Exercise library" variant="ghost" onPress={() => router.push('/exercises')} />
      </Screen>
    );
  }

  async function accept(plan: TrainingPlan) {
    setAccepting(true);
    setMessage(null);
    try {
      const accepted = await acceptPlan(plan.id);
      setState({ status: 'ready', active: accepted, draft: null, next: await getNextSession().catch(() => null) });
      setMessage(`Your plan has started. It runs until ${formatDate(accepted.end_date!)}.`);
    } catch (error) {
      const apiError = toApiError(error);
      setMessage(
        apiError.status === 409 || apiError.status === 404
          ? 'This draft can no longer be accepted. Generate the plan again.'
          : apiError.details.some((detail) => detail.code === 'empty_plan')
            ? 'A training day of this draft has no exercises. Add exercises to it or delete the day, then accept.'
            : userMessage(apiError),
      );
      load();
    } finally {
      setAccepting(false);
    }
  }

  const plan = showing === 'draft' && draft ? draft : (active ?? draft)!;
  const isDraft = plan.status === 'draft';
  const isOwn = plan.source === 'custom';
  const openForm = () => setFormDays([...weekdaysOf(plan)].sort((a, b) => a - b));

  function detailsSaved(saved: TrainingPlan) {
    setEditingDetails(false);
    setMessage('Plan name and goal saved.');
    setState({
      status: 'ready',
      active: active && saved.id === active.id ? saved : active,
      draft: draft && saved.id === draft.id ? saved : draft,
      next,
    });
  }

  function daysSaved(saved: TrainingPlan) {
    setEditingDays(false);
    setMessage('Training days saved.');
    if (active && saved.id === active.id) {
      setState({ status: 'ready', active: saved, draft, next });
      load(); // the next workout moves with the days
    } else {
      setState({ status: 'ready', active, draft: saved, next });
    }
  }

  function exerciseSaved(updated: SessionExercise, text: string) {
    setEditingExercise(null);
    setMessage(text);
    setState({
      status: 'ready',
      active: active && plan.id === active.id ? withExercise(active, updated) : active,
      draft: draft && plan.id === draft.id ? withExercise(draft, updated) : draft,
      next,
    });
  }

  return (
    <Screen>
      <FormMessage message={message} tone="info" />

      {active && draft ? (
        <OptionGroup
          label="Show"
          options={[
            { value: 'draft' as const, label: 'New draft' },
            { value: 'active' as const, label: 'Current plan' },
          ]}
          value={isDraft ? 'draft' : 'active'}
          onChange={(next) => {
            setShowing(next);
            setEditingDays(false);
          }}
        />
      ) : null}

      <Card>
        <AppText variant="title">{plan.plan_name}</AppText>
        <AppText color="textMuted">
          {isDraft
            ? 'Draft · not started yet'
            : `Active · ${formatDate(plan.start_date!)} – ${formatDate(plan.end_date!)}`}
        </AppText>
        <AppText variant="caption" color="textMuted">
          {isOwn ? 'Built by you · ' : ''}
          {describeSettings(plan)}
        </AppText>
        {isDraft ? (
          <View style={{ gap: spacing.sm }}>
            {active ? (
              <AppText variant="caption" color="textMuted">
                Accepting it replaces your current plan.
              </AppText>
            ) : null}
            <Button title="Accept plan" onPress={() => accept(plan)} loading={accepting} />
            <Button
              title={isOwn ? 'Generate a plan instead' : 'Generate again'}
              variant="secondary"
              onPress={openForm}
            />
          </View>
        ) : (
          <Button title="Generate a new plan" variant="secondary" onPress={openForm} />
        )}
        <Button title="Build your own plan" variant="ghost" onPress={buildPlan} />
        <Button title="Edit name and goal" variant="ghost" onPress={() => setEditingDetails(true)} />
        {/* With 7 sessions every weekday is used, so there is nothing to move */}
        {!editingDays && plan.sessions.length < 7 ? (
          <Button title="Change training days" variant="ghost" onPress={() => setEditingDays(true)} />
        ) : null}
      </Card>

      {editingDetails ? (
        <PlanDetailsDialog
          key={plan.id}
          plan={plan}
          onSaved={detailsSaved}
          onClose={() => setEditingDetails(false)}
          onStale={() => {
            setEditingDetails(false);
            load();
          }}
        />
      ) : null}

      {editingDays ? (
        <ScheduleEditor plan={plan} onSaved={daysSaved} onCancel={() => setEditingDays(false)} onFailed={load} />
      ) : null}

      {!isDraft && next ? (
        <Card>
          <AppText variant="caption" color="textMuted">
            Next workout
          </AppText>
          <AppText variant="title">{next.session.session_name}</AppText>
          <AppText color="textMuted">{formatDayAndDate(next.date)}</AppText>
          <Button
            title={inProgress.includes(next.session.id) ? 'Continue workout' : 'Start workout'}
            onPress={() => startWorkout(next.session.id)}
          />
        </Card>
      ) : null}

      {editingExercise ? (
        <ExerciseEditor
          key={editingExercise.id}
          exercise={editingExercise}
          onClose={() => setEditingExercise(null)}
          onSaved={exerciseSaved}
          onStale={load}
        />
      ) : null}

      <PlanView
        key={plan.id}
        plan={plan}
        onExerciseInfo={(exercise) => openExercise(exercise.exercise_id)}
        onExerciseEdit={(exercise) => {
          setMessage(null);
          setEditingExercise(exercise);
        }}
        sessionActions={(session) => (
          <View style={{ gap: spacing.sm }}>
            {isDraft ? null : (
              <Button
                title={inProgress.includes(session.id) ? 'Continue this workout' : 'Start this workout'}
                variant="secondary"
                onPress={() => startWorkout(session.id)}
              />
            )}
            <Button
              title="Edit this day"
              variant="ghost"
              accessibilityLabel={`Edit ${session.session_name}`}
              onPress={() => editDay(plan.id, session.id)}
            />
          </View>
        )}
      />
      {plan.sessions.length < 7 ? (
        <Button title="Add a training day" variant="secondary" onPress={() => editDay(plan.id)} />
      ) : null}
      <Button title="Exercise library" variant="ghost" onPress={() => router.push('/exercises')} />
    </Screen>
  );
}
