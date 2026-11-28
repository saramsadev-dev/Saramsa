import fs from 'node:fs';
import path from 'node:path';
import { test as base, expect, request as playwrightRequest, type APIRequestContext, type Page } from '@playwright/test';
import { API_URL, USER, type Account } from './env';
import { installProxy } from './proxy';

export const FEEDBACK_CSV = path.join(__dirname, '..', 'fixtures', 'feedback.csv');
/** feedback.csv: 20 rows, two of which are not feedback ("joined the channel", a bare "Thanks!"). */
export const FEEDBACK_ROWS = 20;
export const NOT_FEEDBACK_ROWS = 2;

/** Log in through the login form; resolves once the app has left /login. */
export async function login(page: Page, account: Account = USER): Promise<void> {
  await page.goto('/login/');
  await page.getByLabel('Email Address').fill(account.email);
  await page.getByLabel('Password', { exact: true }).fill(account.password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'));
}

export const uniqueName = (prefix: string) => `${prefix} ${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`;

/** Direct API access as one account, for setting up data the test is not about. */
export class Api {
  constructor(private readonly http: APIRequestContext, private readonly token: string, readonly workspaceId: string) {}

  static async as(account: Account = USER): Promise<Api> {
    const http = await playwrightRequest.newContext({ baseURL: `${API_URL}/api/v1/` });
    const loginResp = await http.post('auth/login', { data: { email: account.email, password: account.password } });
    expect(loginResp.ok(), `log in as ${account.email}: ${await loginResp.text()}`).toBeTruthy();
    const { accessToken } = await loginResp.json();
    const workspaces = await http.get('workspaces', { headers: { Authorization: `Bearer ${accessToken}` } });
    const items: { id: string; isDefault: boolean }[] = (await workspaces.json()).items;
    const workspace = items.find((w) => w.isDefault) ?? items[0];
    return new Api(http, accessToken, workspace.id);
  }

  private headers() {
    return { Authorization: `Bearer ${this.token}`, 'X-Workspace-Id': this.workspaceId };
  }

  private async ok<T>(what: string, response: Promise<import('@playwright/test').APIResponse>): Promise<T> {
    const resp = await response;
    expect(resp.ok(), `${what}: ${resp.status()} ${await resp.text()}`).toBeTruthy();
    return resp.status() === 204 ? (undefined as T) : resp.json();
  }

  createProject(name: string): Promise<{ id: string; name: string }> {
    return this.ok('create project', this.http.post('projects', { headers: this.headers(), data: { name } }));
  }

  /** Upload feedback.csv and analyse it; the run generates its user stories (jobs run inline, so
   * each call returns once its work is done). */
  async analysedProject(name = uniqueName('Analysed')): Promise<{ id: string; name: string; runId: string }> {
    const project = await this.createProject(name);
    const dataset = await this.ok<{ id: string }>(
      'upload feedback',
      this.http.post(`projects/${project.id}/feedback-uploads`, {
        headers: this.headers(),
        multipart: { file: { name: 'feedback.csv', mimeType: 'text/csv', buffer: fs.readFileSync(FEEDBACK_CSV) } },
      }),
    );
    const run = await this.ok<{ id: string; status: string; userStoryGeneration: { status: string; userStoryId: string | null } | null }>(
      'start analysis',
      this.http.post(`projects/${project.id}/analysis-runs`, { headers: this.headers(), data: { datasetId: dataset.id } }),
    );
    expect(run.status).toBe('completed');
    // A finished run queues its own user-story generation (generateUserStories defaults to true);
    // asking again with POST /user-stories would add a second, identical set of stories.
    expect(run.userStoryGeneration?.status, JSON.stringify(run.userStoryGeneration)).toBe('queued');
    const story = await this.ok<{ status: string }>(
      'generate work items',
      this.http.get(`projects/${project.id}/user-stories/${run.userStoryGeneration!.userStoryId}`, { headers: this.headers() }),
    );
    expect(story.status).toBe('completed');
    return { ...project, runId: run.id };
  }

  dispose() {
    return this.http.dispose();
  }
}

export const test = base.extend<{ api: Api }>({
  page: async ({ page }, use) => {
    await installProxy(page);
    await use(page);
  },
  api: async ({}, use) => {
    const api = await Api.as(USER);
    await use(api);
    await api.dispose();
  },
});

export { expect };
