import * as Network from 'expo-network';
import { useSyncExternalStore } from 'react';

/**
 * Whether requests can reach the server (NFR-OFF). Two signals: the phone's connection
 * (expo-network) and the last request (a network error means the server is out of reach
 * even with Wi-Fi on; any answer means it is back).
 */
export type Connection = { device: boolean; server: boolean };

let connection: Connection = { device: true, server: true };
const listeners = new Set<() => void>();

function update(next: Partial<Connection>) {
  const merged = { ...connection, ...next };
  if (merged.device === connection.device && merged.server === connection.server) return;
  connection = merged;
  listeners.forEach((listener) => listener());
}

/** Online: the phone has a connection and the last request reached the server */
export const isOnline = () => connection.device && connection.server;

export const getConnection = () => connection;

/** Called by the transport after each request */
export function reportServerReached(reached: boolean) {
  update({ server: reached });
}

export function setDeviceOnline(device: boolean) {
  // A new connection is worth a try: the server may be reachable again
  update(device && !connection.device ? { device, server: true } : { device });
}

/** Calls the listener after every change; returns the unsubscribe function */
export function subscribeConnection(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

const connected = (state: Network.NetworkState) => state.isConnected !== false && state.isInternetReachable !== false;

/** Follows the phone's connection until the returned function is called */
export function watchDevice(): () => void {
  let active = true;
  Network.getNetworkStateAsync()
    .then((state) => active && setDeviceOnline(connected(state)))
    .catch(() => undefined);
  const subscription = Network.addNetworkStateListener((state) => setDeviceOnline(connected(state)));
  return () => {
    active = false;
    subscription.remove();
  };
}

/** The connection, re-rendering on change */
export function useConnection(): Connection {
  return useSyncExternalStore(subscribeConnection, getConnection, getConnection);
}

/** For tests */
export function resetConnection() {
  connection = { device: true, server: true };
  listeners.forEach((listener) => listener());
}
