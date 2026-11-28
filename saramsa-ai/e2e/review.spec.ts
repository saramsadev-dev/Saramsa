import type { Page } from '@playwright/test';
import { expect, login, test } from './support/fixtures';

const PRIORITY = /^(Critical|High|Medium|Low)$/;

async function openReview(page: Page, projectId: string) {
  await login(page);
  await page.goto(`/projects/${projectId}/dashboard/?tab=work`);
  const list = page.getByRole('listbox', { name: 'Work items' });
  await expect(list.getByRole('option').first()).toBeVisible();
  return list;
}

async function toSendCount(page: Page): Promise<number> {
  const name = (await page.getByRole('tab', { name: /^To send \d+$/ }).textContent()) ?? '';
  return Number(name.replace(/\D+/g, ''));
}

test.describe('work item review', () => {
  let projectId: string;

  test.beforeEach(async ({ api }) => {
    projectId = (await api.analysedProject()).id;
  });

  test('every item carries a priority badge, and the detail shows priority and type', async ({ page }) => {
    const list = await openReview(page, projectId);
    const options = list.getByRole('option');
    const count = await options.count();
    expect(count).toBeGreaterThan(1);
    for (let i = 0; i < count; i++) {
      await expect(options.nth(i).getByText(PRIORITY)).toHaveCount(1);
    }
    // The first item is selected and its detail has the priority and type pickers.
    await expect(options.first()).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('button', { name: /^Priority: (Critical|High|Medium|Low)$/ })).toBeVisible();
    await expect(page.getByRole('button', { name: /^Type: / })).toBeVisible();
    await expect(page.getByText('AI draft')).toBeVisible();
  });

  test('a title edited inline is saved', async ({ page }) => {
    const list = await openReview(page, projectId);
    const title = page.getByRole('textbox', { name: 'Title' });
    const newTitle = 'Stop the reports page from crashing on open';

    await title.fill(newTitle);
    await title.press('Enter');

    await expect(list.getByRole('option', { selected: true })).toContainText(newTitle);
    await expect(page.getByText('AI draft')).toBeHidden();
    await page.reload();
    await expect(page.getByRole('listbox', { name: 'Work items' }).getByRole('option', { name: new RegExp(newTitle) })).toBeVisible();
  });

  test('ticking an item for sending toggles it', async ({ page }) => {
    const list = await openReview(page, projectId);
    const first = list.getByRole('checkbox').first();
    await expect(first).toHaveAttribute('aria-checked', 'true');
    await first.click();
    await expect(first).toHaveAttribute('aria-checked', 'false');
    await expect(list.getByRole('button', { name: 'Tick all' })).toBeVisible();
    await first.click();
    await expect(first).toHaveAttribute('aria-checked', 'true');
  });

  test('remove an item, undo it, then remove and put it back from Removed', async ({ page }) => {
    const list = await openReview(page, projectId);
    const total = await toSendCount(page);
    const selected = list.getByRole('option', { selected: true });
    const title = (await page.getByRole('textbox', { name: 'Title' }).inputValue()).trim();

    // Remove with the button and a reason; the toast offers Undo.
    await page.getByRole('button', { name: /^Remove/ }).click();
    await page.getByRole('button', { name: /^Duplicate/ }).click();
    const toast = page.getByRole('status').filter({ hasText: 'Removed: Duplicate' });
    await expect(toast).toBeVisible();
    await expect(page.getByRole('tab', { name: `To send ${total - 1}` })).toBeVisible();
    await expect(list.getByRole('option', { name: new RegExp(escape(title)) })).toHaveCount(0);

    await toast.getByRole('button', { name: 'Undo' }).click();
    await expect(page.getByRole('tab', { name: `To send ${total}` })).toBeVisible();
    await expect(selected).toContainText(title);

    // Remove with the keyboard (X, then 4 = Not relevant), then put it back from the Removed tab.
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.keyboard.press('x');
    await expect(page.getByText('Remove because')).toBeVisible();
    await page.keyboard.press('4');
    await expect(page.getByRole('tab', { name: 'Removed 1' })).toBeVisible();
    await page.getByRole('tab', { name: 'Removed 1' }).click();
    await expect(page.getByText('Removed: Not relevant.')).toBeVisible();
    await page.getByRole('button', { name: 'Put back' }).click();
    await expect(page.getByRole('tab', { name: 'Removed 0' })).toBeVisible();
    await expect(page.getByRole('tab', { name: `To send ${total}` })).toBeVisible();
  });

  test('the open tab survives a reload', async ({ page }) => {
    await login(page);
    await page.goto(`/projects/${projectId}/dashboard/`);
    const projectNav = page.getByRole('navigation', { name: 'Project', exact: true });
    await projectNav.getByRole('button', { name: 'Work items' }).click();
    await expect(page).toHaveURL(/[?&]tab=work/);

    await page.reload();
    await expect(page).toHaveURL(/[?&]tab=work/);
    await expect(page.getByRole('listbox', { name: 'Work items' }).getByRole('option').first()).toBeVisible();

    await projectNav.getByRole('button', { name: 'Settings' }).click();
    await expect(page).toHaveURL(/[?&]tab=settings/);
    await page.reload();
    await expect(page.getByRole('navigation', { name: 'Project settings' })).toBeVisible();
  });
});

function escape(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}
