import { router } from 'expo-router';
import { useCallback, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { TextField } from '@/components/text-field';
import { CustomBadge } from '@/exercises/custom-badge';
import { exerciseTags, musclesOf, type Exercise } from '@/exercises/exercise-api';
import { useAppTheme } from '@/hooks/use-app-theme';
import { listExercises, queryKey, type ExerciseFilters } from '@/library/library-api';
import { usePagedList } from '@/library/use-paged-list';
import { minTouchSize } from '@/theme/tokens';

const SHOW_OPTIONS: { value: 'all' | 'mine'; label: string }[] = [
  { value: 'all', label: 'All exercises' },
  { value: 'mine', label: 'My exercises' },
];

function PickRow({ exercise, onPress }: { exercise: Exercise; onPress: () => void }) {
  const { colors, radius, spacing } = useAppTheme();
  const main = musclesOf(exercise).main.join(', ');
  const tags = exerciseTags(exercise);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${exercise.name}${exercise.is_custom ? ', my exercise' : ''}${main ? `, ${main}` : ''}, ${tags}`}
      accessibilityHint="Adds it to the training day"
      onPress={onPress}
      style={({ pressed }) => [
        styles.row,
        { borderColor: colors.border, borderRadius: radius.md, padding: spacing.md, opacity: pressed ? 0.7 : 1 },
      ]}>
      <AppText variant="bodyStrong">{exercise.name}</AppText>
      {exercise.is_custom ? <CustomBadge /> : null}
      <AppText variant="caption" color="textMuted">
        {main ? `${main} · ` : ''}
        {tags}
      </AppText>
    </Pressable>
  );
}

type ExercisePickerProps = {
  /** Exercises already in the day: an exercise is planned at most once a day (algorithms.md 13.1) */
  excludeIds: number[];
  onPick: (exercise: Exercise) => void;
  onClose: () => void;
};

/** Library and own exercises to add to a training day (FR-P11), searched by name page by page */
export function ExercisePicker({ excludeIds, onPick, onClose }: ExercisePickerProps) {
  const { spacing } = useAppTheme();
  const [text, setText] = useState('');
  const [show, setShow] = useState<'all' | 'mine'>('all');
  const filters: ExerciseFilters = {
    q: text.trim(),
    muscleGroupId: null,
    difficulty: null,
    customOnly: show === 'mine',
  };
  const key = queryKey(filters);
  const fetchPage = useCallback((offset: number) => listExercises(JSON.parse(key) as ExerciseFilters, offset), [key]);
  const list = usePagedList(key, fetchPage);
  const items = list.items.filter((exercise) => !excludeIds.includes(exercise.id));

  return (
    <Dialog
      visible
      title="Add an exercise"
      onClose={onClose}
      footer={
        <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
          <Button
            title="Create your own exercise"
            variant="secondary"
            onPress={() => {
              onClose();
              router.push('/exercise-form');
            }}
          />
          <Button title="Cancel" variant="ghost" onPress={onClose} />
        </View>
      }>
      <OptionGroup label="Show" options={SHOW_OPTIONS} value={show} onChange={setShow} />
      <TextField
        label="Find an exercise"
        value={text}
        onChangeText={setText}
        placeholder="For example: squat"
        autoCorrect={false}
        returnKeyType="search"
      />
      {list.status === 'loading' ? <ActivityIndicator accessibilityLabel="Loading exercises" /> : null}
      {list.status === 'error' ? (
        <>
          <FormMessage message={list.message} />
          <Button title="Try again" variant="secondary" onPress={list.retry} />
        </>
      ) : null}
      {list.status === 'ready' && items.length === 0 ? (
        <AppText color="textMuted">
          {show === 'mine' && !filters.q
            ? 'You have no own exercises yet, or they are all in this day.'
            : 'No exercise matches. Try another name.'}
        </AppText>
      ) : null}
      {list.status !== 'error'
        ? items.map((exercise) => <PickRow key={exercise.id} exercise={exercise} onPress={() => onPick(exercise)} />)
        : null}
      {list.loadingMore ? <ActivityIndicator accessibilityLabel="Loading more exercises" /> : null}
      {list.status === 'ready' && list.message ? <FormMessage message={list.message} /> : null}
      {list.status === 'ready' && !list.loadingMore && list.items.length < list.total ? (
        <Button title="Show more" variant="ghost" onPress={list.loadMore} />
      ) : null}
    </Dialog>
  );
}

const styles = StyleSheet.create({
  row: { minHeight: minTouchSize, borderWidth: 1, gap: 2 },
});
