import Ionicons from '@expo/vector-icons/Ionicons';
import { StyleSheet, View } from 'react-native';

import { AppText } from '@/components/app-text';
import { useAppTheme } from '@/hooks/use-app-theme';

type FormMessageProps = {
  /** Nothing is rendered without a message */
  message: string | null | undefined;
  tone?: 'error' | 'info';
};

// Box above a form for errors that belong to no single field (wrong password, no connection)
export function FormMessage({ message, tone = 'error' }: FormMessageProps) {
  const { colors, radius, spacing } = useAppTheme();
  if (!message) {
    return null;
  }
  const color = tone === 'error' ? colors.danger : colors.primary;
  return (
    <View
      accessibilityRole={tone === 'error' ? 'alert' : undefined}
      accessibilityLiveRegion="polite"
      style={[
        styles.row,
        {
          gap: spacing.sm,
          borderColor: color,
          borderWidth: 1,
          borderRadius: radius.md,
          padding: spacing.md,
          backgroundColor: colors.surface,
        },
      ]}>
      <Ionicons
        name={tone === 'error' ? 'alert-circle-outline' : 'information-circle-outline'}
        size={20}
        color={color}
        accessibilityElementsHidden
        importantForAccessibility="no"
      />
      <AppText color={tone === 'error' ? 'danger' : 'text'} style={styles.fill}>
        {message}
      </AppText>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'flex-start' },
  fill: { flex: 1 },
});
