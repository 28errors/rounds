import { beforeEach, describe, expect, it } from 'vitest';
import { enqueue, getOutboxDb } from '../src/db/outbox.js';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

describe('outbox', () => {
  beforeEach(async () => {
    await getOutboxDb().outbox.clear();
  });

  it('queues distinct rows and announces each change', async () => {
    const changes = [];
    const onChange = () => changes.push(1);
    window.addEventListener('rounds:outbox-changed', onChange);

    const first = await enqueue('/rounds/r1/scans', 'POST', { checkpoint_id: 'c1' });
    const second = await enqueue('/incidents', 'POST', { body: 'gate left open' });

    window.removeEventListener('rounds:outbox-changed', onChange);

    expect(first).toMatch(UUID);
    expect(second).toMatch(UUID);
    expect(first).not.toBe(second);

    const rows = await getOutboxDb().outbox.orderBy('id').toArray();
    expect(rows).toHaveLength(2);
    expect(rows.map((row) => row.client_id)).toEqual([first, second]);
    expect(rows.every((row) => row.status === 'queued')).toBe(true);
    expect(rows.every((row) => row.attempts === 0)).toBe(true);
    expect(rows.every((row) => typeof row.createdAt === 'number')).toBe(true);
    expect(rows[1].endpoint).toBe('/incidents');
    expect(rows[1].method).toBe('POST');
    expect(rows[1].body).toEqual({ body: 'gate left open', client_id: second });
    expect(changes).toHaveLength(2);
  });

  it('rejects a duplicate client_id at the storage layer', async () => {
    const clientId = await enqueue('/rounds/r1/scans', 'POST', { checkpoint_id: 'c1' });
    const row = await getOutboxDb().outbox.where('client_id').equals(clientId).first();

    const duplicate = getOutboxDb().outbox.add({ ...row, id: undefined });

    await expect(duplicate).rejects.toBeTruthy();
  });
});
