import { act, fireEvent, screen } from '@testing-library/react-native';

import { MemoryStore } from '@/offline/local-store';
import { OfflineBanner } from '@/offline/offline-banner';
import { getConnection, reportServerReached, resetConnection, setDeviceOnline } from '@/offline/network';
import { apiPath, withReadCache } from '@/offline/read-cache';
import { setLocalStore } from '@/offline/store';
import { requestSync, resetSyncState, setSyncActive } from '@/offline/sync-runner';
import { renderWithTheme } from '@/test-utils';

const mockSyncOnce = jest.fn();
jest.mock('@/offline/sync', () => ({ syncOnce: (...args: unknown[]) => mockSyncOnce(...args) }));
jest.mock('@/offline/caches', () => ({ refreshCaches: async () => undefined }));

const URL = 'http://10.0.2.2:8000/api/v1';
/** Lets the background write of the cache finish */
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
const plan = JSON.stringify({ id: 3, name: 'Push Pull Legs' });

beforeEach(() => {
  setLocalStore(new MemoryStore());
  resetConnection();
  resetSyncState();
});

describe('read cache (api-rules.md Sync)', () => {
  it('reads the API path of a request', () => {
    expect(apiPath(`${URL}/foods/3?x=1`)).toBe('/foods/3');
  });

  it('gives the active plan back when the server cannot be reached', async () => {
    const send = jest.fn().mockResolvedValueOnce(new Response(plan, { status: 200 }));
    const transport = withReadCache(send);
    await transport(new Request(`${URL}/training-plans/active`));
    await flush();

    send.mockRejectedValueOnce(new TypeError('Network request failed'));
    const offline = await transport(new Request(`${URL}/training-plans/active`));
    expect(offline.status).toBe(200);
    expect(await offline.text()).toBe(plan);
    expect(getConnection().server).toBe(false);

    // Known offline, the copy comes without trying the network
    const again = await transport(new Request(`${URL}/training-plans/active`));
    expect(await again.text()).toBe(plan);
    expect(send).toHaveBeenCalledTimes(2);
  });

  it('keeps "no active plan" too, and nothing of online-only reads', async () => {
    const send = jest
      .fn()
      .mockResolvedValueOnce(new Response('{"code":"not_found","message":"x"}', { status: 404 }))
      .mockResolvedValueOnce(new Response('{"items":[]}', { status: 200 }));
    const transport = withReadCache(send);
    await transport(new Request(`${URL}/diet-plans/active`));
    await transport(new Request(`${URL}/foods?q=ban`));
    await flush();

    setDeviceOnline(false);
    expect((await transport(new Request(`${URL}/diet-plans/active`))).status).toBe(404);
    send.mockRejectedValueOnce(new TypeError('Network request failed'));
    await expect(transport(new Request(`${URL}/foods?q=ban`))).rejects.toThrow('Network request failed');
  });

  it('fails at once offline for a read that is not kept, without waiting for the network', async () => {
    const send = jest.fn();
    reportServerReached(false);
    await expect(withReadCache(send)(new Request(`${URL}/users/me`))).rejects.toThrow('out of reach');
    expect(send).not.toHaveBeenCalled();
  });

  it('marks the server as reached again after an answer', async () => {
    reportServerReached(false);
    const transport = withReadCache(jest.fn().mockResolvedValue(new Response('{}', { status: 200 })));
    await transport(new Request(`${URL}/sync/pull`));
    expect(getConnection().server).toBe(true);
  });
});

describe('OfflineBanner (D-09 offline states)', () => {
  it('shows nothing while signed out or online with everything sent', async () => {
    await renderWithTheme(<OfflineBanner />);
    await act(async () => setDeviceOnline(false));
    expect(screen.queryByText('You are offline')).toBeNull();
    await act(async () => {
      setDeviceOnline(true);
      setSyncActive(true);
    });
    expect(screen.queryByRole('summary')).toBeNull();
  });

  it('says what works offline, and when the server is out of reach', async () => {
    await act(async () => setSyncActive(true));
    await renderWithTheme(<OfflineBanner />);
    await act(async () => setDeviceOnline(false));
    expect(screen.getByText('You are offline')).toBeOnTheScreen();
    expect(screen.getByText(/saved on this phone and sent when you are back online/)).toBeOnTheScreen();
    await act(async () => {
      setDeviceOnline(true);
      reportServerReached(false);
    });
    expect(screen.getByText('Cannot reach the server')).toBeOnTheScreen();
  });

  it('lists what the server did not take until it is dismissed', async () => {
    mockSyncOnce.mockResolvedValueOnce({
      status: 'done',
      notices: [{ client_uuid: 'a', text: 'The meal of 2026-12-03 was changed on the server meanwhile.' }],
    });
    await act(async () => setSyncActive(true));
    await renderWithTheme(<OfflineBanner />);
    await act(() => requestSync());
    expect(screen.getByText('The meal of 2026-12-03 was changed on the server meanwhile.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'OK' }));
    expect(screen.queryByRole('summary')).toBeNull();
  });
});
