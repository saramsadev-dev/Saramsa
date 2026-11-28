/**
 * End-to-end tests under saramsa-ai/e2e/: a real browser against the real Next.js app and the
 * real FastAPI backend, with the backend's deterministic fake LLM (LLM_PROVIDER=fake) so runs
 * cost nothing and always produce the same features and work items.
 *
 * Nothing is started from here: point the suite at a running app and API (see e2e/support/env.ts).
 *
 *   CI    .github/workflows/e2e.yml builds the app against the test API and starts both.
 *   Local start a fake-LLM API on a fresh database, seed it, then run against any app:
 *
 *     # backend/, with DATABASE_URL pointing at an empty database
 *     python -m app.cli migrate
 *     python -m app.cli create-admin --email e2e@saramsa.test --password 'E2e-pass-123!' --workspace "E2E Workspace" --first-name E2E --last-name Tester
 *     python -m app.cli create-admin --email e2e-quota@saramsa.test --password 'E2e-pass-123!' --workspace "Quota Workspace"
 *     python -m app.cli set-quota --owner-email e2e-quota@saramsa.test --kind work_item_generation --limit 0
 *     LLM_PROVIDER=fake JOB_RUNNER=inline RATE_LIMIT_ENABLED=false CORS_ORIGINS='["http://localhost:3003"]' \
 *       uvicorn app.main:app --port 8012
 *
 *     # saramsa-ai/; an app built against another API is proxied to E2E_API_URL
 *     E2E_BASE_URL=http://localhost:3003 E2E_API_URL=http://127.0.0.1:8012 \
 *       E2E_APP_API_URL=http://127.0.0.1:8002 npm run test:e2e
 */

import { defineConfig, devices } from '@playwright/test';
import { BASE_URL } from './e2e/support/env';

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/support/global-setup.ts',
  // Each test gets its own browser context (no shared cookies or storage) and its own project.
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: BASE_URL,
    headless: true,
    viewport: { width: 1400, height: 900 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1400, height: 900 } } }],
  reporter: process.env.CI ? [['html', { open: 'never' }], ['github'], ['list']] : [['list'], ['html', { open: 'never' }]],
});
