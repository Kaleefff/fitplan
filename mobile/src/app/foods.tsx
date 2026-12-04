import { router, useFocusEffect } from 'expo-router';
import { memo, useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, StyleSheet, View } from 'react-native';

import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { OptionGroup } from '@/components/option-group';
import { SelectField } from '@/components/select-field';
import { TextField } from '@/components/text-field';
import { CustomBadge } from '@/exercises/custom-badge';
import { useAppTheme } from '@/hooks/use-app-theme';
import {
  countText,
  getFoodCategories,
  listFoods,
  queryKey,
  type FoodCategory,
  type FoodFilters,
  type FoodItem,
} from '@/library/library-api';
import { usePagedList } from '@/library/use-paged-list';
import { rounded } from '@/nutrition/nutrition-api';
import { minTouchSize } from '@/theme/tokens';

const SHOW_OPTIONS: { value: 'all' | 'mine'; label: string }[] = [
  { value: 'all', label: 'All foods' },
  { value: 'mine', label: 'My foods' },
];

const macrosText = (food: FoodItem) =>
  `P ${rounded(food.protein_per_100g)} g · F ${rounded(food.fat_per_100g)} g · C ${rounded(food.carbs_per_100g)} g`;

const FoodRow = memo(function FoodRow({ food, onPress }: { food: FoodItem; onPress: (food: FoodItem) => void }) {
  const { colors, radius, spacing } = useAppTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${food.name}${food.is_custom ? ', my food' : ''}, ${Math.round(food.cals_per_100g)} kcal per 100 g`}
      accessibilityHint="Shows its nutrition and portions"
      onPress={() => onPress(food)}
      style={({ pressed }) => [
        styles.row,
        {
          backgroundColor: colors.surface,
          borderColor: colors.border,
          borderRadius: radius.md,
          padding: spacing.md,
          gap: spacing.xs,
          opacity: pressed ? 0.7 : 1,
        },
      ]}>
      <View style={[styles.line, { gap: spacing.sm }]}>
        <AppText variant="bodyStrong" style={styles.fill}>
          {food.name}
        </AppText>
        <AppText color="kcal">{Math.round(food.cals_per_100g)} kcal</AppText>
      </View>
      {food.is_custom ? <CustomBadge label="My food" tone="diet" /> : null}
      <AppText variant="caption" color="textMuted">
        per 100 g · {macrosText(food)}
      </AppText>
    </Pressable>
  );
});

function FoodDetails({ food, onClose }: { food: FoodItem; onClose: () => void }) {
  const { spacing } = useAppTheme();
  const diet = food.is_vegan ? 'Vegan' : food.is_vegetarian ? 'Vegetarian' : null;
  const rows: [string, string][] = [
    ['Calories', `${rounded(food.cals_per_100g)} kcal`],
    ['Protein', `${rounded(food.protein_per_100g)} g`],
    ['Fat', `${rounded(food.fat_per_100g)} g`],
    ['Carbohydrates', `${rounded(food.carbs_per_100g)} g`],
  ];
  return (
    <Dialog
      visible
      title={food.name}
      onClose={onClose}
      footer={
        <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
          {food.is_custom ? (
            <Button
              title="Edit or delete"
              accessibilityLabel={`Edit or delete ${food.name}`}
              variant="secondary"
              onPress={() => {
                onClose();
                router.push({ pathname: '/food-form', params: { id: String(food.id) } });
              }}
            />
          ) : (
            // Excluded foods only shape generated plans, so own foods are not offered (D29)
            <Button
              title="Exclude from my diet plans"
              variant="secondary"
              onPress={() => {
                onClose();
                router.push({ pathname: '/excluded-foods', params: { add: String(food.id) } });
              }}
            />
          )}
          <Button title="Close" variant="ghost" onPress={onClose} />
        </View>
      }>
      <AppText variant="caption" color="textMuted">
        Per 100 g
      </AppText>
      {rows.map(([label, value]) => (
        <View key={label} style={styles.line} accessible accessibilityLabel={`${label} ${value}`}>
          <AppText style={styles.fill}>{label}</AppText>
          <AppText variant="bodyStrong">{value}</AppText>
        </View>
      ))}
      <AppText>
        Usual portion {rounded(food.default_portion_g)} g (from {rounded(food.min_portion_g)} to{' '}
        {rounded(food.max_portion_g)} g)
      </AppText>
      {diet ? <AppText color="textMuted">{diet}</AppText> : null}
    </Dialog>
  );
}

// Food database (M-09, FR-P8) and own foods (M-27, FR-P13): search and categories, loaded page by page
export default function FoodDatabaseScreen() {
  const { colors, spacing } = useAppTheme();
  const [text, setText] = useState('');
  const [categoryId, setCategoryId] = useState(0);
  const [categories, setCategories] = useState<FoodCategory[] | null>(null);
  const [open, setOpen] = useState<FoodItem | null>(null);
  const [show, setShow] = useState<'all' | 'mine'>('all');
  // Raised when the screen comes back, so a food added or changed meanwhile is listed
  const [visit, setVisit] = useState(0);
  useFocusEffect(useCallback(() => setVisit((n) => n + 1), []));

  useEffect(() => {
    let current = true;
    getFoodCategories()
      .then((list) => current && setCategories(list))
      .catch(() => current && setCategories([]));
    return () => {
      current = false;
    };
  }, []);

  const mine = show === 'mine';
  const filters: FoodFilters = { q: text.trim(), categoryId: mine ? null : categoryId || null, customOnly: mine };
  const key = queryKey({ ...filters, visit });
  const fetchPage = useCallback((offset: number) => listFoods(JSON.parse(key) as FoodFilters, offset), [key]);
  const list = usePagedList(key, fetchPage);
  const openFood = useCallback((food: FoodItem) => setOpen(food), []);

  const categoryOptions = [
    { value: 0, label: 'All categories' },
    ...(categories ?? []).map((category) => ({ value: category.id, label: category.category_name })),
  ];

  const header = (
    <View style={{ gap: spacing.md, paddingBottom: spacing.md }}>
      <Button title="Add your own food" variant="secondary" onPress={() => router.push('/food-form')} />
      <OptionGroup label="Show" options={SHOW_OPTIONS} value={show} onChange={setShow} />
      <TextField
        label="Find a food"
        value={text}
        onChangeText={setText}
        placeholder="For example: rice"
        autoCorrect={false}
        returnKeyType="search"
      />
      {!mine && categories && categories.length > 0 ? (
        <SelectField label="Category" options={categoryOptions} value={categoryId} onChange={setCategoryId} />
      ) : null}
      {list.status === 'loading' && list.items.length > 0 ? <ActivityIndicator accessibilityLabel="Searching" /> : null}
      {list.status === 'ready' ? (
        <AppText variant="caption" color="textMuted" accessibilityLiveRegion="polite">
          {countText(list.total, 'food', 'foods')}
        </AppText>
      ) : null}
    </View>
  );

  return (
    <>
      <FlatList
        testID="food-list"
        style={{ backgroundColor: colors.background }}
        contentContainerStyle={{ padding: spacing.lg, gap: spacing.sm }}
        data={list.items}
        keyExtractor={(item) => String(item.id)}
        renderItem={({ item }) => <FoodRow food={item} onPress={openFood} />}
        ListHeaderComponent={header}
        ListEmptyComponent={
          list.status === 'loading' ? (
            <ActivityIndicator accessibilityLabel="Loading foods" />
          ) : list.status === 'error' ? (
            <View style={{ gap: spacing.sm }}>
              <FormMessage message={list.message} />
              <Button title="Try again" variant="secondary" onPress={list.retry} />
            </View>
          ) : (
            <AppText color="textMuted">
              {mine && !text.trim()
                ? 'You have no own foods yet. Add one with the values from its label.'
                : 'No food matches. Try another name or category.'}
            </AppText>
          )
        }
        ListFooterComponent={
          list.loadingMore ? (
            <ActivityIndicator accessibilityLabel="Loading more foods" />
          ) : list.message ? (
            <View style={{ gap: spacing.sm }}>
              <FormMessage message={list.message} />
              <Button title="Load more" variant="secondary" onPress={list.loadMore} />
            </View>
          ) : undefined
        }
        onEndReached={list.loadMore}
        onEndReachedThreshold={0.5}
        initialNumToRender={10}
        maxToRenderPerBatch={10}
        windowSize={7}
        removeClippedSubviews
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode="on-drag"
      />
      {open ? <FoodDetails food={open} onClose={() => setOpen(null)} /> : null}
    </>
  );
}

const styles = StyleSheet.create({
  row: { minHeight: minTouchSize, borderWidth: 1 },
  line: { flexDirection: 'row', alignItems: 'center' },
  fill: { flex: 1 },
});
