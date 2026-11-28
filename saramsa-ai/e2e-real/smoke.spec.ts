/**
 * Real browser smoke @real: the deployed app, its API and the API's REAL language model, in one
 * flow. No fake LLM, no request proxy (see e2e/ for the deterministic fake-LLM suite).
 *
 *   log in -> create a project -> upload a 15-row CSV (2 lines are not feedback) -> Insights shows
 *   the summary cards and features -> User stories were generated without asking -> edit a title
 *   (saved across a reload) -> Configure & Push opens the "Link a work item tool" dialog (stop).
 *
 * The model's wording varies run to run, so the assertions are about shape (cards, at least one
 * feature, at least one story), not exact names or counts. About 25k tokens (~$0.013 on
 * gpt-4.1-mini). Run: `npm run test:e2e:real` (see playwright.real.config.ts).
 */
import path from 'node:path';
import { expect, request, test, type APIRequestContext, type Page } from '@playwright/test';
import { KEEP, REAL_API_URL, REAL_EMAIL, REAL_PASSWORD, REAL_WORKSPACE_ID } from './support/env';

const CSV = path.join(__dirname, 'fixtures', 'feedback-15.csv');
const ROWS = 15;
const WORKSPACE_KEY = 'sa_workspace_id'; // src/lib/workspace.ts

let http: APIRequestContext;
let token = '';
let workspaceId = '';
let temporaryWorkspace = false;
let projectId = '';

const auth = () => ({ Authorization: `Bearer ${token}`, 'X-Workspace-Id': workspaceId });

test.beforeAll(async () => {
  http = await request.newContext({ baseURL: `${REAL_API_URL}/api/v1/` });
  const login = await http.post('auth/login', { data: { email: REAL_EMAIL, password: REAL_PASSWORD } });
  expect(login.ok(), `log in: ${login.status()}`).toBeTruthy();
  token = (await login.json()).accessToken;
  if (REAL_WORKSPACE_ID) {
    workspaceId = REAL_WORKSPACE_ID;
  } else {
    // A workspace of its own: fresh monthly quotas, and nothing to clean up but itself.
    const created = await http.post('workspaces', {
      headers: { Authorization: `Bearer ${token}` },
      data: { name: `Real smoke ${new Date().toISOString().slice(0, 16)}`, description: 'Temporary (real browser smoke)' },
    });
    expect(created.ok(), `create workspace: ${created.status()} ${await created.text()}`).toBeTruthy();
    workspaceId = (await created.json()).id;
    temporaryWorkspace = true;
  }
});

test.afterAll(async () => {
  if (!http) return;
  if (!KEEP) {
    if (temporaryWorkspace) await http.delete(`workspaces/${workspaceId}`, { headers: auth() });
    else if (projectId) await http.delete(`projects/${projectId}`, { headers: auth() });
  }
  await http.dispose();
});

async function login(page: Page) {
  await page.goto('/login/');
  await page.getByLabel('Email Address').fill(REAL_EMAIL);
  await page.getByLabel('Password', { exact: true }).fill(REAL_PASSWORD);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'));
  // Act in the test's workspace (the stored selection wins over the account's default).
  await page.evaluate(([key, id]) => localStorage.setItem(key, id), [WORKSPACE_KEY, workspaceId]);
}

test('real LLM: upload, insights, auto-generated user stories, edit, Configure & Push @real', async ({ page }) => {
  const name = `Real smoke ${Date.now().toString(36)}`;
  await login(page);

  await test.step('create a project', async () => {
    await page.goto('/projects/');
    await page.getByRole('button', { name: 'New project' }).click();
    const dialog = page.getByRole('dialog', { name: 'New project' });
    await dialog.getByLabel('Name').fill(name);
    await dialog.getByRole('button', { name: 'Create project' }).click();
    await expect(dialog).toBeHidden();
    await page.getByRole('searchbox', { name: 'Search projects' }).fill(name);
    await page.getByRole('button', { name, exact: true }).click();
    await expect(page).toHaveURL(/\/projects\/[0-9a-f-]{36}\/dashboard\//);
    projectId = /\/projects\/([0-9a-f-]{36})\//.exec(page.url())![1];
  });

  await test.step('upload the CSV and analyse it with the real model', async () => {
    await page.locator('input[type=file]').setInputFiles(CSV);
    await expect(page.getByText(`${ROWS} rows`)).toBeVisible({ timeout: 60_000 });
    await page.getByRole('button', { name: 'Analyze', exact: true }).click();
    // The run's entry shows its comment count once it has finished (inline or on a worker).
    await expect(page.getByRole('complementary').getByRole('button', { name: /^Analysis #1 .*\d+ comments?/ }))
      .toBeVisible({ timeout: 5 * 60_000 });
  });

  await test.step('Insights: summary cards and features', async () => {
    for (const card of ['Total Comments', 'Positive Comments', 'Negative Comments']) {
      await expect(page.getByRole('region', { name: card })).toBeVisible({ timeout: 60_000 });
    }
    // The model must find both praise and complaints in this file.
    for (const card of ['Positive Comments', 'Negative Comments']) {
      const text = (await page.getByRole('region', { name: card }).textContent()) ?? '';
      const value = Number(new RegExp(`${card}\\s*([\\d,]+)`).exec(text)?.[1]?.replace(/,/g, '') ?? 'NaN');
      expect(value, `${card}: ${text}`).toBeGreaterThan(0);
    }
    const features = page.getByRole('button', { name: /^Show details of / });
    await expect(features.first()).toBeVisible();
    expect(await features.count()).toBeGreaterThan(0);
    await page.screenshot({ path: test.info().outputPath('insights.png'), fullPage: true });
  });

  const list = page.getByRole('listbox', { name: 'User stories' });
  await test.step('User stories were generated without asking', async () => {
    await page
      .getByRole('tab', { name: 'User stories', exact: true })
      .or(page.getByRole('button', { name: 'User stories', exact: true }))
      .first()
      .click();
    await expect(page).toHaveURL(/[?&]tab=user-stories/);
    await expect(page.getByRole('tab', { name: /^To send [1-9]\d*$/ })).toBeVisible({ timeout: 5 * 60_000 });
    await expect(list.getByRole('option').first()).toBeVisible();
    await page.screenshot({ path: test.info().outputPath('user-stories.png'), fullPage: true });
  });

  await test.step('edit a title; it is saved', async () => {
    const newTitle = `Real smoke edited title ${Date.now().toString(36)}`;
    const title = page.getByRole('textbox', { name: 'Title' });
    await title.fill(newTitle);
    await title.press('Enter');
    await expect(list.getByRole('option', { selected: true })).toContainText(newTitle);
    await page.reload();
    await expect(page.getByRole('listbox', { name: 'User stories' }).getByRole('option', { name: new RegExp(newTitle) }))
      .toBeVisible({ timeout: 30_000 });
  });

  await test.step('Configure & Push opens the link dialog (and stops there)', async () => {
    await page.getByRole('listbox', { name: 'User stories' }).getByRole('checkbox').first().click();
    await page.getByRole('button', { name: 'Configure & Push' }).click();
    await expect(page.getByRole('dialog', { name: 'Link a work item tool' })).toBeVisible();
    await page.screenshot({ path: test.info().outputPath('link-dialog.png') });
  });
});
