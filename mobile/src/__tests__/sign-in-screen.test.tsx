import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import SignInScreen from '@/app/(auth)/sign-in';
import { renderWithTheme } from '@/test-utils';

const mockPush = jest.fn();
const mockReplace = jest.fn();
jest.mock('expo-router', () => ({
  router: { push: (...args: unknown[]) => mockPush(...args), replace: (...args: unknown[]) => mockReplace(...args) },
}));
const mockSignIn = jest.fn();
jest.mock('@/auth/session', () => ({ useSession: () => ({ signIn: mockSignIn }) }));

async function fill(email: string, password: string) {
  await fireEvent.changeText(screen.getByLabelText('Email'), email);
  await fireEvent.changeText(screen.getByLabelText('Password'), password);
  await fireEvent.press(screen.getByRole('button', { name: 'Sign in' }));
}

describe('SignInScreen (M-04, M-22)', () => {
  beforeEach(() => jest.clearAllMocks());

  it('signs in with the trimmed email', async () => {
    mockSignIn.mockResolvedValue(undefined);
    await renderWithTheme(<SignInScreen />);

    await fill(' ola@example.com ', 'secret123');

    expect(mockSignIn).toHaveBeenCalledWith('ola@example.com', 'secret123');
  });

  it('says the same for a wrong password and an unknown email', async () => {
    mockSignIn.mockRejectedValue(new ApiError(401, 'invalid_credentials', 'Invalid credentials'));
    await renderWithTheme(<SignInScreen />);

    await fill('ola@example.com', 'wrong123');

    expect(await screen.findByText('Email or password is incorrect.')).toBeOnTheScreen();
  });

  it('checks the fields first', async () => {
    await renderWithTheme(<SignInScreen />);

    await fill('ola', '');

    expect(screen.getByText('Enter a valid email address.')).toBeOnTheScreen();
    expect(screen.getByText('Enter your password.')).toBeOnTheScreen();
    expect(mockSignIn).not.toHaveBeenCalled();
  });

  it('opens the password reset and the registration (M-05)', async () => {
    await renderWithTheme(<SignInScreen />);

    await fireEvent.press(screen.getByRole('button', { name: 'Forgot password?' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Create an account' }));

    expect(mockPush).toHaveBeenCalledWith('/forgot-password');
    expect(mockReplace).toHaveBeenCalledWith('/sign-up');
  });
});
