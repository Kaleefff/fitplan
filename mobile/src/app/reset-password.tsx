import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';

import { fieldErrors, toApiError, userMessage } from '@/api/errors';
import { isBadResetToken, resetPassword, tokenFrom } from '@/auth/password-api';
import { useSession } from '@/auth/session';
import { checkNewPassword } from '@/auth/validation';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { FormMessage } from '@/components/form-message';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';

type Errors = { token?: string; password?: string; repeat?: string };

// New password (M-05, FR-U3): opened by the mailed link fitplan://reset-password?token=…
// It is outside the auth guard, so the link works whether or not someone is signed in.
export default function ResetPasswordScreen() {
  const params = useLocalSearchParams<{ token?: string }>();
  const { status, signOut } = useSession();
  const fromLink = typeof params.token === 'string' && params.token.length > 0;
  const [code, setCode] = useState(fromLink ? params.token! : '');
  const [password, setPassword] = useState('');
  const [repeat, setRepeat] = useState('');
  const [errors, setErrors] = useState<Errors>({});
  const [message, setMessage] = useState<string | null>(null);
  const [badLink, setBadLink] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function submit() {
    const token = tokenFrom(code);
    const next: Errors = {
      token: token ? undefined : 'Paste the code or the link from the email.',
      password: checkNewPassword(password),
      repeat: repeat !== password ? 'The passwords do not match.' : undefined,
    };
    setErrors(next);
    setMessage(null);
    setBadLink(false);
    if (next.token || next.password || next.repeat) return;
    setBusy(true);
    try {
      await resetPassword(token, password);
      // The reset revokes every session, also the one on this phone
      if (status === 'signedIn' || status === 'needsProfile') {
        await signOut();
      }
      setDone(true);
    } catch (cause) {
      const apiError = toApiError(cause);
      if (isBadResetToken(apiError)) {
        setBadLink(true);
        setMessage('This link is invalid, already used or expired. Ask for a new one.');
      } else {
        const byField = fieldErrors(apiError);
        if (byField.new_password) {
          setErrors({ password: byField.new_password });
        } else {
          setMessage(userMessage(apiError));
        }
      }
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <Screen>
        <AppText variant="title">Password changed</AppText>
        <AppText color="textMuted">
          Sign in with your new password. You have been signed out on your other devices.
        </AppText>
        <Button title="Sign in" onPress={() => router.replace('/sign-in')} />
      </Screen>
    );
  }

  return (
    <Screen>
      <AppText color="textMuted">Choose a new password for your account.</AppText>
      <FormMessage message={message} />
      {badLink ? (
        <Button title="Ask for a new link" variant="secondary" onPress={() => router.replace('/forgot-password')} />
      ) : null}
      {!fromLink ? (
        <TextField
          label="Code from the email"
          value={code}
          onChangeText={(value) => {
            setCode(value);
            setErrors((current) => ({ ...current, token: undefined }));
          }}
          error={errors.token}
          helper="Paste the code or the whole link from the email."
          autoCapitalize="none"
          autoCorrect={false}
        />
      ) : null}
      <TextField
        label="New password"
        value={password}
        onChangeText={setPassword}
        error={errors.password}
        helper="8–72 characters with at least one letter and one digit."
        password
        autoComplete="new-password"
        textContentType="newPassword"
      />
      <TextField
        label="Repeat the new password"
        value={repeat}
        onChangeText={setRepeat}
        error={errors.repeat}
        password
        autoComplete="new-password"
        textContentType="newPassword"
        onSubmitEditing={submit}
      />
      <Button title="Save new password" onPress={submit} loading={busy} />
    </Screen>
  );
}
