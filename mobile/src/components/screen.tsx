import { createContext, useContext, useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import {
  Keyboard,
  Platform,
  ScrollView,
  StatusBar,
  StyleSheet,
  TextInput,
  View,
  type HostInstance,
  type ScrollViewInstance,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useAppTheme } from '@/hooks/use-app-theme';
import { OfflineBanner } from '@/offline/offline-banner';

/**
 * Whether a screen keeps its end above the system navigation bar. The app draws edge to edge, so a
 * screen of the stack ends behind that bar; a tab screen ends above the tab bar, which does it already.
 */
export const ScreenBottomInset = createContext(true);

/** Space kept between the focused field and the top of the keyboard */
const FIELD_GAP = 16;

/**
 * How much of the frame the keyboard covers. Edge to edge, Android no longer shrinks the window for
 * the keyboard, so the screen makes room itself and scrolls the focused field above the keyboard.
 */
function useKeyboardOverlap(
  frame: RefObject<HostInstance | null>,
  scroll: RefObject<ScrollViewInstance | null>,
  offset: RefObject<number>,
): number {
  const [overlap, setOverlap] = useState(0);
  useEffect(() => {
    let pending: ReturnType<typeof setTimeout> | undefined;
    const shown = Keyboard.addListener('keyboardDidShow', (event) => {
      // The keyboard is placed on the screen, while measureInWindow counts from below the status bar
      const keyboardTop =
        event.endCoordinates.screenY - (Platform.OS === 'android' ? (StatusBar.currentHeight ?? 0) : 0);
      frame.current?.measureInWindow((_x, y, _width, height) =>
        setOverlap(Math.max(0, Math.round(y + height - keyboardTop))),
      );
      // After the screen has made room, the field the keyboard opened for is brought into view
      clearTimeout(pending);
      pending = setTimeout(() => {
        TextInput.State.currentlyFocusedInput()?.measureInWindow((_x, y, _width, height) => {
          const hidden = y + height + FIELD_GAP - keyboardTop;
          if (hidden > 0) scroll.current?.scrollTo({ y: offset.current + hidden, animated: true });
        });
      }, 50);
    });
    const hidden = Keyboard.addListener('keyboardDidHide', () => setOverlap(0));
    return () => {
      clearTimeout(pending);
      shown.remove();
      hidden.remove();
    };
  }, [frame, scroll, offset]);
  return overlap;
}

type ScreenProps = {
  children: ReactNode;
};

// Scrolls so that content also fits on 4.7-inch screens; the offline state is shown on top (M-20)
export function Screen({ children }: ScreenProps) {
  const { colors, spacing } = useAppTheme();
  const { bottom } = useSafeAreaInsets();
  const withInset = useContext(ScreenBottomInset);
  // The outer frame keeps its size while the keyboard is open, so it is measured against the keyboard
  const frame = useRef<HostInstance>(null);
  const scroll = useRef<ScrollViewInstance>(null);
  const offset = useRef(0);
  const keyboard = useKeyboardOverlap(frame, scroll, offset);
  // The keyboard covers the navigation bar, so its inset is not added on top
  const end = spacing.lg + (withInset && keyboard === 0 ? bottom : 0);
  return (
    <View ref={frame} style={[styles.fill, { paddingBottom: keyboard, backgroundColor: colors.background }]}>
      <ScrollView
        ref={scroll}
        onScroll={(event) => {
          offset.current = event.nativeEvent.contentOffset.y;
        }}
        scrollEventThrottle={32}
        style={styles.fill}
        contentContainerStyle={{ padding: spacing.lg, paddingBottom: end, gap: spacing.lg }}
        contentInsetAdjustmentBehavior="automatic"
        // A tap on a button works while the keyboard is open; scrolling closes the keyboard
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode="on-drag">
        <OfflineBanner />
        {children}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
});
