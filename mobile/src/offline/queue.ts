import type { Entity, LocalRow, QueuedChange } from '@/offline/local-store';

/** At most this many items per push (api-rules.md Sync) */
export const PUSH_LIMIT = 200;

/**
 * Microseconds since 1970 of an ISO date-time; the server compares `updated_at` to the
 * microsecond (api-rules.md Sync), more than a JS Date keeps. NaN when it cannot be read.
 */
export function toMicros(value: string): number {
  const match = /^(.+T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:?\d{2})?$/i.exec(value.trim());
  if (!match) return NaN;
  const [, base, fraction = '', zone = 'Z'] = match;
  const millis = Date.parse(`${base}${zone}`);
  return millis * 1000 + Number(fraction.padEnd(6, '0').slice(0, 6));
}

/** Whether `a` is later than `b`; an unknown time is never later */
export function isNewer(a: string | null, b: string | null): boolean {
  if (a === null) return false;
  if (b === null) return true;
  return toMicros(a) > toMicros(b);
}

type RowOf = (entity: Entity, clientUuid: string) => LocalRow | null;

const keyOf = (change: Pick<QueuedChange, 'entity' | 'client_uuid'>) => `${change.entity}/${change.client_uuid}`;

/**
 * The queued changes to drop before a push (tasks.md M-20). Only the last change of a log
 * counts, so a create followed by edits becomes one create with the latest data; a delete
 * of a log the server never got drops its create too, and nothing is sent.
 */
export function compactQueue(queue: QueuedChange[], rowOf: RowOf): number[] {
  const last = new Map<string, QueuedChange>();
  for (const change of queue) last.set(keyOf(change), change);
  return queue
    .filter((change) => {
      const latest = last.get(keyOf(change))!;
      if (latest.seq !== change.seq) return true;
      return change.deleted && !rowOf(change.entity, change.client_uuid)?.on_server;
    })
    .map((change) => change.seq);
}

export type PushItem = {
  entity: Entity;
  client_uuid: string;
  deleted: boolean;
  base_updated_at: string | null;
  data: unknown;
};

/**
 * The push item of a change: a create without `base_updated_at`; a delete or body-metrics edit
 * of a row on the server with its `updated_at` from the last push result or pull.
 */
export function toPushItem(change: QueuedChange, row: LocalRow | null): PushItem {
  return {
    entity: change.entity,
    client_uuid: change.client_uuid,
    deleted: change.deleted,
    base_updated_at: row?.on_server ? row.updated_at : null,
    data: change.deleted ? null : change.data,
  };
}

/** A change of a row the server has, whose `updated_at` is not known yet (saved online, not pulled) */
export const needsBase = (change: QueuedChange, row: LocalRow | null) =>
  row !== null && row.on_server && row.updated_at === null;
