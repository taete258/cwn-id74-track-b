import { test, expect, expectAccepted, login, submit, submitAll, readRows, waitFinal, compose, show, many, APP_DIR, OK, WARN, ALERT, INVALID } from '../helpers';
import fs from 'node:fs';
import path from 'node:path';
import type { Page } from '@playwright/test';

// TEST-PLAN 4.3 · auth, system, FR-07/11/13/14/15/16/17, NFR-05/06
const ACCESS_LOG = path.join(APP_DIR, 'logs', 'nginx_access.log');
const logSize = () => (fs.existsSync(ACCESS_LOG) ? fs.statSync(ACCESS_LOG).size : 0);
const logSince = (from: number) => fs.readFileSync(ACCESS_LOG).subarray(from).toString().trim().split('\n').filter(Boolean);

async function upstreams(page: Page) {
  await login(page, 'admin1');
  await page.goto('/telemetry');
  return page.$$eval('[data-testid=upstream-row]', (els) => els.map((e) => ({ ...(e as HTMLElement).dataset })));
}
async function waitHealthy(page: Page) {
  for (let i = 0; i < 90; i++) {
    const ok = await page.request.get('/api/health').then((r) => r.ok()).catch(() => false);
    if (ok) return;
    await page.waitForTimeout(1000);
  }
  throw new Error('web not healthy after restart');
}

test('TC-AUTH-1 wrong password → stays on /login with error', async ({ page, tc: _ }) => {
  await login(page, 'staff1', 'wrong');
  await expect(page.getByTestId('login-error')).toBeVisible();
  await expect(page.getByTestId('login-error')).not.toBeEmpty();
  expect(new URL(page.url()).pathname).toBe('/login');
});
test('TC-AUTH-2 logout → /results sends back to /login', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  await page.getByRole('button', { name: 'ออกจากระบบ' }).click();
  await page.waitForURL('**/login');
  await page.goto('/results');
  expect(new URL(page.url()).pathname).toBe('/login');
});

test('TC-SYS-1 30 items final within 60 s on 2 upstreams', async ({ page, tc: _ }) => {
  const from = logSize();
  await login(page, 'staff1');
  const t0 = Date.now();
  expectAccepted(await submit(page, many(30, OK)));
  await waitFinal(page, 30, 60_000);
  const secs = (Date.now() - t0) / 1000;
  const ups = await upstreams(page);
  const logUps = new Set(logSince(from).map((l) => l.split('|')[2]).filter(Boolean));
  await show(page, 'TC-SYS-1', [`final in ${secs.toFixed(1)} s`, ...ups.map((u) => `${u.upstream} ${u.state} count=${u.count}`), `nginx_access.log upstreams: ${[...logUps].join(', ')}`]);
  expect(ups).toHaveLength(2);
  expect(ups.every((u) => Number(u.count) > 0)).toBe(true);
  expect(logUps.size).toBe(2);
});

test('TC-SYS-2 stop mock-ai-1, wait 10 s, 20 items → no ERROR', async ({ page, tc: _ }) => {
  try {
    compose('stop mock-ai-1');
    await page.waitForTimeout(10_000);
    await login(page, 'staff1');
    expectAccepted(await submit(page, many(20, OK)));
    const rows = await waitFinal(page, 20, 90_000);
    expect(rows.filter((r) => r.status === 'ERROR')).toHaveLength(0);
  } finally {
    compose('start mock-ai-1');
    await page.waitForTimeout(5_000);
  }
});

test('TC-SYS-3 300 items → one page, newest first', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  const files = many(300, OK);
  // G6 caps queued normal items at 200, so let each batch drain before the next (first run hit 429 at batch 8)
  for (let i = 0; i < 300; i += 30) {
    await submitAll(page, files.slice(i, i + 30));
    await waitFinal(page, i + 30, 60_000);
  }
  const rows = await readRows(page);
  expect(rows).toHaveLength(300);
  const ids = rows.map((r) => Number(r.id));
  expect(ids, 'newest (largest id) first').toEqual([...ids].sort((a, b) => b - a));
  await page.locator('[data-testid=result-row]').last().scrollIntoViewIfNeeded();
});

test('TC-SYS-4 stopped mock-ai-1 shows down, other up, pending back to 0', async ({ page, tc: _ }) => {
  try {
    compose('stop mock-ai-1');
    await login(page, 'staff1');
    const end = Date.now() + 35_000;
    let n = 0;
    while (Date.now() < end) {
      expectAccepted(await submit(page, many(3, OK, n + 1)));
      n += 3;
      await page.waitForTimeout(4_000);
    }
    await waitFinal(page, n);
    const ups = await upstreams(page);
    const pending = await page.getByTestId('telemetry-pending').textContent();
    await show(page, 'telemetry', [...ups.map((u) => `${u.upstream} ${u.state} count=${u.count}`), `pending=${pending}`]);
    expect(ups.find((u) => u.upstream?.endsWith(':8002'))?.state).toBe('down');
    expect(ups.find((u) => u.upstream?.endsWith(':8001'))?.state).toBe('up');
    expect(pending?.trim()).toBe('0');
  } finally {
    compose('start mock-ai-1');
    await page.waitForTimeout(5_000);
  }
});

test('TC-SYS-5 /api/health ok and build-stamp on every page', async ({ page, tc: _ }) => {
  const h = await page.request.get('/api/health');
  expect(await h.json()).toEqual({ status: 'ok' });
  const seen: string[] = [];
  for (const [user, url] of [['', '/login'], ['staff1', '/submit'], ['staff1', '/results'], ['admin1', '/telemetry']]) {
    if (user) await login(page, user);
    await page.goto(url);
    const t = (await page.getByTestId('build-stamp').textContent()) ?? '';
    seen.push(`${url}: ${t}`);
    expect(t).toContain('hw-74b-2s9utb');
    expect(t).toContain('mock');
    expect(t).toMatch(/\b[0-9a-f]{7}\b/);
    // UTC time: ISO "…Z" or "YYYY-MM-DD HH:MM:SS UTC" (first run assumed ISO only)
    expect(t).toMatch(/\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?(Z| UTC)/);
  }
  await show(page, 'build-stamp', seen);
});

test('TC-SYS-6 test API without X-Test-Key → refused, data kept', async ({ page, request, tc: _ }) => {
  await login(page, 'staff1');
  expectAccepted(await submit(page, many(1, OK)));
  const r = await request.post('/api/test/reset');
  const rows = await readRows(page);
  await show(page, 'POST /api/test/reset (no key)', [`HTTP ${r.status()}`, `rows after: ${rows.length}`]);
  expect(r.status()).not.toBe(200);
  expect(rows).toHaveLength(1);
});

test('TC-SYS-7 NGINX without key / wrong key → 401, not forwarded', async ({ page, tc: _ }) => {
  const from = logSize();
  const js = (auth: string) => `fetch('http://nginx:8080/v1/chat/completions',{method:'POST',headers:${auth}}).then(r=>console.log(r.status))`;
  const noKey = compose(`exec -T web node -e "${js('{}')}"`).trim();
  const badKey = compose(`exec -T web node -e "${js(`{Authorization:'Bearer wrong-key'}`)}"`).trim();
  const added = fs.existsSync(ACCESS_LOG) ? logSince(from) : [];
  await show(page, 'NGINX /v1/chat/completions', [`no key → ${noKey}`, `wrong key → ${badKey}`, `new nginx_access.log lines: ${added.length}`]);
  expect([noKey, badKey]).toEqual(['401', '401']);
  expect(added).toHaveLength(0);
});

test('TC-SYS-8 items survive restart of web and db', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  expectAccepted(await submit(page, [OK, WARN, ALERT]));
  const before = (await waitFinal(page, 3)).map((r) => `${r.item}:${r.status}`).sort();
  compose('restart web db');
  await waitHealthy(page);
  await login(page, 'staff1');
  const after = (await readRows(page)).map((r) => `${r.item}:${r.status}`).sort();
  expect(after).toEqual(before);
});

test('TC-FLT-1 actionable tab → ALERT then WARN', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  expectAccepted(await submit(page, [OK, WARN, ALERT, INVALID]));
  await waitFinal(page, 4);
  await page.getByRole('tab', { name: 'ต้องจัดการก่อน' }).click();
  await expect(page.getByTestId('result-row')).toHaveCount(2);
  const statuses = await page.$$eval('[data-testid=result-row]', (els) => els.map((e) => (e as HTMLElement).dataset.status));
  expect(statuses).toEqual(['ALERT', 'WARN']);
});

test('TC-MODEL-1 adapter hash and 200 hidden predictions per model', async ({ page, tc: _ }) => {
  const res = path.resolve(APP_DIR, '../results');
  const card = JSON.parse(fs.readFileSync(path.join(res, 'train/model-card.json'), 'utf8'));
  const ids = (f: string) => fs.readFileSync(path.join(res, 'quality', f), 'utf8').trim().split('\n').map((l) => JSON.parse(l).id as string);
  const trained = ids('predictions.jsonl'), baseline = ids('baseline_predictions.jsonl');
  const files = card.files as { name: string; sha256: string }[];
  await show(page, 'results/', [...files.map((f) => `${f.name} sha256=${f.sha256}`), `predictions: ${trained.length} · baseline: ${baseline.length}`]);
  expect(files.find((f) => f.name === 'adapter.tar.gz')?.sha256).toMatch(/^[0-9a-f]{64}$/);
  expect([trained.length, baseline.length]).toEqual([200, 200]);
  expect([...trained].sort()).toEqual([...baseline].sort());
});

test('TC-SYS-9 dispatcher API without / with wrong X-Test-Key → refused, dispatcher keeps running', async ({ page, request, tc: _ }) => {
  const none = await request.post('/api/test/dispatcher', { data: { paused: true } });
  const bad = await request.post('/api/test/dispatcher', { headers: { 'X-Test-Key': 'wrong-key' }, data: { paused: true } });
  await login(page, 'staff1');
  expectAccepted(await submit(page, many(1, OK)));
  const [row] = await waitFinal(page, 1, 30_000);
  await show(page, 'POST /api/test/dispatcher {paused:true}', [`no key → HTTP ${none.status()}`, `wrong key → HTTP ${bad.status()}`, `item after: ${row.status}`]);
  expect(none.status()).not.toBe(200);
  expect(bad.status()).not.toBe(200);
  expect(row.status).toBe('OK');
});
