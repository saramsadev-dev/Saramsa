/**
 * The REAL-LLM browser smoke (project `real`, tests tagged @real under e2e-real/): the deployed
 * app and API with the API's real Azure OpenAI model. It does not use the fake-LLM suite's
 * fixtures or request proxy (playwright.config.ts / e2e/), and it starts nothing: point it at a
 * running app and API (see e2e-real/support/env.ts).
 *
 *   REAL_BASE_URL=https://staging... REAL_API_URL=https://staging-api... \
 *     REAL_EMAIL=... REAL_PASSWORD=... npm run test:e2e:real
 *
 * CI: .github/workflows/e2e-real.yml (PRs into staging / master, against staging) and
 * real-ai-release.yml (before a production release). One run costs ~$0.01-0.02 of model time.
 */

import { defineConfig, devices } from '@playwright/test';
import { REAL_BASE_URL } from './e2e-real/support/env';

export default defineConfig({
  testDir: './e2e-real',
  globalSetup: './e2e-real/support/global-setup.ts',
  grep: /@real/,
  fullyParallel: false,
  workers: 1,
  // A real model run is slow and costs money: retry once in CI only.
  retries: process.env.CI ? 1 : 0,
  timeout: 12 * 60_000,
  expect: { timeout: 20_000 },
  outputDir: './test-results-real',
  use: {
    baseURL: REAL_BASE_URL,
    headless: true,
    viewport: { width: 1400, height: 900 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [{ name: 'real', use: { ...devices['Desktop Chrome'], viewport: { width: 1400, height: 900 } } }],
  reporter: process.env.CI
    ? [['html', { open: 'never', outputFolder: 'playwright-report-real' }], ['github'], ['list']]
    : [['list'], ['html', { open: 'never', outputFolder: 'playwright-report-real' }]],
});
