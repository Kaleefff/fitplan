import { api, unwrap } from '@/api/client';
import type { ApiError } from '@/api/errors';

/** Always accepted (202), whether or not the email has an account (no user enumeration, FR-U3) */
export async function requestPasswordReset(email: string): Promise<void> {
  await unwrap(api.POST('/auth/password/forgot', { body: { email } }));
}

/** Sets the new password with the token of the mailed link; every session is signed out (204) */
export async function resetPassword(token: string, newPassword: string): Promise<void> {
  await unwrap(api.POST('/auth/password/reset', { body: { token, new_password: newPassword } }));
}

/** The token of the link is invalid, used or older than 1 hour (422 on `body.token`) */
export const isBadResetToken = (error: ApiError) =>
  error.status === 422 && error.details.some((detail) => detail.field === 'body.token');

/**
 * The token from what the user pastes: the code itself or the whole link
 * (`fitplan://reset-password?token=…`), so the reset also works where the link cannot open the app.
 */
export function tokenFrom(text: string): string {
  const value = text.trim();
  const match = /[?&]token=([^&#\s]+)/.exec(value);
  return match ? decodeURIComponent(match[1]) : value;
}
