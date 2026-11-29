import Ionicons from '@expo/vector-icons/Ionicons';
import { StyleSheet, View } from 'react-native';

import { AppText } from '@/components/app-text';
import { useAppTheme } from '@/hooks/use-app-theme';

/** Marks the user's own exercise (FR-P10) with an icon and text, never colour alone */
export function CustomBadge() {
  const { colors, radius, spacing } = useAppTheme();
  return (
    <View
      style={[
        styles.badge,
        {
          backgroundColor: colors.trainingTint,
          borderRadius: radius.md,
          paddingHorizontal: spacing.sm,
          gap: spacing.xs,
        },
      ]}>
      <Ionicons name="person-outline" size={14} color={colors.training} />
      <AppText variant="caption" color="text">
        My exercise
      </AppText>
    </View>
  );
}

const styles = StyleSheet.create({
  badge: { flexDirection: 'row', alignItems: 'center', alignSelf: 'flex-start', paddingVertical: 2 },
});
