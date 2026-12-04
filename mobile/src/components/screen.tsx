import type { ReactNode } from 'react';
import { ScrollView, StyleSheet } from 'react-native';

import { useAppTheme } from '@/hooks/use-app-theme';
import { OfflineBanner } from '@/offline/offline-banner';

type ScreenProps = {
  children: ReactNode;
};

// Scrolls so that content also fits on 4.7-inch screens; the offline state is shown on top (M-20)
export function Screen({ children }: ScreenProps) {
  const { colors, spacing } = useAppTheme();
  return (
    <ScrollView
      style={[styles.fill, { backgroundColor: colors.background }]}
      contentContainerStyle={{ padding: spacing.lg, gap: spacing.lg }}
      contentInsetAdjustmentBehavior="automatic"
      // A tap on a button works while the keyboard is open; scrolling closes the keyboard
      keyboardShouldPersistTaps="handled"
      keyboardDismissMode="on-drag">
      <OfflineBanner />
      {children}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
});
