import { randomUUID } from 'expo-crypto';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { toApiError, userMessage } from '@/api/errors';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { FormMessage } from '@/components/form-message';
import { getActiveDietPlan } from '@/diet/diet-api';
import { useAppTheme } from '@/hooks/use-app-theme';
import {
  createNutritionLog,
  defaultMealType,
  getSuggestions,
  logErrorMessage,
  logOfSuggestion,
  mealTypeLabel,
  rounded,
  suggestionKey,
  type DailySummary,
  type Suggestion,
  type SuggestionList,
} from '@/nutrition/nutrition-api';
import { isoDate } from '@/utils/dates';

type Load =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  /** null: no active diet plan, so nothing to suggest */
  | { status: 'ready'; list: SuggestionList | null };

async function fetchSuggestions(): Promise<Load> {
  try {
    return { status: 'ready', list: await getSuggestions() };
  } catch (error) {
    return { status: 'error', message: userMessage(toApiError(error)) };
  }
}

type SuggestionsCardProps = {
  /** Today's summary; each new one (after a log or a delete) loads the suggestions again */
  summary: DailySummary;
  onLogged: (name: string) => void;
};

function SuggestionRow({
  suggestion,
  busy,
  disabled,
  onAdd,
}: {
  suggestion: Suggestion;
  busy: boolean;
  disabled: boolean;
  onAdd: () => void;
}) {
  const { spacing } = useAppTheme();
  const { nutrition } = suggestion;
  return (
    <View style={[styles.row, { gap: spacing.md }]}>
      <View style={[styles.fill, { gap: spacing.xs }]}>
        <AppText variant="bodyStrong">{suggestion.name}</AppText>
        <AppText variant="caption" color="textMuted">
          {suggestion.kind === 'planned_meal' ? 'From your plan · ' : ''}
          {rounded(suggestion.grams)} g · {Math.round(nutrition.kcal)} kcal · P {rounded(nutrition.protein)} g · F{' '}
          {rounded(nutrition.fat)} g · C {rounded(nutrition.carbs)} g
        </AppText>
      </View>
      <Button
        title="Add"
        variant="secondary"
        onPress={onAdd}
        loading={busy}
        disabled={disabled}
        accessibilityLabel={`Add ${suggestion.name}, ${rounded(suggestion.grams)} g, ${Math.round(nutrition.kcal)} kcal`}
      />
    </View>
  );
}

// Meal suggestions (M-16, FR-N5): what brings today to its remaining targets; one tap logs one
export function SuggestionsCard({ summary, onLogged }: SuggestionsCardProps) {
  const { spacing } = useAppTheme();
  const [load, setLoad] = useState<Load>({ status: 'loading' });
  const [adding, setAdding] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  // One client_uuid per suggestion until it is logged: a retry after a lost answer logs it once
  const uuids = useRef(new Map<string, string>());

  useEffect(() => {
    let current = true;
    fetchSuggestions().then((next) => current && setLoad(next));
    return () => {
      current = false;
    };
  }, [summary]);

  async function add(suggestion: Suggestion) {
    const key = suggestionKey(suggestion);
    setAdding(key);
    setMessage(null);
    try {
      const plan = suggestion.kind === 'planned_meal' ? await getActiveDietPlan() : null;
      const log = logOfSuggestion(suggestion, plan);
      if (!log) {
        setMessage('This suggestion is no longer in your plan. The list has been loaded again.');
        setLoad(await fetchSuggestions());
        return;
      }
      if (!uuids.current.has(key)) uuids.current.set(key, randomUUID());
      await createNutritionLog({
        ...log,
        client_uuid: uuids.current.get(key),
        log_date: isoDate(),
        hunger_level_before: null,
        hunger_level_after: null,
      });
      uuids.current.delete(key);
      onLogged(suggestion.name);
    } catch (error) {
      setMessage(logErrorMessage(toApiError(error)));
    } finally {
      setAdding(null);
    }
  }

  if (load.status === 'ready' && load.list === null) {
    return null;
  }

  return (
    <Card style={{ gap: spacing.md }}>
      <AppText variant="title">Suggestions for today</AppText>
      {load.status === 'loading' ? <ActivityIndicator accessibilityLabel="Loading suggestions" /> : null}
      {load.status === 'error' ? (
        <>
          <AppText color="textMuted">{load.message}</AppText>
          <Button
            title="Try again"
            variant="secondary"
            onPress={() => {
              setLoad({ status: 'loading' });
              fetchSuggestions().then(setLoad);
            }}
          />
        </>
      ) : null}
      {load.status === 'ready' && load.list ? (
        load.list.status === 'target_reached' ? (
          <AppText color="textMuted">You have reached today&apos;s calorie target. Nothing more to suggest.</AppText>
        ) : (
          <>
            <AppText variant="caption" color="textMuted">
              {Math.round(load.list.remaining.kcal)} kcal left today. A food is added as your{' '}
              {mealTypeLabel(defaultMealType()).toLowerCase()}.
            </AppText>
            {load.list.suggestions.length === 0 ? (
              <AppText color="textMuted">No food fits what is left today.</AppText>
            ) : null}
            {load.list.suggestions.map((suggestion) => (
              <SuggestionRow
                key={suggestionKey(suggestion)}
                suggestion={suggestion}
                busy={adding === suggestionKey(suggestion)}
                disabled={adding !== null}
                onAdd={() => add(suggestion)}
              />
            ))}
          </>
        )
      ) : null}
      <FormMessage message={message} />
    </Card>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center' },
  fill: { flex: 1 },
});
