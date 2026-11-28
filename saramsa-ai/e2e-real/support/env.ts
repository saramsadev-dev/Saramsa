/**
 * Where the real-LLM browser smoke finds the app, the API and its account. Nothing here talks to
 * a fake model: the API under test runs its real Azure OpenAI deployment.
 *
 *   REAL_BASE_URL       the deployed (or local) Next.js app, e.g. https://staging.example.com
 *   REAL_API_URL        the API that app calls, e.g. https://staging-api.example.com
 *   REAL_EMAIL          an account dedicated to these tests
 *   REAL_PASSWORD
 *   REAL_WORKSPACE_ID   optional: work in this workspace. By default the test creates a temporary
 *                       workspace (fresh quotas, nothing else in it) and deletes it afterwards.
 *   REAL_KEEP_PROJECTS  1 keeps what the test created
 */

const trim = (url: string) => url.replace(/\/+$/, '');

export const REAL_BASE_URL = trim(process.env.REAL_BASE_URL || 'http://localhost:3002');
export const REAL_API_URL = trim(process.env.REAL_API_URL || 'http://127.0.0.1:8002');
export const REAL_EMAIL = process.env.REAL_EMAIL || '';
export const REAL_PASSWORD = process.env.REAL_PASSWORD || '';
export const REAL_WORKSPACE_ID = process.env.REAL_WORKSPACE_ID || '';
export const KEEP = process.env.REAL_KEEP_PROJECTS === '1';
