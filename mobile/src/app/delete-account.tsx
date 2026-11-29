import Ionicons from '@expo/vector-icons/Ionicons';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { toApiError, userMessage } from '@/api/errors';
import { useSession } from '@/auth/session';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { Dialog } from '@/components/dialog';
import { FormMessage } from '@/components/form-message';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';
import { useAppTheme } from '@/hooks/use-app-theme';

const DELETED = [
  'your profile, injuries and allergies',
  'training and diet plans',
  'logged workouts, meals and measurements',
  'meal photos and reports',
  'your own exercises',
];

// Delete account (M-08, FR-U5): two confirmations, then every record is removed and login is shown
export default function DeleteAccountScreen() {
  const { colors, spacing } = useAppTheme();
  const { user, deleteAccount } = useSession();
  const [confirming, setConfirming] = useState(false);
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | undefined>(undefined);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function confirmDelete() {
    if (!password) {
      setError('Enter your password.');
      return;
    }
    setBusy(true);
    setError(undefined);
    setMessage(null);
    try {
      // On success the session is signed out and the router shows the sign-in screen
      await deleteAccount(password);
    } catch (cause) {
      const apiError = toApiError(cause);
      if (apiError.code === 'invalid_credentials') {
        setError('The password is incorrect.');
      } else {
        setConfirming(false);
        setMessage(userMessage(apiError));
      }
      setBusy(false);
    }
  }

  return (
    <Screen>
      <Card style={{ borderColor: colors.danger, borderLeftWidth: 4 }}>
        <View style={[styles.row, { gap: spacing.sm }]}>
          <Ionicons name="warning-outline" size={24} color={colors.danger} />
          <AppText variant="title" style={styles.fill}>
            This cannot be undone
          </AppText>
        </View>
        <AppText>Deleting the account{user ? ` ${user.email}` : ''} removes everything stored about you:</AppText>
        {DELETED.map((item) => (
          <AppText key={item} color="textMuted">
            • {item}
          </AppText>
        ))}
      </Card>
      <FormMessage message={message} />
      <Button title="Delete my account" variant="danger" onPress={() => setConfirming(true)} />

      <Dialog
        visible={confirming}
        title="Delete your account?"
        onClose={() => !busy && setConfirming(false)}
        footer={
          <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
            <Button title="Delete forever" variant="danger" onPress={confirmDelete} loading={busy} />
            <Button title="Keep my account" variant="ghost" onPress={() => setConfirming(false)} disabled={busy} />
          </View>
        }>
        <AppText>Enter your password to confirm. Your data is deleted at once.</AppText>
        <TextField
          label="Password"
          value={password}
          onChangeText={(value) => {
            setPassword(value);
            setError(undefined);
          }}
          error={error}
          password
          autoComplete="current-password"
          textContentType="password"
        />
      </Dialog>
    </Screen>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center' },
  fill: { flex: 1 },
});
