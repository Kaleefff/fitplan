import AsyncStorage from '@react-native-async-storage/async-storage';
import { act, render, screen } from '@testing-library/react-native';
import { Text } from 'react-native';

import { ApiError } from '@/api/errors';
import { SessionProvider, useSession } from '@/auth/session';

// The session's account actions (M-08, M-22): what stays on the phone after each one

const mockStore = { value: null as string | null };
jest.mock('@/auth/token-store', () => ({
  tokenStore: {
    getRefreshToken: async () => mockStore.value,
    setRefreshToken: async (token: string) => {
      mockStore.value = token;
    },
    clear: async () => {
      mockStore.value = null;
    },
  },
}));

const mockGet = jest.fn();
const mockPost = jest.fn();
jest.mock('@/api/client', () => ({
  ...jest.requireActual('@/api/client'),
  setTransport: jest.fn(),
  api: { GET: (...args: unknown[]) => mockGet(...args), POST: (...args: unknown[]) => mockPost(...args) },
}));

const ok = (data: unknown) => Promise.resolve({ data, response: { ok: true, status: 200 } });
const fail = (status: number, code: string) =>
  Promise.resolve({ error: { code, message: code }, response: { ok: false, status, headers: new Headers() } });
const pair = (n: number) => ({ access_token: `a${n}`, refresh_token: `r${n}`, token_type: 'bearer', expires_in: 900 });
const user = {
  id: 1,
  email: 'ola@example.com',
  name: 'Ola',
  surname: 'Nowak',
  timezone: 'Europe/Warsaw',
  registration_date: '2026-11-01',
};

let session: ReturnType<typeof useSession>;
const keep = (value: ReturnType<typeof useSession>) => {
  session = value;
};
function Probe({ onSession }: { onSession: typeof keep }) {
  const value = useSession();
  onSession(value);
  return <Text>{value.status}</Text>;
}

async function signedIn() {
  await render(
    <SessionProvider>
      <Probe onSession={keep} />
    </SessionProvider>,
  );
  await screen.findByText('signedOut');
  await act(() => session.signIn('ola@example.com', 'secret123'));
  expect(screen.getByText('signedIn')).toBeOnTheScreen();
}

describe('session account actions (M-08)', () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    mockStore.value = null;
    await AsyncStorage.clear();
    mockGet.mockImplementation((path: string) => (path === '/users/me' ? ok(user) : ok({ age: 30 })));
    mockPost.mockImplementation((path: string) => (path === '/auth/login' ? ok(pair(1)) : ok(undefined)));
  });

  it('signs in again with the new password after a change, because the change ends every session', async () => {
    await signedIn();
    mockPost.mockImplementation((path: string) => (path === '/auth/login' ? ok(pair(2)) : ok(undefined)));

    await act(() => session.changePassword('secret123', 'better456'));

    expect(mockPost).toHaveBeenCalledWith('/users/me/password', {
      body: { current_password: 'secret123', new_password: 'better456' },
    });
    expect(mockPost).toHaveBeenLastCalledWith('/auth/login', {
      body: { email: 'ola@example.com', password: 'better456' },
    });
    expect(mockStore.value).toBe('r2');
    expect(screen.getByText('signedIn')).toBeOnTheScreen();
  });

  it('shows login when the new session cannot be opened', async () => {
    await signedIn();
    mockPost.mockImplementation((path: string) =>
      path === '/auth/login' ? fail(503, 'service_unavailable') : ok(undefined),
    );

    await act(() => session.changePassword('secret123', 'better456'));

    expect(screen.getByText('signedOut')).toBeOnTheScreen();
    expect(mockStore.value).toBeNull();
  });

  it('keeps the session when the current password is wrong', async () => {
    await signedIn();
    mockPost.mockImplementation(() => fail(401, 'invalid_credentials'));

    await expect(act(() => session.changePassword('wrong123', 'better456'))).rejects.toBeInstanceOf(ApiError);
    expect(screen.getByText('signedIn')).toBeOnTheScreen();
    expect(mockStore.value).toBe('r1');
  });

  it("deletes the account and clears the user's data on the phone (FR-U5)", async () => {
    await signedIn();
    await AsyncStorage.multiSet([
      ['fitplan.trainingDraftId', '3'],
      ['theme.preference', 'dark'],
    ]);

    await act(() => session.deleteAccount('secret123'));

    expect(mockPost).toHaveBeenCalledWith('/users/me/delete', { body: { password: 'secret123' } });
    expect(screen.getByText('signedOut')).toBeOnTheScreen();
    expect(mockStore.value).toBeNull();
    expect(await AsyncStorage.getAllKeys()).toEqual(['theme.preference']);
  });

  it('keeps everything when the deletion is refused', async () => {
    await signedIn();
    mockPost.mockImplementation(() => fail(401, 'invalid_credentials'));

    await expect(act(() => session.deleteAccount('wrong123'))).rejects.toBeInstanceOf(ApiError);
    expect(screen.getByText('signedIn')).toBeOnTheScreen();
    expect(mockStore.value).toBe('r1');
  });

  it('signs out and leaves no user data behind for the next account', async () => {
    await signedIn();
    await AsyncStorage.setItem('fitplan.pendingRecognitionId', 'abc');

    await act(() => session.signOut());

    expect(mockPost).toHaveBeenCalledWith('/auth/logout', { body: { refresh_token: 'r1' } });
    expect(await AsyncStorage.getItem('fitplan.pendingRecognitionId')).toBeNull();
    expect(screen.getByText('signedOut')).toBeOnTheScreen();
  });

  it('changes the email and keeps the session', async () => {
    await signedIn();
    mockPost.mockImplementation(() => ok({ ...user, email: 'new@example.com' }));

    await act(() => session.changeEmail('new@example.com', 'secret123'));

    expect(session.user?.email).toBe('new@example.com');
    expect(mockStore.value).toBe('r1');
  });
});
