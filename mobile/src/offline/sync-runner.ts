import { useSyncExternalStore } from 'react';

import { refreshCaches } from '@/offline/caches';
import { localStore } from '@/offline/store';
import { syncOnce, type SyncNotice } from '@/offline/sync';

export type SyncState = {
  /** A user is signed in and the sync is on (the offline banner shows only then) */
  active: boolean;
  running: boolean;
  /** Logs changed on the phone and not on the server yet */
  pending: number;
  /** What the user should know about the last runs, until dismissed */
  notices: SyncNotice[];
  /** The last run could not reach the server */
  failed: boolean;
};

let state: SyncState = { active: false, running: false, pending: 0, notices: [], failed: false };
const listeners = new Set<() => void>();

function setState(change: Partial<SyncState>) {
  state = { ...state, ...change };
  listeners.forEach((listener) => listener());
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
const getState = () => state;

export function useSyncState(): SyncState {
  return useSyncExternalStore(subscribe, getState, getState);
}

export const syncState = getState;

/** Counts the logs with queued changes */
export async function countPending(): Promise<void> {
  try {
    const queue = await (await localStore()).queue();
    setState({ pending: new Set(queue.map((change) => `${change.entity}/${change.client_uuid}`)).size });
  } catch {
    // The count stays as it was
  }
}

export function setSyncActive(active: boolean) {
  setState(active ? { active } : { active, pending: 0, notices: [], failed: false });
}

export function dismissNotices() {
  setState({ notices: [] });
}

let running: Promise<void> | null = null;
let again = false;

/**
 * Starts a sync run, or one more after the current run when a run is going on (a change
 * made during a push is sent by the next run). Never throws.
 */
export function requestSync(): Promise<void> {
  if (running) {
    again = true;
    return running;
  }
  running = (async () => {
    setState({ running: true });
    try {
      do {
        again = false;
        const outcome = await syncOnce(await localStore());
        setState({
          failed: outcome.status === 'unreachable',
          notices: outcome.notices.length > 0 ? [...state.notices, ...outcome.notices] : state.notices,
        });
        await countPending();
        if (outcome.status === 'done') await refreshCaches();
      } while (again);
    } catch {
      setState({ failed: true });
    } finally {
      running = null;
      setState({ running: false });
    }
  })();
  return running;
}

/** For tests */
export function resetSyncState() {
  state = { active: false, running: false, pending: 0, notices: [], failed: false };
  running = null;
  again = false;
}
