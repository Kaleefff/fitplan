import { router } from 'expo-router';
import { useState } from 'react';

import { fieldErrors, toApiError, userMessage } from '@/api/errors';
import { useSession } from '@/auth/session';
import { checkEmail } from '@/auth/validation';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { FormMessage } from '@/components/form-message';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';

type Errors = { email?: string; password?: string };

// Change email (M-08, FR-U4): the current password confirms it; sessions stay signed in
export default function ChangeEmailScreen() {
  const { user, changeEmail } = useSession();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [errors, setErrors] = useState<Errors>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function submit() {
    const next: Errors = {
      email: checkEmail(email),
      password: password ? undefined : 'Enter your current password.',
    };
    setErrors(next);
    setMessage(null);
    if (next.email || next.password) return;
    setBusy(true);
    try {
      await changeEmail(email.trim(), password);
      setDone(true);
    } catch (error) {
      const apiError = toApiError(error);
      const byField = fieldErrors(apiError);
      if (apiError.code === 'invalid_credentials') {
        setErrors({ password: 'The current password is incorrect.' });
      } else if (apiError.status === 409) {
        setErrors({ email: 'This email is already used by another account.' });
      } else if (byField.new_email || byField.current_password) {
        setErrors({ email: byField.new_email, password: byField.current_password });
      } else {
        setMessage(userMessage(apiError));
      }
      setBusy(false);
    }
  }

  if (done) {
    return (
      <Screen>
        <FormMessage tone="info" message={`Your email is now ${user?.email ?? email.trim()}.`} />
        <Button title="Back to settings" onPress={() => router.back()} />
      </Screen>
    );
  }

  return (
    <Screen>
      {user ? <AppText color="textMuted">Now: {user.email}</AppText> : null}
      <FormMessage message={message} />
      <TextField
        label="New email"
        value={email}
        onChangeText={setEmail}
        error={errors.email}
        keyboardType="email-address"
        autoCapitalize="none"
        autoComplete="email"
        textContentType="emailAddress"
        placeholder="you@example.com"
      />
      <TextField
        label="Current password"
        value={password}
        onChangeText={setPassword}
        error={errors.password}
        password
        autoComplete="current-password"
        textContentType="password"
        onSubmitEditing={submit}
      />
      <AppText variant="caption" color="textMuted">
        You sign in with the new email from now on. It is not verified, so check that it is right.
      </AppText>
      <Button title="Change email" onPress={submit} loading={busy} />
    </Screen>
  );
}
