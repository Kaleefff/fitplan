import { Platform } from 'react-native';

import { onClearUserData } from '@/auth/local-data';
import { MemoryStore, type LocalStore } from '@/offline/local-store';
import { openSqliteStore } from '@/offline/sqlite-store';

let opening: Promise<LocalStore> | null = null;

/** The offline store; the web preview keeps it in memory (expo-sqlite on web needs extra server headers) */
export function localStore(): Promise<LocalStore> {
  if (!opening) {
    opening =
      Platform.OS === 'web'
        ? Promise.resolve(new MemoryStore())
        : openSqliteStore().catch((error) => {
            opening = null;
            throw error;
          });
  }
  return opening;
}

/** Tests use their own store */
export function setLocalStore(store: LocalStore) {
  opening = Promise.resolve(store);
}

// A sign-out or a deleted account leaves no logs, queued changes or cached plans on the phone (FR-U5)
onClearUserData(async () => {
  await (await localStore()).clear();
});
