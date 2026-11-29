import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator } from 'react-native';

import { fieldErrors, toApiError, userMessage } from '@/api/errors';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { FormMessage } from '@/components/form-message';
import { MultiOptionGroup, OptionGroup } from '@/components/option-group';
import { Screen } from '@/components/screen';
import { SelectField } from '@/components/select-field';
import { TextField } from '@/components/text-field';
import {
  checkExerciseForm,
  createCustomExercise,
  EMPTY_EXERCISE_FORM,
  exerciseToForm,
  NAME_MAX,
  saveError,
  TEXT_MAX,
  updateCustomExercise,
  type ExerciseErrors,
  type ExerciseForm,
} from '@/exercises/custom-exercise';
import { getExercise } from '@/exercises/exercise-api';
import { useAppTheme } from '@/hooks/use-app-theme';
import { getMuscleGroups, type MuscleGroup } from '@/library/library-api';
import { capitalize, EQUIPMENT_OPTIONS, LEVEL_OPTIONS } from '@/profile/options';

type Kind = 'compound' | 'bodyweight';
const KIND_OPTIONS: { value: Kind; label: string; hint: string }[] = [
  { value: 'compound', label: 'Compound', hint: 'Works several joints' },
  { value: 'bodyweight', label: 'Body weight', hint: 'No added weight' },
];

type Load =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; groups: MuscleGroup[]; form: ExerciseForm };

/** The muscle groups, and the exercise when one is edited */
async function fetchForm(exerciseId: number | null): Promise<Load> {
  try {
    const [groups, exercise] = await Promise.all([
      getMuscleGroups(),
      exerciseId === null ? Promise.resolve(null) : getExercise(exerciseId),
    ]);
    if (exerciseId !== null && (!exercise || !exercise.is_custom)) {
      return { status: 'error', message: 'Only your own exercises can be changed.' };
    }
    return { status: 'ready', groups, form: exercise ? exerciseToForm(exercise) : EMPTY_EXERCISE_FORM };
  } catch (error) {
    return { status: 'error', message: userMessage(toApiError(error)) };
  }
}

// Own exercise (M-24, FR-P10): add one, for example from a physiotherapist, or change it
export default function ExerciseFormScreen() {
  const { spacing } = useAppTheme();
  const { id } = useLocalSearchParams<{ id?: string }>();
  const exerciseId = id ? Number(id) : null;
  const [load, setLoad] = useState<Load>({ status: 'loading' });
  const [form, setForm] = useState<ExerciseForm>(EMPTY_EXERCISE_FORM);
  const [errors, setErrors] = useState<ExerciseErrors>({});
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let current = true;
    fetchForm(exerciseId).then((next) => {
      if (!current) return;
      setLoad(next);
      if (next.status === 'ready') setForm(next.form);
    });
    return () => {
      current = false;
    };
  }, [exerciseId]);

  function set<K extends keyof ExerciseForm>(key: K, value: ExerciseForm[K]) {
    setForm((now) => ({ ...now, [key]: value }));
    setErrors((now) => ({ ...now, [key]: undefined }));
  }

  async function save() {
    setMessage(null);
    const checked = checkExerciseForm(form);
    if ('errors' in checked) {
      setErrors(checked.errors);
      setMessage('Check the marked fields.');
      return;
    }
    setSaving(true);
    try {
      const exercise =
        exerciseId === null
          ? await createCustomExercise(checked.input)
          : await updateCustomExercise(exerciseId, checked.input);
      if (exerciseId === null) {
        router.replace({ pathname: '/exercise/[id]', params: { id: String(exercise.id) } });
      } else {
        router.back();
      }
    } catch (error) {
      const apiError = toApiError(error);
      const known = saveError(apiError);
      const byField = fieldErrors(apiError) as ExerciseErrors;
      if (known?.field) {
        setErrors({ [known.field]: known.message });
      } else if (known) {
        setMessage(known.message);
      } else if (Object.keys(byField).length > 0) {
        setErrors(byField);
        setMessage('Check the marked fields.');
      } else {
        setMessage(userMessage(apiError));
      }
      setSaving(false);
    }
  }

  if (load.status === 'loading') {
    return (
      <Screen>
        <ActivityIndicator accessibilityLabel="Loading the form" />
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

  const groupOptions = load.groups.map((group) => ({ value: group.id, label: capitalize(group.group_name) }));
  const kinds: Kind[] = [
    ...(form.is_compound ? ['compound' as const] : []),
    ...(form.is_bodyweight ? ['bodyweight' as const] : []),
  ];

  return (
    <Screen>
      <Card style={{ gap: spacing.md }}>
        <TextField
          label="Name"
          value={form.name}
          onChangeText={(value) => set('name', value)}
          error={errors.name}
          maxLength={NAME_MAX}
          placeholder="For example: Band shoulder rotation"
        />
        <SelectField
          label="Main muscle group"
          options={groupOptions}
          value={form.primary_muscle_group_id}
          onChange={(value) => set('primary_muscle_group_id', value)}
          error={errors.primary_muscle_group_id}
        />
        <MultiOptionGroup
          label="Also works (optional)"
          options={groupOptions.filter((option) => option.value !== form.primary_muscle_group_id)}
          values={form.secondary_muscle_group_ids.filter((groupId) => groupId !== form.primary_muscle_group_id)}
          onChange={(values) => set('secondary_muscle_group_ids', values)}
          error={errors.secondary_muscle_group_ids}
        />
      </Card>

      <Card style={{ gap: spacing.md }}>
        <OptionGroup
          label="Difficulty"
          options={LEVEL_OPTIONS}
          value={form.difficulty_level}
          onChange={(value) => set('difficulty_level', value)}
          error={errors.difficulty_level}
        />
        <OptionGroup
          label="Equipment"
          options={EQUIPMENT_OPTIONS}
          value={form.equipment}
          onChange={(value) => set('equipment', value)}
          error={errors.equipment}
        />
        <MultiOptionGroup
          label="Type (optional)"
          options={KIND_OPTIONS}
          values={kinds}
          onChange={(values) => {
            set('is_compound', values.includes('compound'));
            set('is_bodyweight', values.includes('bodyweight'));
          }}
        />
      </Card>

      <Card style={{ gap: spacing.md }}>
        <TextField
          label="Description (optional)"
          value={form.description}
          onChangeText={(value) => set('description', value)}
          error={errors.description}
          maxLength={TEXT_MAX}
          multiline
        />
        <TextField
          label="How to do it (optional)"
          value={form.instruction}
          onChangeText={(value) => set('instruction', value)}
          error={errors.instruction}
          helper="One sentence per step, for example the advice of your physiotherapist."
          maxLength={TEXT_MAX}
          multiline
        />
      </Card>

      <FormMessage message={message} />
      <Button title={exerciseId === null ? 'Add exercise' : 'Save changes'} onPress={save} loading={saving} />
    </Screen>
  );
}
