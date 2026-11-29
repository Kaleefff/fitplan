import { router } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { fieldErrors, toApiError, userMessage } from '@/api/errors';
import { requestPasswordReset } from '@/auth/password-api';
import { checkEmail } from '@/auth/validation';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { FormMessage } from '@/components/form-message';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';
import { useAppTheme } from '@/hooks/use-app-theme';

// Forgot password (M-05, FR-U3): asks for the email the reset link is sent to
export default function ForgotPasswordScreen() {
  const { colors, spacing } = useAppTheme();
  const [email, setEmail] = useState('');
  const [error, setError] = useState<string | undefined>(undefined);
  const [message, setMessage] = useState<string | null>(null);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit() {
    const problem = checkEmail(email);
    setError(problem);
    setMessage(null);
    if (problem) return;
    setBusy(true);
    try {
      await requestPasswordReset(email.trim());
      setSentTo(email.trim());
    } catch (cause) {
      const apiError = toApiError(cause);
      const byField = fieldErrors(apiError);
      if (byField.email) {
        setError(byField.email);
      } else {
        setMessage(userMessage(apiError));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: colors.background }}>
      <Screen>
        <View style={{ gap: spacing.xs, marginTop: spacing.xl }}>
          <AppText variant="display">Forgot Password</AppText>
          <AppText color="textMuted">We send you a link to choose a new password.</AppText>
        </View>

        {sentTo ? (
          <>
            <FormMessage
              tone="info"
              message={`If an account exists for ${sentTo}, we have sent it a link. Open it on this phone; it works once and expires in 1 hour.`}
            />
            <Button
              title="Enter the code from the email"
              variant="secondary"
              onPress={() => router.push('/reset-password')}
            />
            <Button title="Send the link again" variant="ghost" onPress={submit} loading={busy} />
          </>
        ) : (
          <>
            <FormMessage message={message} />
            <TextField
              label="Email"
              value={email}
              onChangeText={(value) => {
                setEmail(value);
                setError(undefined);
              }}
              error={error}
              keyboardType="email-address"
              autoCapitalize="none"
              autoComplete="email"
              textContentType="emailAddress"
              placeholder="you@example.com"
              onSubmitEditing={submit}
            />
            <Button title="Send reset link" onPress={submit} loading={busy} />
          </>
        )}
        <Button title="Back to sign in" variant="ghost" onPress={() => router.replace('/sign-in')} />
      </Screen>
    </SafeAreaView>
  );
}
