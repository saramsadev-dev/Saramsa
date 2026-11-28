import type { Page } from '@playwright/test';
import AES from 'crypto-js/aes';
import { expect, login, test, uniqueName } from './support/fixtures';
import { USER } from './support/env';

/** How builds before the UUID routes put a project id in the URL (see src/lib/legacyProjectId.ts). */
function legacySegment(projectId: string): string {
  return AES.encrypt(projectId, 'saramsa-ai-project-encryption-key-2024')
    .toString()
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');
}

test('an old encrypted project link redirects to the UUID URL', async ({ page, api }) => {
  const project = await api.createProject(uniqueName('Legacy link'));
  await login(page);

  await page.goto(`/projects/${legacySegment(project.id)}/dashboard/`);

  await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/dashboard/`));
  await expect(page.getByRole('button', { name: `Project: ${project.name}` })).toBeVisible();
});

async function expectSettingsAndMembers(page: Page, projectName: string) {
  const sections = page.getByRole('navigation', { name: 'Project settings' });
  await expect(page.getByRole('heading', { name: 'General', level: 2 })).toBeVisible();
  await expect(page.getByRole('textbox', { name: 'Name' })).toHaveValue(projectName);
  await expect(page.getByRole('button', { name: 'Save' })).toBeDisabled();

  await sections.getByRole('button', { name: 'Members' }).click();
  await expect(page.getByRole('heading', { name: 'Members', level: 2 })).toBeVisible();
  await expect(page.getByText(USER.email)).toBeVisible();
  await expect(page.getByText('Owner', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Add member' })).toBeVisible();
}

test('project settings and members render', async ({ page, api }) => {
  const project = await api.analysedProject(uniqueName('Settings'));
  await login(page);
  await page.goto(`/projects/${project.id}/dashboard/?tab=settings`);
  await expectSettingsAndMembers(page, project.name);
});

test('settings open on a project with no analysis yet', { tag: '@branch-fixes' }, async ({ page, api }) => {
  // Regression: with no analysis every tab was bounced to "New analysis", so a new project's
  // Settings (and the "Add a feedback source in Settings" shortcut on Feedback Upload) could not be opened.
  const project = await api.createProject(uniqueName('Fresh settings'));
  await login(page);
  await page.goto(`/projects/${project.id}/dashboard/`);
  await expect(page.getByRole('heading', { name: 'Feedback Upload' })).toBeVisible();

  // The shortcut opens the Feedback sources section, and a reload keeps it.
  await page.getByRole('button', { name: 'Add a feedback source in Settings' }).click();
  await expect(page).toHaveURL(/[?&]tab=settings&section=sources/);
  await expect(page.getByRole('navigation', { name: 'Project settings' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Feedback sources', level: 2 })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Feedback sources', level: 2 })).toBeVisible();

  // The sidebar gear opens Settings on General.
  await page.goto(`/projects/${project.id}/dashboard/`);
  await page.getByRole('button', { name: 'Project settings' }).click();
  await expect(page).toHaveURL(/[?&]tab=settings/);
  await expectSettingsAndMembers(page, project.name);
});

test('the usage ring shows tokens used against the monthly limit and opens Billing', async ({ page, api }) => {
  await api.analysedProject(); // spends some (fake) tokens
  await login(page);
  await page.goto('/projects/');

  const ring = page.getByRole('link', { name: /^Token usage: / });
  await expect(ring).toBeVisible();
  const label = (await ring.getAttribute('aria-label')) ?? '';
  const match = /Token usage: (?:over limit, )?([\d,]+) \/ ([\d,]+) tokens this month/.exec(label);
  expect(match, label).not.toBeNull();
  const [used, limit] = [match![1], match![2]].map((n) => Number(n.replace(/,/g, '')));
  expect(used).toBeGreaterThan(0);
  expect(limit).toBeGreaterThan(used);
  await expect(ring).toContainText(/\d+%/);

  await ring.click();
  await expect(page).toHaveURL(/\/settings\/\?tab=billing/);
});

test('the theme can be switched between light and dark, and the choice is kept', async ({ page }) => {
  await login(page);
  await page.goto('/projects/');
  const html = page.locator('html');

  await page.getByRole('button', { name: /^Account: / }).click();
  const theme = page.getByRole('group', { name: 'Theme' });
  await theme.getByRole('menuitemradio', { name: 'Dark' }).click();
  await expect(html).toHaveClass(/\bdark\b/);
  await expect(theme.getByRole('menuitemradio', { name: 'Dark' })).toHaveAttribute('aria-checked', 'true');

  await page.reload();
  await expect(html).toHaveClass(/\bdark\b/);

  await page.getByRole('button', { name: /^Account: / }).click();
  await page.getByRole('group', { name: 'Theme' }).getByRole('menuitemradio', { name: 'Light' }).click();
  await expect(html).toHaveClass(/\blight\b/);
  await expect(html).not.toHaveClass(/\bdark\b/);
});
