import type { LocalRow, QueuedChange } from '@/offline/local-store';
import { compactQueue, isNewer, toMicros, toPushItem } from '@/offline/queue';

const change = (seq: number, uuid: string, deleted = false): QueuedChange => ({
  seq,
  entity: 'body_metrics',
  client_uuid: uuid,
  deleted,
  data: deleted ? null : { measured_on: '2026-12-01', weight: 80 + seq, client_uuid: uuid },
});

const row = (uuid: string, onServer: boolean, updatedAt: string | null = null): LocalRow => ({
  entity: 'body_metrics',
  client_uuid: uuid,
  updated_at: updatedAt,
  on_server: onServer,
  deleted: false,
  day: '2026-12-01',
  data: {},
});

describe('sync timestamps (api-rules.md Sync)', () => {
  it('compares updated_at to the microsecond', () => {
    expect(isNewer('2026-12-01T10:00:00.000002Z', '2026-12-01T10:00:00.000001Z')).toBe(true);
    expect(isNewer('2026-12-01T10:00:00.000001Z', '2026-12-01T10:00:00.000001Z')).toBe(false);
    expect(isNewer('2026-12-01T11:00:00.5+01:00', '2026-12-01T10:00:00.499999Z')).toBe(true);
    expect(toMicros('2026-12-01T10:00:00Z') + 1).toBe(toMicros('2026-12-01T10:00:00.000001+00:00'));
  });

  it('never takes an unknown time as newer', () => {
    expect(isNewer(null, '2026-12-01T10:00:00Z')).toBe(false);
    expect(isNewer('2026-12-01T10:00:00Z', null)).toBe(true);
  });
});

describe('queue compaction (tasks.md M-20)', () => {
  it('drops a create and a delete of a log the server never got', () => {
    const queue = [change(1, 'a'), change(2, 'b'), change(3, 'a', true)];
    expect(compactQueue(queue, () => null)).toEqual([1, 3]);
  });

  it('turns a create and its edits into one create with the latest data', () => {
    const queue = [change(1, 'a'), change(2, 'a'), change(3, 'a')];
    const dropped = compactQueue(queue, () => row('a', false));
    expect(dropped).toEqual([1, 2]);
    const kept = queue.find((c) => !dropped.includes(c.seq))!;
    expect(toPushItem(kept, row('a', false))).toEqual({
      entity: 'body_metrics',
      client_uuid: 'a',
      deleted: false,
      base_updated_at: null,
      data: { measured_on: '2026-12-01', weight: 83, client_uuid: 'a' },
    });
  });

  it('keeps the delete of a pushed log, with the updated_at of its last push result or pull', () => {
    const pushed = row('a', true, '2026-12-01T10:00:00.123456Z');
    const queue = [change(1, 'a'), change(2, 'a', true)];
    expect(compactQueue(queue, () => pushed)).toEqual([1]);
    expect(toPushItem(queue[1], pushed)).toEqual({
      entity: 'body_metrics',
      client_uuid: 'a',
      deleted: true,
      base_updated_at: '2026-12-01T10:00:00.123456Z',
      data: null,
    });
  });

  it('sends an edit of a pushed body measurement with its base', () => {
    const pushed = row('a', true, '2026-12-01T10:00:00Z');
    expect(toPushItem(change(1, 'a'), pushed).base_updated_at).toBe('2026-12-01T10:00:00Z');
  });
});
