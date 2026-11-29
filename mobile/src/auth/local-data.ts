import AsyncStorage from '@react-native-async-storage/async-storage';

/** Keys of one user's data on the phone (drafts, a scan under review); the theme is the phone's own */
const USER_KEY_PREFIX = 'fitplan.';

type Cleanup = () => Promise<void>;
const cleanups = new Set<Cleanup>();

/** Something else to clear with the user's data, for example scheduled reminders (M-12) */
export function onClearUserData(cleanup: Cleanup): () => void {
  cleanups.add(cleanup);
  return () => cleanups.delete(cleanup);
}

/**
 * Removes what the signed-in user left on the phone: after a sign-out the next account
 * starts clean, and after deleting the account nothing of it stays (FR-U5). Never throws.
 */
export async function clearUserData(): Promise<void> {
  try {
    const keys = await AsyncStorage.getAllKeys();
    await AsyncStorage.multiRemove(keys.filter((key) => key.startsWith(USER_KEY_PREFIX)));
  } catch {
    // Storage that cannot be read holds nothing to clear
  }
  await Promise.all([...cleanups].map((cleanup) => cleanup().catch(() => undefined)));
}
