import Dexie from 'dexie';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { countQueued, startSyncEngine } from '../src/sync/syncEngine.js';

const SCHEMA = { outbox: '++id, &client_id, status, createdAt' };

function newDb(name) {
  const db = new Dexie(name);
  db.version(1).stores(SCHEMA);
  return db;
}

function clientId(index) {
  return `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`;
}

async function seed(db, total) {
  const rows = [];
  for (let i = 1; i <= total; i += 1) {
    rows.push({
      client_id: clientId(i),
      endpoint: '/rounds/r1/scans',
      method: 'POST',
      body: { checkpoint_id: `cp-${i}`, client_id: clientId(i) },
      createdAt: 1700000000000 + i,
      status: 'queued',
      attempts: 0,
    });
  }
  await db.outbox.bulkAdd(rows);
}

function waitIdle(engine) {
  return new Promise((resolve) => {
    if (!engine.getState().sending) {
      resolve(engine.getState());
      return;
    }
    const unsubscribe = engine.subscribe((snapshot) => {
      if (!snapshot.sending) {
        unsubscribe();
        resolve(snapshot);
      }
    });
  });
}

describe('sync engine', () => {
  let db;
  let fetcher;
  let sent;

  beforeEach(() => {
    db = newDb(`rounds-test-${Math.random().toString(36).slice(2)}`);
    sent = [];
    fetcher = vi.fn();
  });

  afterEach(() => {
    db.close();
  });

  it('drains 50 queued scans in order and resumes from the failed row', async () => {
    let failAt = 27;
    let count = 0;
    fetcher.mockImplementation(async (endpoint, options) => {
      count += 1;
      sent.push(options.body.client_id);
      if (count === failAt) throw new Error('network dropped');
      return { ok: true };
    });

    const engine = startSyncEngine({ apiFetch: fetcher, db });
    await waitIdle(engine);
    await seed(db, 50);

    await engine.poke();

    const afterFirst = engine.getState();
    const remaining = await db.outbox.orderBy('id').toArray();
    expect(fetcher).toHaveBeenCalledTimes(27);
    expect(sent).toHaveLength(27);
    expect(sent).toEqual(Array.from({ length: 27 }, (_, i) => clientId(i + 1)));
    expect(remaining.map((row) => row.client_id)).toEqual(
      Array.from({ length: 24 }, (_, i) => clientId(i + 27)),
    );
    expect(remaining.every((row) => row.status === 'queued')).toBe(true);
    expect(remaining[0].attempts).toBe(1);
    expect(afterFirst.lastError).toBe('Error: network dropped');
    expect(afterFirst.sending).toBe(false);
    expect(afterFirst.queued).toBe(24);
    expect(afterFirst.lastSyncAt).not.toBeNull();

    failAt = -1;
    await engine.poke();

    const afterSecond = engine.getState();
    expect(sent).toHaveLength(51);
    expect(sent.slice(27)).toEqual(Array.from({ length: 24 }, (_, i) => clientId(i + 27)));
    expect(await countQueued(db)).toBe(0);
    expect(afterSecond.queued).toBe(0);
    expect(afterSecond.lastError).toBeNull();
    expect(afterSecond.lastSyncAt).toBeGreaterThanOrEqual(afterFirst.lastSyncAt);
  });

  it('does nothing while offline', async () => {
    const engine = startSyncEngine({ apiFetch: fetcher, db });
    await waitIdle(engine);
    window.dispatchEvent(new Event('offline'));
    await seed(db, 3);

    await engine.poke();

    expect(engine.getState().online).toBe(false);
    expect(fetcher).not.toHaveBeenCalled();
    expect(await countQueued(db)).toBe(3);

    window.dispatchEvent(new Event('online'));
    await waitIdle(engine);
    expect(engine.getState().online).toBe(true);
    expect(await countQueued(db)).toBe(0);
  });

  it('notifies subscribers with immutable state snapshots', async () => {
    const engine = startSyncEngine({ apiFetch: fetcher, db });
    await waitIdle(engine);
    const seen = [];
    const unsubscribe = engine.subscribe((snapshot) => seen.push(snapshot));

    await engine.poke();

    unsubscribe();
    expect(seen.length).toBeGreaterThan(0);
    expect(seen[0]).not.toBe(engine.getState());
    expect(seen[0].sending).toBe(true);
  });
});
