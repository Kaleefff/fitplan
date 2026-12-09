import { useEffect } from 'react';
import { AppState } from 'react-native';

import { onLocalWrite } from '@/offline/local-logs';
import { isOnline, subscribeConnection, watchDevice, getConnection } from '@/offline/network';
import { countPending, requestSync, setSyncActive, syncState } from '@/offline/sync-runner';

/** While the server is out of reach with the phone online, it is tried again this often */
export const RETRY_MS = 30_000;

/**
 * Runs the sync (tasks.md M-20) while a user is signed in: at app start, when the connection
 * comes back, when the app returns to the front, and after a log is saved while online.
 * Renders nothing.
 */
export function OfflineSync() {
  useEffect(() => {
    setSyncActive(true);
    const stopWatching = watchDevice();
    countPending();
    requestSync();

    let wasOnline = isOnline();
    const stopConnection = subscribeConnection(() => {
      const online = isOnline();
      if (online && !wasOnline) requestSync();
      wasOnline = online;
    });
    const stopWrites = onLocalWrite(() => {
      countPending();
      if (isOnline()) requestSync();
    });
    const appState = AppState.addEventListener('change', (next) => {
      if (next === 'active') requestSync();
    });
    // The phone is online but the server did not answer: try again now and then
    const timer = setInterval(() => {
      if (getConnection().device && (!isOnline() || syncState().failed)) requestSync();
    }, RETRY_MS);

    return () => {
      stopWatching();
      stopConnection();
      stopWrites();
      appState.remove();
      clearInterval(timer);
      setSyncActive(false);
    };
  }, []);
  return null;
}
