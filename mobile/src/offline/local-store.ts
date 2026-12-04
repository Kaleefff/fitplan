/** The logs that work offline (api-rules.md Sync) */
export type Entity = 'workout' | 'nutrition_log' | 'body_metrics';

/** One log on the phone: pulled from the server, saved online, or saved offline and not sent yet */
export type LocalRow = {
  entity: Entity;
  client_uuid: string;
  /** The server's `updated_at` from the last push result or pull; null when not known yet */
  updated_at: string | null;
  /** The server has this row (saved online, pushed or pulled); false for an offline create not sent yet */
  on_server: boolean;
  deleted: boolean;
  /** `log_date`, or `measured_on` for body metrics */
  day: string;
  /** The GET shape (Workout, NutritionLog, BodyMetrics); a row made offline has a negative id */
  data: unknown;
};

/** A change waiting for the push, with the entity's Input as `data` (null for a delete) */
export type QueuedChange = {
  /** Order of the changes; the push keeps it */
  seq: number;
  entity: Entity;
  client_uuid: string;
  deleted: boolean;
  data: unknown;
};

/** The offline store (M-20): SQLite on the phone, memory in tests and in the web preview */
export interface LocalStore {
  rows(entity: Entity): Promise<LocalRow[]>;
  row(entity: Entity, clientUuid: string): Promise<LocalRow | null>;
  putRow(row: LocalRow): Promise<void>;
  queue(): Promise<QueuedChange[]>;
  addToQueue(change: Omit<QueuedChange, 'seq'>): Promise<void>;
  removeFromQueue(seqs: number[]): Promise<void>;
  getValue(key: string): Promise<string | null>;
  /** null removes the key */
  setValue(key: string, value: string | null): Promise<void>;
  valuesWithPrefix(prefix: string): Promise<string[]>;
  /** Removes everything (sign-out, deleted account) */
  clear(): Promise<void>;
}

const rowKey = (entity: Entity, clientUuid: string) => `${entity}/${clientUuid}`;

export class MemoryStore implements LocalStore {
  private rowMap = new Map<string, LocalRow>();
  private changes: QueuedChange[] = [];
  private values = new Map<string, string>();
  private nextSeq = 1;

  async rows(entity: Entity) {
    return [...this.rowMap.values()].filter((row) => row.entity === entity).map((row) => ({ ...row }));
  }

  async row(entity: Entity, clientUuid: string) {
    const row = this.rowMap.get(rowKey(entity, clientUuid));
    return row ? { ...row } : null;
  }

  async putRow(row: LocalRow) {
    this.rowMap.set(rowKey(row.entity, row.client_uuid), { ...row });
  }

  async queue() {
    return this.changes.map((change) => ({ ...change }));
  }

  async addToQueue(change: Omit<QueuedChange, 'seq'>) {
    this.changes.push({ ...change, seq: this.nextSeq++ });
  }

  async removeFromQueue(seqs: number[]) {
    const removed = new Set(seqs);
    this.changes = this.changes.filter((change) => !removed.has(change.seq));
  }

  async getValue(key: string) {
    return this.values.get(key) ?? null;
  }

  async setValue(key: string, value: string | null) {
    if (value === null) this.values.delete(key);
    else this.values.set(key, value);
  }

  async valuesWithPrefix(prefix: string) {
    return [...this.values.entries()].filter(([key]) => key.startsWith(prefix)).map(([, value]) => value);
  }

  async clear() {
    this.rowMap.clear();
    this.changes = [];
    this.values.clear();
  }
}
