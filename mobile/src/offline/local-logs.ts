import { ApiError } from '@/api/errors';
import type { components } from '@/api/schema';
import type { Entity, LocalRow } from '@/offline/local-store';
import { isOnline } from '@/offline/network';
import { localStore } from '@/offline/store';

type Schemas = components['schemas'];
type FoodItem = Schemas['FoodItem'];

/** The day of a log in the GET shape */
export function dayOf(entity: Entity, data: unknown): string {
  const record = (data ?? {}) as { log_date?: string; measured_on?: string };
  return (entity === 'body_metrics' ? record.measured_on : record.log_date) ?? '';
}

// ------------------------------------------------------------ writes

type WriteListener = () => void;
const writeListeners = new Set<WriteListener>();

/** The sync provider listens: a local write while online starts a sync run (tasks.md M-20) */
export function onLocalWrite(listener: WriteListener): () => void {
  writeListeners.add(listener);
  return () => {
    writeListeners.delete(listener);
  };
}

const wrote = () => writeListeners.forEach((listener) => listener());

/** Results that were saved on the phone only; the screens say they are sent later */
const offlineResults = new WeakSet<object>();
export const savedOffline = (result: object) => offlineResults.has(result);

/** Whether an error means the server was not reached, so the change is kept for the sync */
export const isUnreachable = (error: unknown) => error instanceof ApiError && error.status === 0;

let lastLocalId = 0;
/** Negative ids for logs made offline: unique on the phone, never equal to a server id */
export function localId(): number {
  lastLocalId = Math.min(lastLocalId - 1, -Date.now());
  return lastLocalId;
}

type SaveLog<T> = {
  entity: Entity;
  clientUuid: string;
  /** The Input of the online endpoint, also the push `data` */
  input: object;
  online: () => Promise<T>;
  /** The GET shape shown until the sync; `known` is the phone's row of the same log, if any */
  offline: (clientUuid: string, known: LocalRow | null) => T | Promise<T>;
  /** Offline, another log may take the change (body metrics: the live row of the day) */
  offlineUuid?: () => Promise<string>;
  /** The GET shape inside the result (a workout result holds the workout) */
  shapeOf?: (result: T) => unknown;
};

/**
 * Saves online when the server is reachable, otherwise on the phone and in the sync queue.
 * A network error after sending is kept for the sync too: the same `client_uuid` makes the
 * server store it once (api-rules.md Sync).
 */
export async function saveLog<T extends object>(options: SaveLog<T>): Promise<T> {
  const { entity, input, online, offline, offlineUuid, shapeOf = (result: T) => result } = options;
  if (isOnline()) {
    try {
      const result = await online();
      await rememberOnline(entity, options.clientUuid, shapeOf(result));
      return result;
    } catch (error) {
      if (!isUnreachable(error)) throw error;
    }
  }
  const clientUuid = offlineUuid ? await offlineUuid() : options.clientUuid;
  const known = await (await localStore()).row(entity, clientUuid);
  const result = await offline(clientUuid, known);
  await queueChange(entity, clientUuid, shapeOf(result), input);
  offlineResults.add(result);
  return result;
}

/** A log saved online: kept on the phone too; its `updated_at` comes with the next pull */
async function rememberOnline(entity: Entity, clientUuid: string, data: unknown) {
  try {
    const store = await localStore();
    const known = await store.row(entity, clientUuid);
    await store.putRow({
      entity,
      client_uuid: clientUuid,
      updated_at: known?.updated_at ?? null,
      on_server: true,
      deleted: false,
      day: dayOf(entity, data),
      data,
    });
    if (entity === 'body_metrics') await hideOtherRowsOfDay(clientUuid, dayOf(entity, data));
  } catch {
    // The server has it; the next pull brings it to the phone
  }
  wrote();
}

/** A change made offline: the row shows it now, the queue sends it later */
async function queueChange(entity: Entity, clientUuid: string, data: unknown, input: object) {
  const store = await localStore();
  const known = await store.row(entity, clientUuid);
  await store.putRow({
    entity,
    client_uuid: clientUuid,
    updated_at: known?.updated_at ?? null,
    on_server: known?.on_server ?? false,
    deleted: false,
    day: dayOf(entity, data),
    data,
  });
  await store.addToQueue({
    entity,
    client_uuid: clientUuid,
    deleted: false,
    data: { ...input, client_uuid: clientUuid },
  });
  if (entity === 'body_metrics') await hideOtherRowsOfDay(clientUuid, dayOf(entity, data));
  wrote();
}

/** One live body measurement per day: a new one on the phone hides the old one of that day */
async function hideOtherRowsOfDay(clientUuid: string, day: string) {
  const store = await localStore();
  for (const row of await store.rows('body_metrics')) {
    if (row.client_uuid !== clientUuid && row.day === day && !row.deleted) {
      await store.putRow({ ...row, deleted: true });
    }
  }
}

/**
 * Deletes online when the server is reachable and the log is there (`serverId` set),
 * otherwise on the phone, with the delete queued.
 */
export async function deleteLog(
  entity: Entity,
  clientUuid: string,
  serverId: number | null,
  online: (id: number) => Promise<void>,
): Promise<{ offline: boolean }> {
  if (serverId !== null && serverId > 0 && isOnline()) {
    try {
      await online(serverId);
      await markDeleted(entity, clientUuid);
      wrote();
      return { offline: false };
    } catch (error) {
      if (!isUnreachable(error)) throw error;
    }
  }
  const store = await localStore();
  await markDeleted(entity, clientUuid);
  await store.addToQueue({ entity, client_uuid: clientUuid, deleted: true, data: null });
  wrote();
  return { offline: true };
}

async function markDeleted(entity: Entity, clientUuid: string) {
  const store = await localStore();
  const row = await store.row(entity, clientUuid);
  if (row) await store.putRow({ ...row, deleted: true });
}

// ------------------------------------------------------------ reads

/** Changes queued and not sent yet, by client UUID: the last one wins */
async function pendingChanges(entity: Entity): Promise<Map<string, boolean>> {
  const pending = new Map<string, boolean>();
  for (const change of await (await localStore()).queue()) {
    if (change.entity === entity) pending.set(change.client_uuid, change.deleted);
  }
  return pending;
}

/** The live rows of an entity on the phone */
export async function liveRows(entity: Entity): Promise<LocalRow[]> {
  return (await (await localStore()).rows(entity)).filter((row) => !row.deleted);
}

/**
 * A list from the server with the changes not sent yet: logs deleted offline are left out,
 * logs saved offline are added (and replace the server's copy of the same log).
 */
export async function withPending<T extends { client_uuid?: string | null }>(
  entity: Entity,
  fromServer: T[],
  belongs: (data: T) => boolean,
): Promise<T[]> {
  const pending = await pendingChanges(entity);
  if (pending.size === 0) return fromServer;
  const rows = new Map((await (await localStore()).rows(entity)).map((row) => [row.client_uuid, row]));
  const kept = fromServer.filter((item) => !item.client_uuid || !pending.has(item.client_uuid));
  const added = [...pending.entries()]
    .filter(([, deleted]) => !deleted)
    .map(([uuid]) => rows.get(uuid))
    .filter((row): row is LocalRow => row !== undefined && !row.deleted)
    .map((row) => row.data as T)
    .filter(belongs);
  return [...kept, ...added];
}

/** Rethrows anything but "the server was not reached"; then the phone's copy is used */
export function unlessUnreachable(error: unknown): void {
  if (!isUnreachable(error)) throw error;
}

// ------------------------------------------------------------ foods

const FOOD_PREFIX = 'food:';

/** Foods seen online are kept, so meals can be logged offline (api-rules.md Sync) */
export async function rememberFoods(foods: FoodItem[]): Promise<void> {
  try {
    const store = await localStore();
    for (const food of foods) await store.setValue(FOOD_PREFIX + food.id, JSON.stringify(food));
  } catch {
    // Only offline search misses them
  }
}

export async function cachedFood(id: number): Promise<FoodItem | null> {
  const stored = await (await localStore()).getValue(FOOD_PREFIX + id);
  return stored === null ? null : JSON.parse(stored);
}

export async function cachedFoods(): Promise<FoodItem[]> {
  return (await (await localStore()).valuesWithPrefix(FOOD_PREFIX)).map((value) => JSON.parse(value) as FoodItem);
}

/** Offline food search: the kept foods whose name has the text, own foods first */
export async function searchCachedFoods(text: string, limit: number): Promise<FoodItem[]> {
  const query = text.trim().toLowerCase();
  return (await cachedFoods())
    .filter((food) => food.name.toLowerCase().includes(query))
    .sort((a, b) => Number(b.is_custom) - Number(a.is_custom) || a.name.localeCompare(b.name))
    .slice(0, limit);
}
