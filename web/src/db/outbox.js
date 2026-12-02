import Dexie from 'dexie';

let db = null;

export function getOutboxDb() {
  if (!db) {
    db = new Dexie('rounds-app');
    db.version(1).stores({ outbox: '++id, &client_id, status, createdAt' });
  }
  return db;
}

export async function enqueue(endpoint, method, body) {
  const clientId = crypto.randomUUID();
  const enriched = body ? { ...body, client_id: clientId } : undefined;
  await getOutboxDb().outbox.add({
    client_id: clientId,
    endpoint,
    method,
    body: enriched,
    createdAt: Date.now(),
    status: 'queued',
    attempts: 0,
  });
  window.dispatchEvent(new Event('rounds:outbox-changed'));
  return clientId;
}
