import { request } from '@playwright/test';
import { API_URL, APP_API_URL, BASE_URL, QUOTA_USER, USER } from './env';

/** Fail fast, with a useful message, when the app, the API or the seeded accounts are missing. */
export default async function globalSetup(): Promise<void> {
  const http = await request.newContext();
  try {
    const app = await http.get(`${BASE_URL}/login/`).catch(() => null);
    if (!app?.ok()) throw new Error(`The app is not reachable at E2E_BASE_URL=${BASE_URL}`);
    for (const account of [USER, QUOTA_USER]) {
      const resp = await http
        .post(`${API_URL}/api/v1/auth/login`, { data: account })
        .catch(() => null);
      if (!resp) throw new Error(`The API is not reachable at E2E_API_URL=${API_URL}`);
      if (!resp.ok()) {
        throw new Error(
          `Cannot log in as ${account.email} (${resp.status()}): seed the e2e accounts first (see playwright.config.ts)`,
        );
      }
    }
    console.log(`e2e: app ${BASE_URL}, API ${API_URL}${APP_API_URL !== API_URL ? ` (proxied from ${APP_API_URL})` : ''}`);
  } finally {
    await http.dispose();
  }
}
