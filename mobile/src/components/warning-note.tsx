import Ionicons from '@expo/vector-icons/Ionicons';
import { StyleSheet, View } from 'react-native';

import { AppText } from '@/components/app-text';
import { useAppTheme } from '@/hooks/use-app-theme';

/** A warning that never blocks, such as an injury or allergy flag: an icon and text, never colour alone */
export function WarningNote({ text }: { text: string }) {
  const { colors, spacing } = useAppTheme();
  return (
    <View style={[styles.row, { gap: spacing.xs }]} accessible accessibilityLabel={`Warning: ${text}`}>
      <Ionicons name="warning-outline" size={16} color={colors.warning} />
      <AppText variant="caption" style={styles.fill}>
        {text}
      </AppText>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center' },
  fill: { flex: 1 },
});
