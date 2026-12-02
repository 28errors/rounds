import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';

const here = path.dirname(fileURLToPath(import.meta.url));
const PYTHON = path.resolve(
  here,
  '../../../api/.venv',
  process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python',
);
const DB_PATH = path.resolve(here, '../../../api/e2e.db');

function dbRows(sql) {
  const script = [
    'import json, sqlite3, sys',
    `con = sqlite3.connect(${JSON.stringify(DB_PATH)})`,
    'try:',
    '    rows = con.execute(sys.argv[1]).fetchall()',
    'finally:',
    '    con.close()',
    'print(json.dumps(rows))',
  ].join('\n');
  const out = execFileSync(PYTHON, ['-c', script, sql], { encoding: 'utf8' });
  const line = out.trim().split(/\r?\n/).filter(Boolean).pop();
  return JSON.parse(line);
}

function countScalar(sql) {
  return dbRows(sql)[0][0];
}

function outboxCount(page) {
  return page.evaluate(
    () =>
      new Promise((resolve, reject) => {
        const open = indexedDB.open('rounds-app');
        open.onerror = () => reject(open.error);
        open.onsuccess = () => {
          const request = open.result.transaction('outbox', 'readonly').objectStore('outbox').count();
          request.onsuccess = () => resolve(request.result);
          request.onerror = () => reject(request.error);
        };
      }),
  );
}

test('offline scan queues, syncs to the server and survives a reload', async ({ page }) => {
  await page.goto('/');
  await expect(page).toHaveURL(/\/login$/);

  await page.getByLabel('Email').fill('guard@demo.invalid');
  await page.getByLabel('Password').fill('Guard!Demo1');
  await page.getByRole('button', { name: 'Log in' }).click();

  // A retried run finds the round already started; only drive setup when it is shown.
  const startHeading = page.getByRole('heading', { name: 'Start a round' });
  await expect(startHeading.or(page.getByRole('heading', { name: 'Scan' }))).toBeVisible();
  if (await startHeading.isVisible()) {
    await page.getByLabel('Site').selectOption({ label: 'Harborview Offices' });
    await expect(page.getByRole('option', { name: 'Day Check' })).toHaveCount(1);
    await page.getByLabel('Route').selectOption({ label: 'Day Check' });
    await page.getByRole('button', { name: 'Start round' }).click();
  }
  await expect(page.getByRole('heading', { name: 'Scan' })).toBeVisible();

  // Real seeded token, taken from the active round's route in route order.
  const scansSoFar = countScalar('select count(*) from scan');
  const offset = scansSoFar % 4;
  const token = dbRows(
    `select c.qr_token from checkpoint c
       join route_checkpoint rc on rc.checkpoint_id = c.id
      where rc.route_id = (select route_id from round where status = 'in_progress'
                            order by started_at desc limit 1)
      order by rc.position limit 1 offset ${offset}`,
  )[0][0];
  const scansForToken = () =>
    countScalar(`select count(*) from scan s join checkpoint c on c.id = s.checkpoint_id where c.qr_token = '${token}'`);
  expect(scansForToken()).toBe(0);

  await page.context().setOffline(true);
  const badge = page.locator('.badge').first();
  await expect(badge).toHaveText('offline');

  await page.getByLabel('Checkpoint code').fill(token);
  await page.getByRole('button', { name: 'Scan' }).click();
  await expect(page.getByText('Recent scans')).toBeVisible();
  expect(await outboxCount(page)).toBe(1);
  expect(scansForToken()).toBe(0);

  await page.context().setOffline(false);
  await expect(badge).toHaveText('synced', { timeout: 20_000 });
  await expect.poll(scansForToken, { timeout: 10_000 }).toBe(1);
  expect(countScalar(`select count(distinct client_id) from scan where checkpoint_id =
    (select id from checkpoint where qr_token = '${token}')`)).toBe(1);

  await page.getByRole('link', { name: 'Progress' }).click();
  await expect(page.getByRole('heading', { name: 'Round progress' })).toBeVisible();
  await expect(page.getByText('No checkpoints scanned yet.')).toHaveCount(0);
  await expect(page.locator('ul > li').first()).toBeVisible();

  await page.reload();
  await expect(page).not.toHaveURL(/\/login$/);
  await expect(page.getByRole('heading', { name: 'Round progress' })).toBeVisible();
  await expect(page.getByLabel('Password')).toHaveCount(0);

  const reopened = await page.context().newPage();
  await reopened.goto('/');
  await expect(reopened.getByRole('heading', { name: 'Scan' })).toBeVisible();
});
