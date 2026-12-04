import { router } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { useSession } from '@/auth/session';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { Dialog } from '@/components/dialog';
import { Screen } from '@/components/screen';
import { ThemeSwitch } from '@/components/theme-switch';
import { useAppTheme } from '@/hooks/use-app-theme';
import { useSyncState } from '@/offline/sync-runner';

// Settings (M-08, FR-U4–U6): profile, appearance, account; opened from the gear in the header
export default function SettingsScreen() {
  const { user, signOut } = useSession();
  const { spacing } = useAppTheme();
  const { pending } = useSyncState();
  const [signingOut, setSigningOut] = useState(false);
  const [confirming, setConfirming] = useState(false);

  async function handleSignOut() {
    setConfirming(false);
    setSigningOut(true);
    await signOut(); // the router then shows the sign-in screen
  }

  return (
    <Screen>
      <Card>
        <AppText variant="title">Profile</AppText>
        <AppText color="textMuted">Your body data, goal, training settings, injuries and allergies.</AppText>
        <Button title="Edit profile" variant="secondary" onPress={() => router.push('/edit-profile')} />
      </Card>

      <Card>
        <AppText variant="title">Reminders</AppText>
        <AppText color="textMuted">Notifications for your training days and meal times.</AppText>
        <Button title="Reminders" variant="secondary" onPress={() => router.push('/reminders')} />
      </Card>

      <Card>
        <AppText variant="title">Appearance</AppText>
        <AppText color="textMuted">System follows the dark mode setting of your phone.</AppText>
        <ThemeSwitch />
      </Card>

      <Card>
        <AppText variant="title">Account</AppText>
        {user ? (
          <AppText color="textMuted">
            {user.name} {user.surname} · {user.email}
          </AppText>
        ) : null}
        <Button title="Change email" variant="secondary" onPress={() => router.push('/change-email')} />
        <Button title="Change password" variant="secondary" onPress={() => router.push('/change-password')} />
        <Button
          title="Sign out"
          variant="secondary"
          // Signing out clears the phone, so changes made offline and not sent would be lost (M-20)
          onPress={pending > 0 ? () => setConfirming(true) : handleSignOut}
          loading={signingOut}
        />
      </Card>

      <Card>
        <AppText variant="title">Delete account</AppText>
        <AppText color="textMuted">Removes your account and all your data for good.</AppText>
        <Button title="Delete account" variant="danger" onPress={() => router.push('/delete-account')} />
      </Card>

      <Dialog
        visible={confirming}
        title="Sign out?"
        onClose={() => setConfirming(false)}
        footer={
          <View style={{ gap: spacing.sm, marginTop: spacing.md }}>
            <Button title="Sign out anyway" variant="danger" onPress={handleSignOut} />
            <Button title="Stay signed in" variant="ghost" onPress={() => setConfirming(false)} />
          </View>
        }>
        <AppText>
          {pending === 1 ? '1 change made offline is' : `${pending} changes made offline are`} not sent yet. Signing out
          removes {pending === 1 ? 'it' : 'them'} from this phone. Connect to the internet first to keep{' '}
          {pending === 1 ? 'it' : 'them'}.
        </AppText>
      </Dialog>
    </Screen>
  );
}
