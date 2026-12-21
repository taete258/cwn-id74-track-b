#!/usr/bin/env node
/**
 * Record web UI interactions as a GIF (10 fps, width 960, <= 20s, <= 3 MB).
 */

import fs from 'node:fs';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright';

const execFileAsync = promisify(execFile);

function parseArgs(argv) {
  const opts = {
    url: 'http://127.0.0.1:3430/telemetry',
    out: 'evidence.gif',
    durationSec: 15,
    fps: 10,
    width: 960,
    height: 540,
    maxBytes: 3_000_000,
    script: '',
    storageState: '',
  };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--url' && argv[i + 1]) opts.url = argv[++i];
    else if (a === '--out' && argv[i + 1]) opts.out = argv[++i];
    else if (a === '--duration' && argv[i + 1]) opts.durationSec = Math.min(20, Number(argv[++i]));
    else if (a === '--script' && argv[i + 1]) opts.script = argv[++i];
    else if (a === '--storage-state' && argv[i + 1]) opts.storageState = argv[++i];
    else if (a === '--width' && argv[i + 1]) opts.width = Number(argv[++i]);
    else if (a === '--height' && argv[i + 1]) opts.height = Number(argv[++i]);
    else if (a === '--help' || a === '-h') {
      console.log(
        'Usage: node web_gif.mjs --url URL --out out.gif [--duration 15] [--script action.mjs] [--storage-state state.json]'
      );
      process.exit(0);
    }
  }
  return opts;
}

async function encodeGif(webmPath, outGif, fps, width, maxSec, maxBytes) {
  fs.mkdirSync(path.dirname(path.resolve(outGif)), { recursive: true });
  const palettePath = `${outGif}.palette.png`;

  for (const maxColors of [256, 128, 64]) {
    try {
      await execFileAsync(
        'ffmpeg',
        [
          '-y',
          '-t',
          String(maxSec),
          '-i',
          webmPath,
          '-vf',
          `fps=${fps},scale=${width}:-1:flags=lanczos,palettegen=max_colors=${maxColors}`,
          palettePath,
        ],
        { timeout: 60000 }
      );
      await execFileAsync(
        'ffmpeg',
        [
          '-y',
          '-t',
          String(maxSec),
          '-i',
          webmPath,
          '-i',
          palettePath,
          '-lavfi',
          `fps=${fps},scale=${width}:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5`,
          outGif,
        ],
        { timeout: 120000 }
      );
      const size = fs.statSync(outGif).size;
      if (size <= maxBytes || maxColors === 64) {
        return { size, maxColors };
      }
    } finally {
      if (fs.existsSync(palettePath)) fs.unlinkSync(palettePath);
    }
  }
  return { size: fs.statSync(outGif).size, maxColors: 64 };
}

async function main() {
  const opts = parseArgs(process.argv);
  const tmpDir = fs.mkdtempSync(path.join('/tmp', 'voc-gif-'));
  const browser = await chromium.launch({ headless: true });
  let videoPath = null;

  try {
    const contextOpts = {
      viewport: { width: opts.width, height: opts.height },
      recordVideo: {
        dir: tmpDir,
        size: { width: opts.width, height: opts.height },
      },
    };
    if (opts.storageState) {
      contextOpts.storageState = path.resolve(opts.storageState);
    }
    const context = await browser.newContext(contextOpts);
    const page = await context.newPage();
    await page.goto(opts.url, { waitUntil: 'domcontentloaded', timeout: 30000 });

    if (opts.script) {
      const mod = await import(pathToFileURL(path.resolve(opts.script)).href);
      if (typeof mod.default === 'function') {
        await mod.default(page);
      } else if (typeof mod.run === 'function') {
        await mod.run(page);
      } else {
        throw new Error(`Script ${opts.script} must export default or run(page) function`);
      }
    } else {
      await page.waitForTimeout(opts.durationSec * 1000);
    }

    const video = page.video();
    await context.close();
    videoPath = await video.path();
  } finally {
    await browser.close();
  }

  try {
    const { size, maxColors } = await encodeGif(
      videoPath,
      opts.out,
      opts.fps,
      opts.width,
      opts.durationSec,
      opts.maxBytes
    );
    if (size > opts.maxBytes) {
      throw new Error(`GIF size ${size} bytes exceeds limit ${opts.maxBytes} bytes`);
    }
    console.log(JSON.stringify({ ok: true, out: opts.out, bytes: size, fps: opts.fps, width: opts.width, maxColors }));
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(`web_gif.mjs error: ${err.message}`);
  process.exit(1);
});
