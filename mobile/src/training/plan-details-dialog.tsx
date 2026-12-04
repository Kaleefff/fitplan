import { useState } from 'react';
import { View } from 'react-native';

import { fieldErrors, toApiError, userMessage } from '@/api/errors';
import { Button } from '@/components/button';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { TextField } from '@/components/text-field';
import { useAppTheme } from '@/hooks/use-app-theme';
import { GOAL_OPTIONS } from '@/profile/options';
import { PLAN_NAME_MAX } from '@/training/day-form';
import { updatePlanDetails, type TrainingPlan, type TrainingPlanPatch } from '@/training/training-api';

type PlanDetailsDialogProps = {
  plan: TrainingPlan;
  onSaved: (plan: TrainingPlan) => void;
  onClose: () => void;
  /** The plan changed under the user (ended or gone): load it again */
  onStale: () => void;
};

/** Name and goal of a draft or active plan (FR-P16); sets and reps stay as they are */
export function PlanDetailsDialog({ plan, onSaved, onClose, onStale }: PlanDetailsDialogProps) {
  const { spacing } = useAppTheme();
  const [name, setName] = useState(plan.plan_name);
  const [goal, setGoal] = useState(plan.goal);
  const [error, setError] = useState<string | undefined>(undefined);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save() {
    const trimmed = name.trim();
    if (!trimmed) {
      setError('Enter a name.');
      return;
    }
    if (trimmed.length > PLAN_NAME_MAX) {
      setError(`At most ${PLAN_NAME_MAX} characters.`);
      return;
    }
    const changes: TrainingPlanPatch = {};
    if (trimmed !== plan.plan_name) changes.plan_name = trimmed;
    if (goal !== plan.goal) changes.goal = goal;
    if (Object.keys(changes).length === 0) {
      onClose();
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      onSaved(await updatePlanDetails(plan.id, changes));
    } catch (saveError) {
      const apiError = toApiError(saveError);
      if (apiError.status === 409 || apiError.status === 404) {
        setMessage('This plan can no longer be changed. Your plans have been loaded again.');
        onStale();
      } else {
        const byField = fieldErrors(apiError);
        if (byField.plan_name) setError(byField.plan_name);
        else setMessage(userMessage(apiError));
      }
      setBusy(false);
    }
  }

  return (
    <Dialog
      visible
      title="Plan name and goal"
      onClose={onClose}
      footer={
        <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
          <Button title="Save" onPress={save} loading={busy} />
          <Button title="Cancel" variant="ghost" onPress={onClose} disabled={busy} />
        </View>
      }>
      <FormMessage message={message} />
      <TextField
        label="Plan name"
        value={name}
        onChangeText={(value) => {
          setName(value);
          setError(undefined);
        }}
        error={error}
        maxLength={PLAN_NAME_MAX}
      />
      <OptionGroup label="Goal" options={GOAL_OPTIONS} value={goal} onChange={setGoal} />
    </Dialog>
  );
}
