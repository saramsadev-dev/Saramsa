import { request } from '@playwright/test';
import { REAL_API_URL, REAL_BASE_URL, REAL_EMAIL, REAL_PASSWORD } from './env';

/** Fail fast, with a clear message, when the app, the API or the account is missing. */
export default async function globalSetup(): Promise<void> {
  if (!REAL_EMAIL || !REAL_PASSWORD) {
    throw new Error('Real browser smoke: set REAL_EMAIL and REAL_PASSWORD (and REAL_BASE_URL / REAL_API_URL)');
  }
  const http = await request.newContext();
  try {
    const app = await http.get(`${REAL_BASE_URL}/login/`).catch(() => null);
    if (!app?.ok()) throw new Error(`The app is not reachable at REAL_BASE_URL=${REAL_BASE_URL}`);
    const ready = await http.get(`${REAL_API_URL}/health/ready`).catch(() => null);
    if (!ready?.ok()) throw new Error(`The API is not ready at REAL_API_URL=${REAL_API_URL}/health/ready`);
    const login = await http.post(`${REAL_API_URL}/api/v1/auth/login`, { data: { email: REAL_EMAIL, password: REAL_PASSWORD } });
    if (!login.ok()) throw new Error(`Cannot log in as ${REAL_EMAIL} (${login.status()}) at ${REAL_API_URL}`);
    console.log(`real smoke: app ${REAL_BASE_URL}, API ${REAL_API_URL}, account ${REAL_EMAIL}`);
  } finally {
    await http.dispose();
  }
}
