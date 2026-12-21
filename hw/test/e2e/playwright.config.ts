import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './specs',
  workers: 1, // TC share one database
  fullyParallel: false,
  retries: 0,
  timeout: 240_000,
  reporter: [['list'], ['json', { outputFile: process.env.PW_JSON ?? 'results/run.json' }]],
  use: {
    baseURL: process.env.BASE_URL ?? 'http://127.0.0.1:3430',
    viewport: { width: 1100, height: 700 },
    video: { mode: 'on', size: { width: 1100, height: 700 } },
    actionTimeout: 15_000,
  },
});
