import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';
import type { Entity, LocalRow, LocalStore, QueuedChange } from '@/offline/local-store';
import { dayOf, isUnreachable } from '@/offline/local-logs';
import { compactQueue, isNewer, needsBase, PUSH_LIMIT, toPushItem } from '@/offline/queue';

type Schemas = components['schemas'];
/** What applying a push result reads of SyncPushResult */
type PushResult = Pick<Schemas['SyncPushResult'], 'status' | 'updated_at'> & {
  server_copy: unknown;
  error: { message: string } | null;
};
type PullChange = Schemas['SyncChange'];

const CURSOR_KEY = 'sync.cursor';
export const PULL_LIMIT = 100;

/** What a sync run tells the user: changes made offline that the server did not take as they were */
export type SyncNotice = { client_uuid: string; text: string };

export type SyncOutcome =
  | { status: 'done'; notices: SyncNotice[] }
  /** The server could not be reached; the queue stays */
  | { status: 'unreachable'; notices: SyncNotice[] };

const LABEL: Record<Entity, string> = {
  workout: 'workout',
  nutrition_log: 'meal',
  body_metrics: 'body measurement',
};

function describe(row: LocalRow | null, change: QueuedChange): string {
  const day = row?.day ? ` of ${row.day}` : '';
  return `The ${LABEL[change.entity]}${day}`;
}

const isTombstone = (copy: unknown): copy is { deleted_at: string } =>
  typeof copy === 'object' && copy !== null && 'deleted_at' in copy && (copy as { data?: unknown }).data === null;

/** Applies one push result to the phone and drops the change from the queue */
async function applyResult(
  store: LocalStore,
  change: QueuedChange,
  result: PushResult,
  notices: SyncNotice[],
): Promise<void> {
  const row = await store.row(change.entity, change.client_uuid);
  switch (result.status) {
    case 'applied':
    case 'unchanged':
      // updated_at becomes the next base_updated_at of this log
      if (row) await store.putRow({ ...row, on_server: true, updated_at: result.updated_at, deleted: change.deleted });
      break;
    case 'conflict': {
      // The server copy wins and replaces the phone's (tasks.md M-20)
      const copy = result.server_copy;
      if (isTombstone(copy) || copy === null) {
        if (row) await store.putRow({ ...row, on_server: true, updated_at: null, deleted: true });
        notices.push({
          client_uuid: change.client_uuid,
          text: `${describe(row, change)} was deleted on another device, so your change made offline was not saved.`,
        });
      } else {
        const serverUuid = (copy as { client_uuid?: string | null }).client_uuid ?? change.client_uuid;
        if (serverUuid !== change.client_uuid && row) await store.putRow({ ...row, deleted: true });
        await store.putRow({
          entity: change.entity,
          client_uuid: serverUuid,
          updated_at: null,
          on_server: true,
          deleted: false,
          day: dayOf(change.entity, copy),
          data: copy,
        });
        notices.push({
          client_uuid: change.client_uuid,
          text: `${describe(row, change)} was changed on the server meanwhile. The server's version is kept; your change made offline was not saved.`,
        });
      }
      break;
    }
    case 'rejected': {
      // Nothing was stored; a log the server never had disappears from the phone. A rejected edit
      // leaves the phone's row wrong, so the next pull downloads everything again
      if (row && !row.on_server) await store.putRow({ ...row, deleted: true });
      if (row?.on_server) await store.setValue(CURSOR_KEY, null);
      const reason = result.error?.message ? ` ${result.error.message}` : '';
      notices.push({
        client_uuid: change.client_uuid,
        text: `${describe(row, change)} saved offline could not be saved on the server.${reason}`,
      });
      break;
    }
  }
  await store.removeFromQueue([change.seq]);
}

/** Pushes the queue in pages of at most 200, oldest first */
async function push(store: LocalStore, notices: SyncNotice[]): Promise<void> {
  const rowOf = new Map<string, LocalRow | null>();
  const queue = await store.queue();
  for (const change of queue) {
    const key = `${change.entity}/${change.client_uuid}`;
    if (!rowOf.has(key)) rowOf.set(key, await store.row(change.entity, change.client_uuid));
  }
  const row = (change: Pick<QueuedChange, 'entity' | 'client_uuid'>) =>
    rowOf.get(`${change.entity}/${change.client_uuid}`) ?? null;

  const dropped = compactQueue(queue, (entity, clientUuid) => row({ entity, client_uuid: clientUuid }));
  await store.removeFromQueue(dropped);
  const remaining = queue.filter((change) => !dropped.includes(change.seq));

  for (let start = 0; start < remaining.length; start += PUSH_LIMIT) {
    const page = remaining.slice(start, start + PUSH_LIMIT);
    const { results } = await unwrap(
      api.POST('/sync/push', {
        // The Input schemas of the entities, built by the screens as for the online endpoints
        body: { changes: page.map((change) => toPushItem(change, row(change))) as Schemas['SyncPushItem'][] },
      }),
    );
    for (const [index, change] of page.entries()) {
      const result = results[index];
      if (result) await applyResult(store, change, result, notices);
    }
  }
}

/** Applies one pulled change: by client UUID, the newer `updated_at` wins (api-rules.md Sync) */
async function applyChange(store: LocalStore, change: PullChange, pending: Set<string>): Promise<void> {
  const entity = change.entity as Entity;
  // A change made on the phone meanwhile goes with the next push, which settles it
  if (pending.has(`${entity}/${change.client_uuid}`)) return;
  const local = await store.row(entity, change.client_uuid);
  // The same time again (the 60 s overlap, or the row just pushed) is applied: it brings the server's data
  if (local && isNewer(local.updated_at, change.updated_at)) return;

  if (change.deleted_at !== null || change.data === null) {
    await store.putRow({
      entity,
      client_uuid: change.client_uuid,
      updated_at: change.updated_at,
      on_server: true,
      deleted: true,
      day: local?.day ?? '',
      data: local?.data ?? null,
    });
    return;
  }
  const day = dayOf(entity, change.data);
  await store.putRow({
    entity,
    client_uuid: change.client_uuid,
    updated_at: change.updated_at,
    on_server: true,
    deleted: false,
    day,
    data: change.data,
  });
  if (entity === 'body_metrics') {
    // One live measurement per day: the pulled one replaces the phone's row of that day
    for (const other of await store.rows('body_metrics')) {
      if (
        other.client_uuid !== change.client_uuid &&
        other.day === day &&
        !other.deleted &&
        !pending.has(`body_metrics/${other.client_uuid}`)
      ) {
        await store.putRow({ ...other, deleted: true });
      }
    }
  }
}

/** Pulls every page since the stored cursor, which is kept as the server gives it */
async function pull(store: LocalStore): Promise<void> {
  let cursor = await store.getValue(CURSOR_KEY);
  for (;;) {
    const page = await unwrap(
      api.GET('/sync/pull', { params: { query: { limit: PULL_LIMIT, ...(cursor ? { cursor } : {}) } } }),
    );
    const pending = new Set((await store.queue()).map((change) => `${change.entity}/${change.client_uuid}`));
    for (const change of page.changes) await applyChange(store, change, pending);
    cursor = page.next_cursor;
    await store.setValue(CURSOR_KEY, cursor);
    if (!page.has_more || page.changes.length === 0) return;
  }
}

/**
 * One sync run (api-rules.md Sync): push first, then pull. A row saved online whose
 * `updated_at` is not known yet is pulled first, so its delete carries the right base.
 */
export async function syncOnce(store: LocalStore): Promise<SyncOutcome> {
  const notices: SyncNotice[] = [];
  try {
    const queue = await store.queue();
    for (const change of queue) {
      if (needsBase(change, await store.row(change.entity, change.client_uuid))) {
        await pull(store);
        break;
      }
    }
    await push(store, notices);
    await pull(store);
    return { status: 'done', notices };
  } catch (error) {
    if (isUnreachable(error)) return { status: 'unreachable', notices };
    throw error;
  }
}
