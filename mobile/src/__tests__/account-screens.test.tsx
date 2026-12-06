import AsyncStorage from '@react-native-async-storage/async-storage';
import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import ChangeEmailScreen from '@/app/change-email';
import ChangePasswordScreen from '@/app/change-password';
import DeleteAccountScreen from '@/app/delete-account';
import SettingsScreen from '@/app/settings';
import { clearUserData, onClearUserData } from '@/auth/local-data';
import { MemoryStore } from '@/offline/local-store';
import { setLocalStore } from '@/offline/store';
import { countPending } from '@/offline/sync-runner';
import { renderWithTheme } from '@/test-utils';

const mockPush = jest.fn();
const mockBack = jest.fn();
jest.mock('expo-router', () => ({
  router: { push: (...args: unknown[]) => mockPush(...args), back: () => mockBack() },
}));

const mockChangeEmail = jest.fn();
const mockChangePassword = jest.fn();
const mockDeleteAccount = jest.fn();
const mockSignOut = jest.fn();
let mockEmail = 'ola@example.com';
jest.mock('@/auth/session', () => ({
  useSession: () => ({
    user: { name: 'Ola', surname: 'Nowak', email: mockEmail },
    changeEmail: mockChangeEmail,
    changePassword: mockChangePassword,
    deleteAccount: mockDeleteAccount,
    signOut: () => mockSignOut(),
  }),
}));

const invalidCredentials = () => new ApiError(401, 'invalid_credentials', 'Invalid credentials');

describe('Settings (M-08)', () => {
  it('opens the account actions', async () => {
    await renderWithTheme(<SettingsScreen />);

    expect(screen.getByText('Ola Nowak · ola@example.com')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Change email' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Change password' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Delete account' }));

    expect(mockPush.mock.calls).toEqual([['/change-email'], ['/change-password'], ['/delete-account']]);
  });

  it('warns before signing out with changes made offline and not sent (M-20)', async () => {
    const store = new MemoryStore();
    setLocalStore(store);
    await store.addToQueue({ entity: 'body_metrics', client_uuid: 'a', deleted: false, data: {} });
    await countPending();
    await renderWithTheme(<SettingsScreen />);

    await fireEvent.press(screen.getByRole('button', { name: 'Sign out' }));
    expect(screen.getByText(/1 change made offline is not sent yet/)).toBeOnTheScreen();
    expect(mockSignOut).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByRole('button', { name: 'Sign out anyway' }));
    expect(mockSignOut).toHaveBeenCalled();

    await store.clear();
    await countPending();
  });
});

describe('ChangeEmailScreen (M-08, FR-U4)', () => {
  beforeEach(() => jest.clearAllMocks());

  it('changes the email with the current password', async () => {
    mockChangeEmail.mockResolvedValue(undefined);
    await renderWithTheme(<ChangeEmailScreen />);

    await fireEvent.changeText(screen.getByLabelText('New email'), ' new@example.com ');
    await fireEvent.changeText(screen.getByLabelText('Current password'), 'secret123');
    mockEmail = 'new@example.com';
    await fireEvent.press(screen.getByRole('button', { name: 'Change email' }));

    expect(mockChangeEmail).toHaveBeenCalledWith('new@example.com', 'secret123');
    expect(await screen.findByText('Your email is now new@example.com.')).toBeOnTheScreen();
    mockEmail = 'ola@example.com';
  });

  it('puts a wrong password and a taken email next to their fields', async () => {
    mockChangeEmail.mockRejectedValueOnce(invalidCredentials());
    await renderWithTheme(<ChangeEmailScreen />);
    await fireEvent.changeText(screen.getByLabelText('New email'), 'new@example.com');
    await fireEvent.changeText(screen.getByLabelText('Current password'), 'wrong123');

    await fireEvent.press(screen.getByRole('button', { name: 'Change email' }));
    expect(await screen.findByText('The current password is incorrect.')).toBeOnTheScreen();

    mockChangeEmail.mockRejectedValueOnce(new ApiError(409, 'conflict', 'Email taken'));
    await fireEvent.press(screen.getByRole('button', { name: 'Change email' }));
    expect(await screen.findByText('This email is already used by another account.')).toBeOnTheScreen();
  });

  it('checks the form first', async () => {
    await renderWithTheme(<ChangeEmailScreen />);

    await fireEvent.press(screen.getByRole('button', { name: 'Change email' }));

    expect(screen.getByText('Enter your email.')).toBeOnTheScreen();
    expect(screen.getByText('Enter your current password.')).toBeOnTheScreen();
    expect(mockChangeEmail).not.toHaveBeenCalled();
  });
});

describe('ChangePasswordScreen (M-08, FR-U4)', () => {
  beforeEach(() => jest.clearAllMocks());

  async function fill(current: string, next: string, repeat = next) {
    await fireEvent.changeText(screen.getByLabelText('Current password'), current);
    await fireEvent.changeText(screen.getByLabelText('New password'), next);
    await fireEvent.changeText(screen.getByLabelText('Repeat the new password'), repeat);
    await fireEvent.press(screen.getByRole('button', { name: 'Change password' }));
  }

  it('changes the password', async () => {
    mockChangePassword.mockResolvedValue(undefined);
    await renderWithTheme(<ChangePasswordScreen />);

    await fill('secret123', 'better456');

    expect(mockChangePassword).toHaveBeenCalledWith('secret123', 'better456');
    expect(await screen.findByText('Your password is changed. Your other devices are signed out.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Back to settings' }));
    expect(mockBack).toHaveBeenCalled();
  });

  it('checks the new password like registration', async () => {
    await renderWithTheme(<ChangePasswordScreen />);

    await fill('secret123', 'secret123');
    expect(screen.getByText('Choose a password different from the current one.')).toBeOnTheScreen();
    await fill('secret123', 'nodigits', 'other');
    expect(screen.getByText('Use 8–72 characters with at least one letter and one digit.')).toBeOnTheScreen();
    expect(screen.getByText('The passwords do not match.')).toBeOnTheScreen();
    expect(mockChangePassword).not.toHaveBeenCalled();
  });

  it('says when the current password is wrong', async () => {
    mockChangePassword.mockRejectedValue(invalidCredentials());
    await renderWithTheme(<ChangePasswordScreen />);

    await fill('wrong123', 'better456');

    expect(await screen.findByText('The current password is incorrect.')).toBeOnTheScreen();
  });
});

describe('DeleteAccountScreen (M-08, FR-U5)', () => {
  beforeEach(() => jest.clearAllMocks());

  it('deletes only after the second confirmation with the password', async () => {
    mockDeleteAccount.mockResolvedValue(undefined);
    await renderWithTheme(<DeleteAccountScreen />);

    expect(screen.getByText('This cannot be undone')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Delete my account' }));
    expect(mockDeleteAccount).not.toHaveBeenCalled();

    await fireEvent.press(screen.getByRole('button', { name: 'Delete forever' }));
    expect(screen.getByText('Enter your password.')).toBeOnTheScreen();
    await fireEvent.changeText(screen.getByLabelText('Password'), 'secret123');
    await fireEvent.press(screen.getByRole('button', { name: 'Delete forever' }));

    expect(mockDeleteAccount).toHaveBeenCalledWith('secret123');
  });

  it('keeps the account on a wrong password', async () => {
    mockDeleteAccount.mockRejectedValue(invalidCredentials());
    await renderWithTheme(<DeleteAccountScreen />);

    await fireEvent.press(screen.getByRole('button', { name: 'Delete my account' }));
    await fireEvent.changeText(screen.getByLabelText('Password'), 'wrong123');
    await fireEvent.press(screen.getByRole('button', { name: 'Delete forever' }));

    expect(await screen.findByText('The password is incorrect.')).toBeOnTheScreen();
  });
});

describe('clearUserData (FR-U5)', () => {
  it("removes the user's keys, keeps the phone's theme and runs the other cleanups", async () => {
    await AsyncStorage.multiSet([
      ['fitplan.dietDraftId', '4'],
      ['fitplan.pendingRecognitionId', 'abc'],
      ['theme.preference', 'dark'],
    ]);
    const cleanup = jest.fn(() => Promise.resolve());
    const remove = onClearUserData(cleanup);

    await clearUserData();
    remove();

    expect(await AsyncStorage.getAllKeys()).toEqual(['theme.preference']);
    expect(cleanup).toHaveBeenCalled();
  });
});
