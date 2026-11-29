import Ionicons from '@expo/vector-icons/Ionicons';
import { router, useFocusEffect } from 'expo-router';
import { memo, useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, StyleSheet, View } from 'react-native';

import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { SelectField } from '@/components/select-field';
import { TextField } from '@/components/text-field';
import { CustomBadge } from '@/exercises/custom-badge';
import { exerciseTags, musclesOf, type Exercise } from '@/exercises/exercise-api';
import { useAppTheme } from '@/hooks/use-app-theme';
import {
  countText,
  getMuscleGroups,
  listExercises,
  queryKey,
  type DifficultyLevel,
  type ExerciseFilters,
  type MuscleGroup,
} from '@/library/library-api';
import { usePagedList } from '@/library/use-paged-list';
import { capitalize } from '@/profile/options';
import { minTouchSize } from '@/theme/tokens';

const SHOW_OPTIONS: { value: 'all' | 'mine'; label: string }[] = [
  { value: 'all', label: 'All exercises' },
  { value: 'mine', label: 'My exercises' },
];

const DIFFICULTY_OPTIONS: { value: DifficultyLevel | 'all'; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'beginner', label: 'Beginner' },
  { value: 'intermediate', label: 'Intermediate' },
  { value: 'advanced', label: 'Advanced' },
];

// One row per exercise; memo keeps rows that did not change from rendering again while scrolling
const ExerciseRow = memo(function ExerciseRow({ exercise }: { exercise: Exercise }) {
  const { colors, radius, spacing } = useAppTheme();
  const main = musclesOf(exercise).main.join(', ');
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${exercise.name}${exercise.is_custom ? ', my exercise' : ''}, ${main}, ${exerciseTags(exercise)}`}
      accessibilityHint="Opens how to do it"
      onPress={() => router.push({ pathname: '/exercise/[id]', params: { id: String(exercise.id) } })}
      style={({ pressed }) => [
        styles.row,
        {
          backgroundColor: colors.surface,
          borderColor: colors.border,
          borderRadius: radius.md,
          padding: spacing.md,
          gap: spacing.sm,
          opacity: pressed ? 0.7 : 1,
        },
      ]}>
      <View style={[styles.fill, { gap: spacing.xs }]}>
        <AppText variant="bodyStrong">{exercise.name}</AppText>
        {exercise.is_custom ? <CustomBadge /> : null}
        {main ? <AppText color="textMuted">{main}</AppText> : null}
        <AppText variant="caption" color="textMuted">
          {exerciseTags(exercise)}
        </AppText>
      </View>
      <Ionicons name="chevron-forward" size={20} color={colors.textMuted} />
    </Pressable>
  );
});

// Exercise library (M-09, FR-P8): search and filters, loaded page by page while scrolling
export default function ExerciseLibraryScreen() {
  const { colors, spacing } = useAppTheme();
  const [text, setText] = useState('');
  const [difficulty, setDifficulty] = useState<DifficultyLevel | 'all'>('all');
  const [muscleGroupId, setMuscleGroupId] = useState(0);
  const [groups, setGroups] = useState<MuscleGroup[] | null>(null);
  const [show, setShow] = useState<'all' | 'mine'>('all');
  // Raised when the screen comes back, so an exercise added or changed meanwhile is listed
  const [visit, setVisit] = useState(0);
  useFocusEffect(useCallback(() => setVisit((n) => n + 1), []));

  useEffect(() => {
    let current = true;
    getMuscleGroups()
      .then((list) => current && setGroups(list))
      .catch(() => current && setGroups([]));
    return () => {
      current = false;
    };
  }, []);

  const filters: ExerciseFilters = {
    q: text.trim(),
    muscleGroupId: muscleGroupId || null,
    difficulty: difficulty === 'all' ? null : difficulty,
    customOnly: show === 'mine',
  };
  const key = queryKey({ ...filters, visit });
  const fetchPage = useCallback((offset: number) => listExercises(JSON.parse(key) as ExerciseFilters, offset), [key]);
  const list = usePagedList(key, fetchPage);

  const groupOptions = [
    { value: 0, label: 'All muscle groups' },
    ...(groups ?? []).map((group) => ({ value: group.id, label: capitalize(group.group_name) })),
  ];

  const header = (
    <View style={{ gap: spacing.md, paddingBottom: spacing.md }}>
      <Button title="Add your own exercise" variant="secondary" onPress={() => router.push('/exercise-form')} />
      <OptionGroup label="Show" options={SHOW_OPTIONS} value={show} onChange={setShow} />
      <TextField
        label="Find an exercise"
        value={text}
        onChangeText={setText}
        placeholder="For example: squat"
        autoCorrect={false}
        returnKeyType="search"
      />
      {groups && groups.length > 0 ? (
        <SelectField label="Muscle group" options={groupOptions} value={muscleGroupId} onChange={setMuscleGroupId} />
      ) : null}
      <OptionGroup label="Difficulty" options={DIFFICULTY_OPTIONS} value={difficulty} onChange={setDifficulty} />
      {list.status === 'loading' && list.items.length > 0 ? <ActivityIndicator accessibilityLabel="Searching" /> : null}
      {list.status === 'ready' ? (
        <AppText variant="caption" color="textMuted" accessibilityLiveRegion="polite">
          {countText(list.total, 'exercise', 'exercises')}
        </AppText>
      ) : null}
    </View>
  );

  return (
    <FlatList
      testID="exercise-list"
      style={{ backgroundColor: colors.background }}
      contentContainerStyle={{ padding: spacing.lg, gap: spacing.sm }}
      data={list.items}
      keyExtractor={(item) => String(item.id)}
      renderItem={({ item }) => <ExerciseRow exercise={item} />}
      ListHeaderComponent={header}
      ListEmptyComponent={
        list.status === 'loading' ? (
          <ActivityIndicator accessibilityLabel="Loading exercises" />
        ) : list.status === 'error' ? (
          <View style={{ gap: spacing.sm }}>
            <FormMessage message={list.message} />
            <Button title="Try again" variant="secondary" onPress={list.retry} />
          </View>
        ) : (
          <AppText color="textMuted">
            {show === 'mine' && !filters.q && !filters.muscleGroupId && !filters.difficulty
              ? 'You have no own exercises yet. Add one, for example from your physiotherapist.'
              : 'No exercise matches. Try another name or filter.'}
          </AppText>
        )
      }
      ListFooterComponent={
        list.loadingMore ? (
          <ActivityIndicator accessibilityLabel="Loading more exercises" />
        ) : list.message ? (
          <View style={{ gap: spacing.sm }}>
            <FormMessage message={list.message} />
            <Button title="Load more" variant="secondary" onPress={list.loadMore} />
          </View>
        ) : undefined
      }
      onEndReached={list.loadMore}
      onEndReachedThreshold={0.5}
      // Smooth scrolling of long lists: a few screens are kept rendered, the rest is recycled
      initialNumToRender={10}
      maxToRenderPerBatch={10}
      windowSize={7}
      removeClippedSubviews
      keyboardShouldPersistTaps="handled"
      keyboardDismissMode="on-drag"
    />
  );
}

const styles = StyleSheet.create({
  row: { minHeight: minTouchSize, flexDirection: 'row', alignItems: 'center', borderWidth: 1 },
  fill: { flex: 1 },
});
