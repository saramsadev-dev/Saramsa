/**
 * Where the e2e suite finds the app, the API and its seeded accounts.
 *
 *   E2E_BASE_URL      the Next.js app                         (default http://localhost:3001)
 *   E2E_API_URL       the API the tests should talk to        (default http://127.0.0.1:8000)
 *   E2E_APP_API_URL   the API the app was built against       (default: E2E_API_URL)
 *
 * When the app was built against another API than the one under test (a dev server wired to
 * the shared dev API), every request the page makes to E2E_APP_API_URL is forwarded to
 * E2E_API_URL (see `proxy.ts`), so the browser only ever reaches the test API.
 *
 * The API must run with LLM_PROVIDER=fake and two seeded accounts (see `.github/workflows/e2e.yml`):
 * E2E_EMAIL (a fresh workspace) and E2E_QUOTA_EMAIL (work-item generation quota set to 0).
 */

const trim = (url: string) => url.replace(/\/+$/, '');

export const BASE_URL = trim(process.env.E2E_BASE_URL || 'http://localhost:3001');
export const API_URL = trim(process.env.E2E_API_URL || 'http://127.0.0.1:8000');
export const APP_API_URL = trim(process.env.E2E_APP_API_URL || API_URL);

export interface Account {
  email: string;
  password: string;
}

const PASSWORD = process.env.E2E_PASSWORD || 'E2e-pass-123!';

export const USER: Account = { email: process.env.E2E_EMAIL || 'e2e@saramsa.test', password: PASSWORD };
export const QUOTA_USER: Account = { email: process.env.E2E_QUOTA_EMAIL || 'e2e-quota@saramsa.test', password: PASSWORD };
