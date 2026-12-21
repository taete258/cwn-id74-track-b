#!/usr/bin/env node
/**
 * Drift-free 20s timelapse capturer for Live Training Dashboard.
 *
 * - Captures 1280x720 JPEG (quality <= 70, size <= 150 KB)
 * - Active only when PHASE is 'train' or 'eval'; stops when PHASE changes
 * - Continuous frame numbering: train_0001.jpg / eval_0001.jpg
 * - Drift-free scheduling: nextTick = t0 + k * intervalMs
 * - Uploads immediately via scp to a temp file then atomic mv on remote host, with retries
 */

import fs from 'node:fs';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { chromium } from 'playwright';

const execFileAsync = promisify(execFile);

function parseArgs(argv) {
  const opts = {
    url: process.env.DASHBOARD_URL || 'http://127.0.0.1:8501',
    stateUrl: '',
    outDir: process.env.FRAMES_OUT_DIR || path.join(process.cwd(), 'frames'),
    intervalMs: Number(process.env.CAPTURE_INTERVAL_MS || '20000'),
    width: 1280,
    height: 720,
    quality: 70,
    maxBytes: 150_000,
    remoteHost: process.env.REMOTE_HOST || '',
    remoteDir: process.env.REMOTE_FRAMES_DIR || '~/evidence/evidence/live/timelapse/frames',
    scpRetries: 3,
    maxFrames: 0,
    once: false,
    waitPhase: false,
    noScp: false,
  };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--url' && argv[i + 1]) opts.url = argv[++i];
    else if (a === '--state-url' && argv[i + 1]) opts.stateUrl = argv[++i];
    else if (a === '--out-dir' && argv[i + 1]) opts.outDir = argv[++i];
    else if (a === '--interval-ms' && argv[i + 1]) opts.intervalMs = Number(argv[++i]);
    else if (a === '--quality' && argv[i + 1]) opts.quality = Number(argv[++i]);
    else if (a === '--max-bytes' && argv[i + 1]) opts.maxBytes = Number(argv[++i]);
    else if (a === '--remote-host' && argv[i + 1]) opts.remoteHost = argv[++i];
    else if (a === '--remote-dir' && argv[i + 1]) opts.remoteDir = argv[++i];
    else if (a === '--scp-retries' && argv[i + 1]) opts.scpRetries = Number(argv[++i]);
    else if (a === '--max-frames' && argv[i + 1]) opts.maxFrames = Number(argv[++i]);
    else if (a === '--once') opts.once = true;
    else if (a === '--wait-phase') opts.waitPhase = true;
    else if (a === '--no-scp') opts.noScp = true;
    else if (a === '--help' || a === '-h') {
      console.log(
        'Usage: node capture.mjs [--url URL] [--out-dir DIR] [--interval-ms 20000] [--remote-host HOST] [--remote-dir DIR] [--max-frames N] [--once] [--wait-phase] [--no-scp]'
      );
      process.exit(0);
    }
  }
  if (!opts.stateUrl) {
    opts.stateUrl = `${opts.url.replace(/\/+$/, '')}/api/state`;
  }
  return opts;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchPhase(stateUrl) {
  let data;
  try {
    const res = await fetch(stateUrl, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
    if (!res.ok) return null;
    data = await res.json();
  } catch {
    return null; // tunnel hiccup: caller treats null as "unknown, keep going"
  }
  const phase = data?.agent?.phase ? String(data.agent.phase).trim().toLowerCase() : null;
  return phase;
}

function maxLocalFrameNumber(outDir, phase) {
  if (!fs.existsSync(outDir)) return 0;
  const re = new RegExp(`^${phase}_(\\d+)\\.jpg$`);
  let maxN = 0;
  for (const name of fs.readdirSync(outDir)) {
    const m = name.match(re);
    if (m) {
      const n = Number(m[1]);
      if (n > maxN) maxN = n;
    }
  }
  return maxN;
}

async function maxRemoteFrameNumber(remoteHost, remoteDir, phase) {
  if (!remoteHost) return 0;
  try {
    const { stdout } = await execFileAsync('ssh', [remoteHost, `ls -1 ${remoteDir} 2>/dev/null || true`], {
      timeout: 10000,
    });
    const re = new RegExp(`^${phase}_(\\d+)\\.jpg$`);
    let maxN = 0;
    for (const line of stdout.split(/\r?\n/)) {
      const m = line.trim().match(re);
      if (m) {
        const n = Number(m[1]);
        if (n > maxN) maxN = n;
      }
    }
    return maxN;
  } catch {
    return 0;
  }
}

async function uploadWithRetry(localPath, filename, remoteHost, remoteDir, retries) {
  // Temp file lives outside the evidence repo so the recorder never hashes a half-written frame.
  const tmpDir = '/root/.capture_tmp';
  const remoteTmp = `${tmpDir}/${filename}.tmp.${process.pid}`;
  const remoteFinal = `${remoteDir}/${filename}`;
  let lastErr = null;
  for (let attempt = 1; attempt <= retries; attempt++) {
    try {
      await execFileAsync('ssh', [remoteHost, `mkdir -p ${remoteDir} ${tmpDir}`], { timeout: 15000 });
      await execFileAsync('scp', ['-q', localPath, `${remoteHost}:${remoteTmp}`], { timeout: 30000 });
      await execFileAsync('ssh', [remoteHost, `mv -f ${remoteTmp} ${remoteFinal}`], { timeout: 15000 });
      return true;
    } catch (err) {
      lastErr = err;
      if (attempt < retries) {
        await sleep(1000 * attempt);
      }
    }
  }
  throw new Error(`scp/mv failed after ${retries} attempts: ${lastErr?.message || lastErr}`);
}

async function captureJpegUnderLimit(page, outPath, initialQuality, maxBytes) {
  const qualities = [initialQuality, 60, 50, 40].filter((q, idx, arr) => q <= initialQuality && arr.indexOf(q) === idx);
  for (const q of qualities) {
    const tmpPath = `${outPath}.tmp.${process.pid}.jpg`;
    await page.screenshot({
      path: tmpPath,
      type: 'jpeg',
      quality: q,
      fullPage: false,
    });
    const size = fs.statSync(tmpPath).size;
    if (size <= maxBytes || q === qualities[qualities.length - 1]) {
      fs.renameSync(tmpPath, outPath);
      return { size, quality: q };
    }
    fs.unlinkSync(tmpPath);
  }
  throw new Error('Failed to capture JPEG');
}

async function main() {
  const opts = parseArgs(process.argv);
  fs.mkdirSync(opts.outDir, { recursive: true });

  let phase = await fetchPhase(opts.stateUrl);
  while (phase !== 'train' && phase !== 'eval') {
    if (!opts.waitPhase) {
      console.log(`capture.mjs: current PHASE is '${phase || 'none'}' (not train/eval); exiting.`);
      return;
    }
    console.log(`capture.mjs: waiting for PHASE=train or eval (current='${phase || 'none'}')...`);
    await sleep(2000);
    phase = await fetchPhase(opts.stateUrl);
  }

  const activePhase = phase;
  const localMax = maxLocalFrameNumber(opts.outDir, activePhase);
  const remoteMax = !opts.noScp && opts.remoteHost ? await maxRemoteFrameNumber(opts.remoteHost, opts.remoteDir, activePhase) : 0;
  let frameNum = Math.max(localMax, remoteMax) + 1;

  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({
      viewport: { width: opts.width, height: opts.height },
    });
    const page = await context.newPage();
    await page.goto(opts.url, { waitUntil: 'networkidle', timeout: 30000 });
    await page.waitForTimeout(1000);

    const t0 = Date.now();
    let capturedCount = 0;

    while (true) {
      const currentPhase = await fetchPhase(opts.stateUrl);
      // null = agent briefly unreachable; keep capturing instead of stopping (Track A lost 45 s this way).
      if (currentPhase !== null && currentPhase !== activePhase) {
        console.log(`capture.mjs: PHASE changed from '${activePhase}' to '${currentPhase || 'none'}'; stopping.`);
        break;
      }

      const filename = `${activePhase}_${String(frameNum).padStart(4, '0')}.jpg`;
      const outPath = path.join(opts.outDir, filename);
      const { size, quality } = await captureJpegUnderLimit(page, outPath, opts.quality, opts.maxBytes);

      let uploaded = false;
      if (!opts.noScp && opts.remoteHost) {
        try {
          await uploadWithRetry(outPath, filename, opts.remoteHost, opts.remoteDir, opts.scpRetries);
          uploaded = true;
        } catch (err) {
          console.error(`capture.mjs warning: upload failed for ${filename}: ${err.message}`);
        }
      }

      console.log(
        JSON.stringify({
          ts_utc: new Date().toISOString(),
          phase: activePhase,
          frame: filename,
          bytes: size,
          quality,
          uploaded,
        })
      );

      capturedCount += 1;
      frameNum += 1;

      if (opts.once || (opts.maxFrames > 0 && capturedCount >= opts.maxFrames)) {
        break;
      }

      // Drift-free schedule: align next capture to t0 + capturedCount * intervalMs
      const nextTarget = t0 + capturedCount * opts.intervalMs;
      const delay = Math.max(0, nextTarget - Date.now());
      await sleep(delay);
    }
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(`capture.mjs error: ${err.message}`);
  process.exit(1);
});
