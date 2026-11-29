import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import ForgotPasswordScreen from '@/app/(auth)/forgot-password';
import ResetPasswordScreen from '@/app/reset-password';
import { isBadResetToken, tokenFrom } from '@/auth/password-api';
import { renderWithTheme } from '@/test-utils';

const mockPush = jest.fn();
const mockReplace = jest.fn();
let mockParams: { token?: string } = {};
jest.mock('expo-router', () => ({
  router: { push: (...args: unknown[]) => mockPush(...args), replace: (...args: unknown[]) => mockReplace(...args) },
  useLocalSearchParams: () => mockParams,
}));

let mockStatus = 'signedOut';
const mockSignOut = jest.fn(() => Promise.resolve());
jest.mock('@/auth/session', () => ({ useSession: () => ({ status: mockStatus, signOut: mockSignOut }) }));

const mockRequest = jest.fn();
const mockReset = jest.fn();
jest.mock('@/auth/password-api', () => ({
  ...jest.requireActual('@/auth/password-api'),
  requestPasswordReset: (...args: unknown[]) => mockRequest(...args),
  resetPassword: (...args: unknown[]) => mockReset(...args),
}));

describe('password reset helpers (M-05)', () => {
  it('reads the token from a pasted code or link', () => {
    expect(tokenFrom('  abc123  ')).toBe('abc123');
    expect(tokenFrom('fitplan://reset-password?token=abc%2D123')).toBe('abc-123');
    expect(tokenFrom('exp://192.168.0.67:8081/--/reset-password?token=xyz&x=1')).toBe('xyz');
  });

  it('knows a bad link from other errors', () => {
    const detail = (field: string) => [{ field, code: 'invalid_token', message: 'x' }];
    expect(isBadResetToken(new ApiError(422, 'validation_error', 'x', detail('body.token')))).toBe(true);
    expect(isBadResetToken(new ApiError(422, 'validation_error', 'x', detail('body.new_password')))).toBe(false);
  });
});

describe('ForgotPasswordScreen (M-05)', () => {
  beforeEach(() => jest.clearAllMocks());

  it('sends the link and says the same whether or not the account exists', async () => {
    mockRequest.mockResolvedValue(undefined);
    await renderWithTheme(<ForgotPasswordScreen />);

    await fireEvent.changeText(screen.getByLabelText('Email'), ' ola@example.com ');
    await fireEvent.press(screen.getByRole('button', { name: 'Send reset link' }));

    expect(mockRequest).toHaveBeenCalledWith('ola@example.com');
    expect(
      await screen.findByText(/^If an account exists for ola@example.com, we have sent it a link/),
    ).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Enter the code from the email' }));
    expect(mockPush).toHaveBeenCalledWith('/reset-password');
  });

  it('checks the email first and explains the rate limit', async () => {
    mockRequest.mockRejectedValue(new ApiError(429, 'rate_limited', 'Too many', [], 42));
    await renderWithTheme(<ForgotPasswordScreen />);

    await fireEvent.press(screen.getByRole('button', { name: 'Send reset link' }));
    expect(screen.getByText('Enter your email.')).toBeOnTheScreen();

    await fireEvent.changeText(screen.getByLabelText('Email'), 'ola@example.com');
    await fireEvent.press(screen.getByRole('button', { name: 'Send reset link' }));
    expect(await screen.findByText('Too many attempts. Try again in 42 s.')).toBeOnTheScreen();
  });
});

describe('ResetPasswordScreen (M-05)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockParams = {};
    mockStatus = 'signedOut';
  });

  async function fillPasswords(password = 'newpass123', repeat = password) {
    await fireEvent.changeText(screen.getByLabelText('New password'), password);
    await fireEvent.changeText(screen.getByLabelText('Repeat the new password'), repeat);
    await fireEvent.press(screen.getByRole('button', { name: 'Save new password' }));
  }

  it('completes the reset with the token of the link', async () => {
    mockParams = { token: 'tok-from-link' };
    mockReset.mockResolvedValue(undefined);
    await renderWithTheme(<ResetPasswordScreen />);

    // The link brings the token, so no code is asked for
    expect(screen.queryByLabelText('Code from the email')).not.toBeOnTheScreen();
    await fillPasswords();

    expect(mockReset).toHaveBeenCalledWith('tok-from-link', 'newpass123');
    expect(await screen.findByText('Password changed')).toBeOnTheScreen();
    expect(mockSignOut).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByRole('button', { name: 'Sign in' }));
    expect(mockReplace).toHaveBeenCalledWith('/sign-in');
  });

  it('takes a pasted link and signs this phone out when someone is signed in', async () => {
    mockStatus = 'signedIn';
    mockReset.mockResolvedValue(undefined);
    await renderWithTheme(<ResetPasswordScreen />);

    await fireEvent.changeText(screen.getByLabelText('Code from the email'), 'fitplan://reset-password?token=pasted');
    await fillPasswords();

    expect(mockReset).toHaveBeenCalledWith('pasted', 'newpass123');
    expect(mockSignOut).toHaveBeenCalled();
  });

  it('checks the form before sending', async () => {
    await renderWithTheme(<ResetPasswordScreen />);

    await fillPasswords('short', 'other');

    expect(screen.getByText('Paste the code or the link from the email.')).toBeOnTheScreen();
    expect(screen.getByText('Use 8–72 characters with at least one letter and one digit.')).toBeOnTheScreen();
    expect(screen.getByText('The passwords do not match.')).toBeOnTheScreen();
    expect(mockReset).not.toHaveBeenCalled();
  });

  it('offers a new link when the token is used or expired', async () => {
    mockParams = { token: 'old' };
    mockReset.mockRejectedValue(
      new ApiError(422, 'validation_error', 'Invalid', [
        { field: 'body.token', code: 'invalid_token', message: 'The link is invalid, used or expired' },
      ]),
    );
    await renderWithTheme(<ResetPasswordScreen />);

    await fillPasswords();

    expect(
      await screen.findByText('This link is invalid, already used or expired. Ask for a new one.'),
    ).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Ask for a new link' }));
    expect(mockReplace).toHaveBeenCalledWith('/forgot-password');
  });
});
