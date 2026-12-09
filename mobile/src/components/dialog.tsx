import { useEffect, useState, type ReactNode } from 'react';
import { Keyboard, Modal, Pressable, ScrollView, StyleSheet, View } from 'react-native';

import { AppText } from '@/components/app-text';
import { Card } from '@/components/card';
import { useAppTheme } from '@/hooks/use-app-theme';

type DialogProps = {
  visible: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** Stays under the scrolling content, for example a button */
  footer?: ReactNode;
};

/** Height of the open keyboard; the dialog covers the whole screen, so all of it is covered */
function useKeyboardHeight(): number {
  const [height, setHeight] = useState(0);
  useEffect(() => {
    const shown = Keyboard.addListener('keyboardDidShow', (event) => setHeight(event.endCoordinates.height));
    const hidden = Keyboard.addListener('keyboardDidHide', () => setHeight(0));
    return () => {
      shown.remove();
      hidden.remove();
    };
  }, []);
  return height;
}

/** Window over the screen; the system back button and a tap outside close it. It stays above the keyboard */
export function Dialog({ visible, title, onClose, children, footer }: DialogProps) {
  const { spacing } = useAppTheme();
  const keyboard = useKeyboardHeight();
  return (
    <Modal visible={visible} transparent animationType="fade" statusBarTranslucent onRequestClose={onClose}>
      <View style={[styles.center, { padding: spacing.lg, paddingBottom: spacing.lg + keyboard }]}>
        <Pressable style={[StyleSheet.absoluteFill, styles.backdrop]} onPress={onClose} />
        <Card style={styles.window}>
          <AppText variant="title" accessibilityRole="header">
            {title}
          </AppText>
          <ScrollView contentContainerStyle={{ gap: spacing.md }}>{children}</ScrollView>
          {footer}
        </Card>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  backdrop: { backgroundColor: 'rgba(0, 0, 0, 0.5)' },
  window: { width: '100%', maxWidth: 420, maxHeight: '100%' },
});
