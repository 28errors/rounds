import { apiFetch } from '../api/client.js';
import { getOutboxDb } from '../db/outbox.js';

const POLL_MS = 30000;

export async function countQueued(db) {
  return db.outbox.where('status').equals('queued').count();
}

export function startSyncEngine({ apiFetch: fetcher = apiFetch, db = getOutboxDb() } = {}) {
  const state = {
    online: typeof navigator === 'undefined' ? true : navigator.onLine,
    queued: 0,
    sending: false,
    lastSyncAt: null,
    lastError: null,
  };
  const subscribers = new Set();

  function emit() {
    const snapshot = { ...state };
    subscribers.forEach((cb) => cb(snapshot));
  }

  async function flush() {
    if (!state.online || state.sending) return;
    state.sending = true;
    emit();
    try {
      for (;;) {
        if (!state.online) break;
        const rows = await db.outbox.where('status').equals('queued').sortBy('id');
        const row = rows[0];
        if (!row) break;
        await db.outbox.update(row.id, { status: 'sending' });
        try {
          await fetcher(row.endpoint, { method: row.method, body: row.body });
        } catch (err) {
          await db.outbox.update(row.id, {
            status: 'queued',
            attempts: (row.attempts || 0) + 1,
          });
          state.lastError = String(err);
          break;
        }
        await db.outbox.delete(row.id);
        state.lastSyncAt = Date.now();
        state.lastError = null;
        state.queued = await countQueued(db);
        emit();
      }
    } finally {
      state.queued = await countQueued(db);
      state.sending = false;
      emit();
    }
  }

  function poke() {
    return flush();
  }

  function subscribe(cb) {
    subscribers.add(cb);
    return () => subscribers.delete(cb);
  }

  const onOnline = () => {
    state.online = true;
    emit();
    poke().catch(() => {});
  };
  const onOffline = () => {
    state.online = false;
    emit();
  };
  const onOutboxChanged = () => {
    poke().catch(() => {});
  };

  window.addEventListener('online', onOnline);
  window.addEventListener('offline', onOffline);
  window.addEventListener('rounds:outbox-changed', onOutboxChanged);
  setInterval(() => {
    poke().catch(() => {});
  }, POLL_MS);

  poke().catch(() => {});

  return { poke, subscribe, getState: () => ({ ...state }) };
}

let defaultEngine = null;

export function startDefaultSyncEngine() {
  if (!defaultEngine) defaultEngine = startSyncEngine();
  return defaultEngine;
}

export function subscribeSync(callback) {
  return startDefaultSyncEngine().subscribe(callback);
}

export function getSyncState() {
  return startDefaultSyncEngine().getState();
}
