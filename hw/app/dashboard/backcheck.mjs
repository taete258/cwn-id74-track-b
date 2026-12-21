#!/usr/bin/env node
/**
 * Record Vast.ai post-teardown backcheck video (Billing -> Instances) <= 60s.
 *
 * - Uses VAST_STORAGE_STATE from env (outside repository)
 * - Blurs email, balance/credit, and API key before recording/showing each page
 * - Aborts WITHOUT saving output video if required blur targets are not found
 * - Overlays live UTC clock, nonce, and tag in the top-right corner
 * - Outputs 1280x720 MP4 (<= 60s, <= 10 MB) via ffmpeg
 */

import { execFile } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { promisify } from 'node:util';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { chromium } from 'playwright';


const execFileAsync = promisify(execFile);
const HERE = path.dirname(fileURLToPath(import.meta.url));
// Storage state must live outside the repository (same rule as vast_shot.mjs).
function resolveStorageStatePath(env = process.env) {
  const raw = (env.VAST_STORAGE_STATE || '').trim();
  if (!raw) throw new Error('VAST_STORAGE_STATE env var is required (file outside the repository)');
  const resolved = path.resolve(raw);
  if (!fs.existsSync(resolved)) throw new Error(`VAST_STORAGE_STATE file not found: ${resolved}`);
  const rel = path.relative(path.resolve(HERE, '..'), resolved);
  if (!rel.startsWith('..') && !path.isAbsolute(rel)) throw new Error(`VAST_STORAGE_STATE must be outside the repository, got: ${resolved}`);
  return resolved;
}
const MAX_VIDEO_BYTES = 10_000_000; // 10 MB

async function injectCornerOverlay(page, { tag, nonce }) {
  await page.evaluate(
    ({ tagVal, nonceVal }) => {
      const existing = document.getElementById('hw-backcheck-overlay');
      if (existing) existing.remove();
      const box = document.createElement('div');
      box.id = 'hw-backcheck-overlay';
      box.style.cssText = [
        'position:fixed',
        'top:10px',
        'right:10px',
        'z-index:2147483647',
        'background:rgba(11,15,23,0.92)',
        'color:#38bdf8',
        'border:1px solid #1e3a5f',
        'border-radius:8px',
        'padding:6px 10px',
        'font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace',
        'font-size:12px',
        'font-weight:700',
        'line-height:1.4',
        'pointer-events:none',
      ].join(';');

      const utcSpan = document.createElement('div');
      utcSpan.id = 'hw-backcheck-utc';
      const metaSpan = document.createElement('div');
      metaSpan.style.color = '#e5e7eb';
      metaSpan.textContent = `TAG: ${tagVal} | NONCE: ${nonceVal || 'ยังไม่มีข้อมูล'}`;

      box.appendChild(utcSpan);
      box.appendChild(metaSpan);
      document.body.appendChild(box);

      const tick = () => {
        utcSpan.textContent = new Date().toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
      };
      tick();
      if (!window.__hwBackcheckTimer) {
        window.__hwBackcheckTimer = setInterval(tick, 500);
      }
    },
    { tagVal: tag, nonceVal: nonce }
  );
}

async function transcodeToMp4(webmPath, mp4Path) {
  for (const crf of [28, 32, 36]) {
    const tmpMp4 = `${mp4Path}.tmp.${process.pid}.mp4`;
    await execFileAsync(
      'ffmpeg',
      [
        '-y',
        '-i',
        webmPath,
        '-t',
        '58',
        '-vf',
        'scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2',
        '-c:v',
        'libx264',
        '-crf',
        String(crf),
        '-preset',
        'slow',
        '-pix_fmt',
        'yuv420p',
        '-movflags',
        '+faststart',
        tmpMp4,
      ],
      { timeout: 120000 }
    );
    const size = fs.statSync(tmpMp4).size;
    if (size <= MAX_VIDEO_BYTES || crf === 36) {
      fs.renameSync(tmpMp4, mp4Path);
      return { bytes: size, crf, withinLimit: size <= MAX_VIDEO_BYTES };
    }
    fs.unlinkSync(tmpMp4);
  }
}

// Blur exactly what is private: the balance value (read from the top bar "Credit: $X") wherever it appears,
// plus emails and key-like strings. Instance line items (start, end, amount) must stay readable for E1c.
async function blurPrivate(page) {
  return await page.evaluate(() => {
    const leaves = [...document.querySelectorAll('body *')].filter((e) => e.childElementCount === 0);
    const top = leaves.find((e) => /^\s*Credit:\s*\$/.test(e.parentElement?.textContent || '') && /\$\s*\d/.test(e.textContent || ''));
    const bal = top ? top.textContent.trim() : null;
    let balanceCount = 0;
    for (const e of leaves) {
      const t = (e.textContent || '').trim();
      const isBal = bal && t === bal;
      const isPrivate = /[\w.%+-]+@[\w.-]+\.[a-z]{2,}/i.test(t) || /\b[a-f0-9]{32,}\b/i.test(t) || /github_pat_/.test(t);
      if ((isBal || isPrivate) && !e.classList.contains('hw-privacy-blur')) {
        e.classList.add('hw-privacy-blur');
        if (isBal) balanceCount += 1;
      }
    }
    const leaked = bal ? leaves.some((e) => (e.textContent || '').trim() === bal && !e.closest('.hw-privacy-blur')) : false;
    return { bal: Boolean(bal), balanceCount, leaked };
  });
}

async function showBlurred(page, url, { tag, nonce, dwell, scrollToText }) {
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {});
  // wait until the top-bar balance has rendered, so we know what to blur
  await page.waitForFunction(() => /Credit:\s*\$\s*\d/.test(document.body?.innerText || ''), null, { timeout: 15000 });
  await page.addStyleTag({ content: '.hw-privacy-blur{filter:blur(12px)!important;color:transparent!important;text-shadow:0 0 10px rgba(0,0,0,.5)!important}' });
  const st = await blurPrivate(page);
  if (!st.bal || st.balanceCount < 1 || st.leaked) throw new Error(`balance blur failed on ${url}: ${JSON.stringify(st)}`);
  if (scrollToText) {
    const row = page.getByText(scrollToText, { exact: true }).first();
    await row.waitFor({ timeout: 10000 });
    await row.scrollIntoViewIfNeeded();
    await page.evaluate((t) => [...document.querySelectorAll('span,div,p')].find((e) => e.childElementCount === 0 && e.textContent.trim() === t)?.scrollIntoView({ block: 'center' }), scrollToText);
    // Expand the row: Vast shows dates only; the breakdown adds hours used per item (GPU, storage, transfer).
    const box = await row.boundingBox();
    if (box) await page.mouse.click(1186, box.y + box.height / 2);
    await page.waitForTimeout(800);
    await blurPrivate(page);
  }
  await injectCornerOverlay(page, { tag, nonce });
  await page.evaluate(() => { window.__hwShow = true; document.getElementById('hw-hide')?.remove(); });
  const end = Date.now() + dwell;
  while (Date.now() < end) {
    const s2 = await blurPrivate(page); // re-blur anything the SPA re-renders
    if (s2.leaked) throw new Error(`balance re-rendered unblurred on ${url}`);
    await page.waitForTimeout(400);
  }
}

export async function recordBackcheck({
  billingUrl = process.env.VAST_BILLING_URL || 'https://cloud.vast.ai/billing/',
  instancesUrl = process.env.VAST_INSTANCES_URL || 'https://cloud.vast.ai/instances/',
  outPath = process.env.BACKCHECK_OUT || path.join(HERE, 'vast_backcheck.mp4'),
  instanceId = process.env.VAST_INSTANCE_ID || '',
  storageStatePath = resolveStorageStatePath(),
  tag = process.env.STUDENT_TAG || 'hw-74b-2s9utb',
  nonce = process.env.NONCE || '',
  dwellMs = Number(process.env.BACKCHECK_DWELL_MS || 6000),
} = {}) {
  const safeDwell = Math.min(Math.max(2000, dwellMs), 20000); // keep total <= 60s
  const tmpVideoDir = fs.mkdtempSync(path.join(os.tmpdir(), 'hw-backcheck-'));
  const browser = await chromium.launch({ headless: true });
  let videoPath = null;

  try {
    const context = await browser.newContext({
      storageState: storageStatePath,
      viewport: { width: 1280, height: 720 },
      recordVideo: { dir: tmpVideoDir, size: { width: 1280, height: 720 } },
    });
    await context.addInitScript(() => {
      const add = () => {
        if (window.__hwShow || !document.documentElement || document.getElementById('hw-hide')) return;
        const st = document.createElement('style');
        st.id = 'hw-hide';
        st.textContent = 'html{opacity:0 !important}'; // page stays blank until the balance is blurred
        document.documentElement.appendChild(st);
      };
      new MutationObserver(add).observe(document, { childList: true, subtree: true });
      add();
    });
    const page = await context.newPage();

    // Step 1: Billing page
    await showBlurred(page, billingUrl, { tag, nonce, dwell: safeDwell, scrollToText: instanceId });

    // Step 2: Instances page (empty)
    await showBlurred(page, instancesUrl, { tag, nonce, dwell: safeDwell });

    const video = page.video();
    await context.close();
    videoPath = await video.path();

    const resolvedOut = path.resolve(outPath);
    fs.mkdirSync(path.dirname(resolvedOut), { recursive: true });
    const res = await transcodeToMp4(videoPath, resolvedOut);
    return { outPath: resolvedOut, ...res };
  } finally {
    await browser.close().catch(() => {});
    fs.rmSync(tmpVideoDir, { recursive: true, force: true });
  }
}

async function main() {
  const args = process.argv.slice(2);
  const opts = {};
  for (let i = 0; i < args.length; i += 1) {
    if (args[i] === '--out' && args[i + 1]) opts.outPath = args[++i];
    else if (args[i] === '--billing-url' && args[i + 1]) opts.billingUrl = args[++i];
    else if (args[i] === '--instances-url' && args[i + 1]) opts.instancesUrl = args[++i];
    else if (args[i] === '--tag' && args[i + 1]) opts.tag = args[++i];
    else if (args[i] === '--instance-id' && args[i + 1]) opts.instanceId = args[++i];
    else if (args[i] === '--nonce' && args[i + 1]) opts.nonce = args[++i];
    else if (args[i] === '--dwell-ms' && args[i + 1]) opts.dwellMs = Number(args[++i]);
  }
  const res = await recordBackcheck(opts);
  console.log(`[backcheck] saved ${res.outPath} (${(res.bytes / 1024 / 1024).toFixed(2)} MB, crf=${res.crf})`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((err) => {
    console.error(`[backcheck] FATAL: ${err.message}`);
    process.exit(1);
  });
}
