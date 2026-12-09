import * as SQLite from 'expo-sqlite';

import type { Entity, LocalRow, LocalStore, QueuedChange } from '@/offline/local-store';

const DATABASE = 'fitplan-offline.db';

// rows: the logs on the phone; queue: changes waiting for the push; kv: cursor, cached reads, foods
const SCHEMA = `
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS rows (
  entity TEXT NOT NULL,
  client_uuid TEXT NOT NULL,
  updated_at TEXT,
  on_server INTEGER NOT NULL,
  deleted INTEGER NOT NULL,
  day TEXT NOT NULL,
  data TEXT NOT NULL,
  PRIMARY KEY (entity, client_uuid)
);
CREATE INDEX IF NOT EXISTS rows_day ON rows (entity, day);
CREATE TABLE IF NOT EXISTS queue (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  entity TEXT NOT NULL,
  client_uuid TEXT NOT NULL,
  deleted INTEGER NOT NULL,
  data TEXT
);
CREATE TABLE IF NOT EXISTS kv (
  key TEXT PRIMARY KEY NOT NULL,
  value TEXT NOT NULL
);
`;

type RowRecord = {
  entity: Entity;
  client_uuid: string;
  updated_at: string | null;
  on_server: number;
  deleted: number;
  day: string;
  data: string;
};

type QueueRecord = { seq: number; entity: Entity; client_uuid: string; deleted: number; data: string | null };

const toRow = (record: RowRecord): LocalRow => ({
  entity: record.entity,
  client_uuid: record.client_uuid,
  updated_at: record.updated_at,
  on_server: record.on_server === 1,
  deleted: record.deleted === 1,
  day: record.day,
  data: JSON.parse(record.data),
});

class SqliteStore implements LocalStore {
  constructor(private db: SQLite.SQLiteDatabase) {}

  async rows(entity: Entity) {
    const records = await this.db.getAllAsync<RowRecord>('SELECT * FROM rows WHERE entity = ?', entity);
    return records.map(toRow);
  }

  async row(entity: Entity, clientUuid: string) {
    const record = await this.db.getFirstAsync<RowRecord>(
      'SELECT * FROM rows WHERE entity = ? AND client_uuid = ?',
      entity,
      clientUuid,
    );
    return record ? toRow(record) : null;
  }

  async putRow(row: LocalRow) {
    await this.db.runAsync(
      'INSERT OR REPLACE INTO rows (entity, client_uuid, updated_at, on_server, deleted, day, data) VALUES (?, ?, ?, ?, ?, ?, ?)',
      row.entity,
      row.client_uuid,
      row.updated_at,
      row.on_server ? 1 : 0,
      row.deleted ? 1 : 0,
      row.day,
      JSON.stringify(row.data ?? null),
    );
  }

  async queue(): Promise<QueuedChange[]> {
    const records = await this.db.getAllAsync<QueueRecord>('SELECT * FROM queue ORDER BY seq');
    return records.map((record) => ({
      seq: record.seq,
      entity: record.entity,
      client_uuid: record.client_uuid,
      deleted: record.deleted === 1,
      data: record.data === null ? null : JSON.parse(record.data),
    }));
  }

  async addToQueue(change: Omit<QueuedChange, 'seq'>) {
    await this.db.runAsync(
      'INSERT INTO queue (entity, client_uuid, deleted, data) VALUES (?, ?, ?, ?)',
      change.entity,
      change.client_uuid,
      change.deleted ? 1 : 0,
      change.data === null ? null : JSON.stringify(change.data),
    );
  }

  async removeFromQueue(seqs: number[]) {
    if (seqs.length === 0) return;
    await this.db.runAsync(`DELETE FROM queue WHERE seq IN (${seqs.map(() => '?').join(', ')})`, ...seqs);
  }

  async getValue(key: string) {
    const record = await this.db.getFirstAsync<{ value: string }>('SELECT value FROM kv WHERE key = ?', key);
    return record?.value ?? null;
  }

  async setValue(key: string, value: string | null) {
    if (value === null) await this.db.runAsync('DELETE FROM kv WHERE key = ?', key);
    else await this.db.runAsync('INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)', key, value);
  }

  async valuesWithPrefix(prefix: string) {
    // substr instead of LIKE: the prefix may hold "_" or "%"
    const records = await this.db.getAllAsync<{ value: string }>(
      'SELECT value FROM kv WHERE substr(key, 1, ?) = ?',
      prefix.length,
      prefix,
    );
    return records.map((record) => record.value);
  }

  async clear() {
    await this.db.execAsync('DELETE FROM rows; DELETE FROM queue; DELETE FROM kv;');
  }
}

export async function openSqliteStore(): Promise<LocalStore> {
  const db = await SQLite.openDatabaseAsync(DATABASE);
  await db.execAsync(SCHEMA);
  return new SqliteStore(db);
}
