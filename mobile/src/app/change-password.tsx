import { router } from 'expo-router';
import { useState } from 'react';

import { fieldErrors, toApiError, userMessage } from '@/api/errors';
import { useSession } from '@/auth/session';
import { checkNewPassword } from '@/auth/validation';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { FormMessage } from '@/components/form-message';
import { Screen } from '@/components/screen';
import { TextField } from '@/components/text-field';

type Errors = { current?: string; next?: string; repeat?: string };

// Change password (M-08, FR-U4): signs out the other devices; this phone stays signed in
export default function ChangePasswordScreen() {
  const { changePassword } = useSession();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [repeat, setRepeat] = useState('');
  const [errors, setErrors] = useState<Errors>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function submit() {
    const found: Errors = {
      current: current ? undefined : 'Enter your current password.',
      next:
        checkNewPassword(next) ?? (next === current ? 'Choose a password different from the current one.' : undefined),
      repeat: repeat !== next ? 'The passwords do not match.' : undefined,
    };
    setErrors(found);
    setMessage(null);
    if (found.current || found.next || found.repeat) return;
    setBusy(true);
    try {
      await changePassword(current, next);
      setDone(true);
    } catch (error) {
      const apiError = toApiError(error);
      const byField = fieldErrors(apiError);
      if (apiError.code === 'invalid_credentials') {
        setErrors({ current: 'The current password is incorrect.' });
      } else if (byField.new_password) {
        setErrors({ next: byField.new_password });
      } else {
        setMessage(userMessage(apiError));
      }
      setBusy(false);
    }
  }

  if (done) {
    return (
      <Screen>
        <FormMessage tone="info" message={'Your password is changed. Your other devices are signed out.'} />
        <Button title="Back to settings" onPress={() => router.back()} />
      </Screen>
    );
  }

  return (
    <Screen>
      <FormMessage message={message} />
      <TextField
        label="Current password"
        value={current}
        onChangeText={setCurrent}
        error={errors.current}
        password
        autoComplete="current-password"
        textContentType="password"
      />
      <TextField
        label="New password"
        value={next}
        onChangeText={setNext}
        error={errors.next}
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
      <AppText variant="caption" color="textMuted">
        Your other devices are signed out and need the new password.
      </AppText>
      <Button title="Change password" onPress={submit} loading={busy} />
    </Screen>
  );
}
