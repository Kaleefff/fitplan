import { useCallback, useEffect, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { useAppTheme } from '@/hooks/use-app-theme';

/**
 * When the rest between sets ends; `endsAt` is null when no rest is running. The countdown itself
 * ticks inside RestBar, so the workout screen re-renders only when a rest starts or ends (NFR-PERF).
 */
export function useRestTimer() {
  const [endsAt, setEndsAt] = useState<number | null>(null);
  const start = useCallback((seconds: number) => setEndsAt(seconds > 0 ? Date.now() + seconds * 1000 : null), []);
  const skip = useCallback(() => setEndsAt(null), []);
  return { endsAt, start, skip };
}

/**
 * Whole seconds left until `endsAt`, updated four times a second; calls `onDone` once at zero.
 * A new rest mounts a new bar (key = endsAt), so the clock starts fresh.
 */
function useRemaining(endsAt: number, onDone: () => void) {
  const [now, setNow] = useState(() => Date.now());
  const done = useRef(onDone);
  useEffect(() => {
    done.current = onDone;
  }, [onDone]);

  useEffect(() => {
    const id = setInterval(() => {
      const current = Date.now();
      setNow(current);
      if (current >= endsAt) {
        clearInterval(id);
        done.current();
      }
    }, 250);
    return () => clearInterval(id);
  }, [endsAt]);

  return Math.max(0, Math.ceil((endsAt - now) / 1000));
}

const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;

/** Bar under the workout while a rest runs; `onDone` hides it when the time is up */
export function RestBar({ endsAt, onSkip, onDone }: { endsAt: number; onSkip: () => void; onDone: () => void }) {
  const remaining = useRemaining(endsAt, onDone);
  const { colors, spacing } = useAppTheme();
  // Keeps the bar above the gesture bar of the phone
  const { bottom } = useSafeAreaInsets();
  return (
    <View
      style={[
        styles.bar,
        {
          backgroundColor: colors.surface,
          borderColor: colors.border,
          padding: spacing.md,
          paddingBottom: spacing.md + bottom,
          gap: spacing.md,
        },
      ]}>
      <AppText variant="title" accessibilityLiveRegion="polite" style={styles.text}>
        Rest {clock(remaining)}
      </AppText>
      <Button title="Skip rest" variant="secondary" onPress={onSkip} />
    </View>
  );
}

const styles = StyleSheet.create({
  bar: { flexDirection: 'row', alignItems: 'center', borderTopWidth: 1 },
  text: { flex: 1 },
});
