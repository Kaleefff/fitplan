import Ionicons from '@expo/vector-icons/Ionicons';
import { StyleSheet, View } from 'react-native';

import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { useAppTheme } from '@/hooks/use-app-theme';
import { useConnection } from '@/offline/network';
import { dismissNotices, useSyncState } from '@/offline/sync-runner';

export const OFFLINE_SCOPE =
  'Workouts, meals and body measurements are saved on this phone and sent when you are back online. ' +
  'Your plans show as they were last loaded. Food search, plan changes, meal scanning, statistics and reports need the internet.';

const changes = (count: number) => (count === 1 ? '1 change' : `${count} changes`);

/**
 * The offline state at the top of every screen (NFR-OFF): no connection, changes waiting to
 * be sent, and what the server did not take. Nothing is shown when all is sent and online.
 */
export function OfflineBanner() {
  const { colors, radius, spacing } = useAppTheme();
  const connection = useConnection();
  const sync = useSyncState();
  const offline = !connection.device || !connection.server;

  if (!sync.active || (!offline && sync.pending === 0 && sync.notices.length === 0)) return null;

  const title = !connection.device
    ? 'You are offline'
    : !connection.server
      ? 'Cannot reach the server'
      : sync.running
        ? `Sending ${changes(sync.pending)}…`
        : sync.pending > 0
          ? `${changes(sync.pending)} not sent yet`
          : null;

  return (
    <View
      accessibilityRole="summary"
      accessibilityLiveRegion="polite"
      style={{
        gap: spacing.sm,
        padding: spacing.md,
        borderRadius: radius.md,
        borderWidth: 1,
        borderLeftWidth: 4,
        borderColor: offline ? colors.warning : colors.primary,
        backgroundColor: colors.surface,
      }}>
      {title ? (
        <View style={[styles.row, { gap: spacing.sm }]}>
          <Ionicons
            name={offline ? 'cloud-offline-outline' : 'cloud-upload-outline'}
            size={20}
            color={offline ? colors.warning : colors.primary}
          />
          <AppText variant="bodyStrong" style={styles.fill}>
            {title}
          </AppText>
        </View>
      ) : null}
      {offline ? (
        <AppText variant="caption" color="textMuted">
          {sync.pending > 0 ? `${changes(sync.pending)} waiting. ` : ''}
          {OFFLINE_SCOPE}
        </AppText>
      ) : null}
      {sync.notices.map((notice) => (
        <View key={notice.client_uuid} style={[styles.row, { gap: spacing.sm }]}>
          <Ionicons name="information-circle-outline" size={20} color={colors.warning} />
          <AppText style={styles.fill}>{notice.text}</AppText>
        </View>
      ))}
      {sync.notices.length > 0 ? <Button title="OK" variant="secondary" onPress={dismissNotices} /> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center' },
  fill: { flex: 1 },
});
