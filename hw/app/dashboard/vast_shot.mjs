#!/usr/bin/env node
/**
 * Capture Vast.ai Instances screenshot with fail-closed privacy blurring.
 *
 * Requirements:
 * - Reads Playwright storageState from env VAST_STORAGE_STATE (must be outside repo).
 * - Injects CSS/JS to blur email, balance, and API keys BEFORE taking screenshot.
 * - If no blur target is found, refuses to save the image and exits non-zero.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const APP_ROOT = path.resolve(__dirname, '..');

function parseArgs(argv) {
  const opts = {
    url: process.env.VAST_INSTANCES_URL || 'https://cloud.vast.ai/instances/',
    out: process.env.VAST_SHOT_PATH || path.join(__dirname, '.runtime', 'vast_latest.jpg'),
    storageState: process.env.VAST_STORAGE_STATE || '',
    width: 1280,
    height: 720,
    quality: 75,
    timeoutMs: 30000,
    waitMs: 2500,
  };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--url' && argv[i + 1]) opts.url = argv[++i];
    else if (a === '--out' && argv[i + 1]) opts.out = argv[++i];
    else if (a === '--storage-state' && argv[i + 1]) opts.storageState = argv[++i];
    else if (a === '--width' && argv[i + 1]) opts.width = Number(argv[++i]);
    else if (a === '--height' && argv[i + 1]) opts.height = Number(argv[++i]);
    else if (a === '--quality' && argv[i + 1]) opts.quality = Number(argv[++i]);
    else if (a === '--wait-ms' && argv[i + 1]) opts.waitMs = Number(argv[++i]);
    else if (a === '--help' || a === '-h') {
      console.log('Usage: node vast_shot.mjs [--out path.jpg] [--url URL] [--storage-state path.json]');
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

export async function injectAndVerifyBlur(page) {
  await page.addStyleTag({
    content: `
      .hw-privacy-blur {
        filter: blur(12px) !important;
        -webkit-filter: blur(12px) !important;
        user-select: none !important;
      }
    `,
  });

  const stats = await page.evaluate(() => {
    const emailRe = /[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/;
    const balanceRe = /(?:credit|balance|ยอด|คงเหลือ)[^$\n]{0,24}\$\s*\d[\d,]*(?:\.\d{1,4})?|\$\s*\d[\d,]*(?:\.\d{1,4})?/i;
    const keyRe = /\b(?:vast_|sk-|ghp_|github_pat_)[A-Za-z0-9_-]{8,}\b/;

    let emailCount = 0;
    let balanceCount = 0;
    let apiKeyCount = 0;
    const blurred = new Set();

    function blurEl(el, kind) {
      if (!el || el.nodeType !== 1 || blurred.has(el)) return;
      el.classList.add('hw-privacy-blur');
      el.setAttribute('data-hw-blurred', kind);
      blurred.add(el);
      if (kind === 'email') emailCount++;
      else if (kind === 'balance') balanceCount++;
      else if (kind === 'apikey') apiKeyCount++;
    }

    const explicitSelectors = [
      ['[data-blur="email"], .user-email, [data-testid*="email"]', 'email'],
      ['[data-blur="balance"], .user-balance, .credit-balance, [data-testid*="balance"], [data-testid*="credit"]', 'balance'],
      ['[data-blur="apikey"], .api-key, [data-testid*="api-key"], [data-testid*="token"]', 'apikey'],
    ];
    for (const [sel, kind] of explicitSelectors) {
      for (const el of document.querySelectorAll(sel)) {
        blurEl(el, kind);
      }
    }

    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const textNodes = [];
    let node;
    while ((node = walker.nextNode())) {
      if (node.nodeValue && node.nodeValue.trim()) {
        textNodes.push(node);
      }
    }

    for (const tn of textNodes) {
      const txt = tn.nodeValue.trim();
      const parent = tn.parentElement;
      if (!parent || parent.closest('script, style, noscript')) continue;
      if (emailRe.test(txt)) {
        blurEl(parent, 'email');
      } else if (keyRe.test(txt)) {
        blurEl(parent, 'apikey');
      } else if (balanceRe.test(txt)) {
        // Avoid blurring GPU $/hr instance pricing when clearly marked /hr; blur account credit/balance
        const isHourlyRate = /\/\s*hr\b|per\s*hour/i.test(txt);
        const inCreditArea = /credit|balance|wallet|billing|ยอด|คงเหลือ/i.test(
          (parent.closest('[class], [id], header, nav, aside, div')?.className || '') + ' ' + txt
        );
        if (!isHourlyRate || inCreditArea) {
          blurEl(parent, 'balance');
        }
      }
    }

    return {
      emailCount,
      balanceCount,
      apiKeyCount,
      totalBlurred: blurred.size,
    };
  });

  if (!stats || stats.totalBlurred === 0) {
    throw new Error(
      'Fail-closed blur check failed: no email, balance, or API key elements found to blur; refusing to save screenshot.'
    );
  }
  return stats;
}

async function main() {
  const opts = parseArgs(process.argv);
  if (!opts.storageState) {
    throw new Error('VAST_STORAGE_STATE env or --storage-state is required (must point outside repository)');
  }
  const storagePath = assertOutsideRepo(opts.storageState);
  fs.mkdirSync(path.dirname(opts.out), { recursive: true });

  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({
      storageState: storagePath,
      viewport: { width: opts.width, height: opts.height },
    });
    const page = await context.newPage();
    await page.goto(opts.url, { waitUntil: 'domcontentloaded', timeout: opts.timeoutMs });
    await page.waitForTimeout(opts.waitMs);

    const blurStats = await injectAndVerifyBlur(page);
    const tmpOut = `${opts.out}.tmp.${process.pid}.jpg`;
    await page.screenshot({
      path: tmpOut,
      type: 'jpeg',
      quality: opts.quality,
      fullPage: false,
    });
    fs.renameSync(tmpOut, opts.out);
    console.log(JSON.stringify({ ok: true, out: opts.out, blur: blurStats }));
  } finally {
    await browser.close();
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((err) => {
    console.error(`vast_shot.mjs error: ${err.message}`);
    process.exit(1);
  });
}
