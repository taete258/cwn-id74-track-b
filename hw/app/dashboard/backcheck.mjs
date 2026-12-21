#!/usr/bin/env node
/**
 * Record Vast.ai backcheck video (Billing -> Instances) <= 60 seconds.
 *
 * - Uses storageState from VAST_STORAGE_STATE (outside repository)
 * - Injects CSS/JS blur for email, balance, API key on each page (fail-closed)
 * - Injects corner overlay with live UTC clock (seconds) and nonce
 * - Converts recorded WebM to 1280x720 H.264 MP4 <= 10 MB <= 60s using ffmpeg
 */

import fs from 'node:fs';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { injectAndVerifyBlur } from './vast_shot.mjs';

const execFileAsync = promisify(execFile);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const APP_ROOT = path.resolve(__dirname, '..');

function parseArgs(argv) {
  const opts = {
    billingUrl: process.env.VAST_BILLING_URL || 'https://cloud.vast.ai/billing/',
    instancesUrl: process.env.VAST_INSTANCES_URL || 'https://cloud.vast.ai/instances/',
    out: process.env.BACKCHECK_OUT || 'vast_backcheck.mp4',
    storageState: process.env.VAST_STORAGE_STATE || '',
    nonce: process.env.NONCE || '2s9utb',
    dwellMs: 6000,
    maxSeconds: 55,
    width: 1280,
    height: 720,
    maxBytes: 10_000_000,
  };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--billing-url' && argv[i + 1]) opts.billingUrl = argv[++i];
    else if (a === '--instances-url' && argv[i + 1]) opts.instancesUrl = argv[++i];
    else if (a === '--out' && argv[i + 1]) opts.out = argv[++i];
    else if (a === '--storage-state' && argv[i + 1]) opts.storageState = argv[++i];
    else if (a === '--nonce' && argv[i + 1]) opts.nonce = argv[++i];
    else if (a === '--dwell-ms' && argv[i + 1]) opts.dwellMs = Number(argv[++i]);
    else if (a === '--max-seconds' && argv[i + 1]) opts.maxSeconds = Math.min(60, Number(argv[++i]));
    else if (a === '--help' || a === '-h') {
      console.log(
        'Usage: node backcheck.mjs [--out vast_backcheck.mp4] [--nonce 2s9utb] [--storage-state path.json]'
      );
      process.exit(0);
    }
  }
  return opts;
}

function assertOutsideRepo(filePath) {
  const resolved = path.resolve(filePath);
  const rel = path.relative(APP_ROOT, resolved);
  if (!rel.startsWith('..') && !path.isAbsolute(rel)) {
    throw new Error(`Security error: storageState must be outside repository (${APP_ROOT}): ${resolved}`);
  }
  if (!fs.existsSync(resolved)) {
    throw new Error(`storageState file not found: ${resolved}`);
  }
  return resolved;
}

async function injectCornerOverlay(page, nonce) {
  await page.evaluate((nonceVal) => {
    const existing = document.getElementById('hw-backcheck-overlay');
    if (existing) existing.remove();

    const box = document.createElement('div');
    box.id = 'hw-backcheck-overlay';
    Object.assign(box.style, {
      position: 'fixed',
      top: '10px',
      right: '10px',
      zIndex: '2147483647',
      background: 'rgba(11, 16, 32, 0.90)',
      color: '#f8fafc',
      border: '1px solid #38bdf8',
      borderRadius: '6px',
      padding: '6px 10px',
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
      fontSize: '13px',
      fontWeight: '700',
      pointerEvents: 'none',
    });

    function fmtUtc() {
      const d = new Date();
      const p = (n) => String(n).padStart(2, '0');
      return `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}:${p(d.getUTCSeconds())} UTC`;
    }
    function tick() {
      box.textContent = `${fmtUtc()} | nonce: ${nonceVal}`;
    }
    tick();
    document.body.appendChild(box);
    setInterval(tick, 500);
  }, nonce);
}

async function convertToMp4(webmPath, outMp4, maxSeconds, maxBytes) {
  fs.mkdirSync(path.dirname(path.resolve(outMp4)), { recursive: true });
  for (const crf of ['28', '32']) {
    await execFileAsync(
      'ffmpeg',
      [
        '-y',
        '-i',
        webmPath,
        '-t',
        String(maxSeconds),
        '-vf',
        'scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2',
        '-c:v',
        'libx264',
        '-crf',
        crf,
        '-preset',
        'slow',
        '-pix_fmt',
        'yuv420p',
        outMp4,
      ],
      { timeout: 120000 }
    );
    if (fs.statSync(outMp4).size <= maxBytes || crf === '32') {
      return fs.statSync(outMp4).size;
    }
  }
  return fs.statSync(outMp4).size;
}

async function main() {
  const opts = parseArgs(process.argv);
  if (!opts.storageState) {
    throw new Error('VAST_STORAGE_STATE env or --storage-state is required (must point outside repository)');
  }
  const storagePath = assertOutsideRepo(opts.storageState);
  const tmpVideoDir = fs.mkdtempSync(path.join('/tmp', 'voc-backcheck-'));

  const browser = await chromium.launch({ headless: true });
  let videoPath = null;
  try {
    const context = await browser.newContext({
      storageState: storagePath,
      viewport: { width: opts.width, height: opts.height },
      recordVideo: {
        dir: tmpVideoDir,
        size: { width: opts.width, height: opts.height },
      },
    });
    const page = await context.newPage();

    // 1. Billing page
    await page.goto(opts.billingUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForTimeout(2000);
    await injectAndVerifyBlur(page);
    await injectCornerOverlay(page, opts.nonce);
    await page.waitForTimeout(opts.dwellMs);

    // 2. Instances page (empty)
    await page.goto(opts.instancesUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForTimeout(2000);
    await injectAndVerifyBlur(page);
    await injectCornerOverlay(page, opts.nonce);
    await page.waitForTimeout(opts.dwellMs);

    const video = page.video();
    await context.close();
    videoPath = await video.path();
  } finally {
    await browser.close();
  }

  try {
    const bytes = await convertToMp4(videoPath, opts.out, opts.maxSeconds, opts.maxBytes);
    console.log(JSON.stringify({ ok: true, out: opts.out, bytes, maxSeconds: opts.maxSeconds }));
  } finally {
    fs.rmSync(tmpVideoDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(`backcheck.mjs error: ${err.message}`);
  process.exit(1);
});
