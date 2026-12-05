import type { Page } from '@playwright/test';
import { settledStoryList, useImpactView } from './support/stories';
import { expect, login, test } from './support/fixtures';

/** The numeric priority badge: "1"…"4", the word in its label / tooltip. */
const PRIORITY_BADGE = /^Priority [1-4] · (Critical|High|Medium|Low)/;

async function openReview(page: Page, projectId: string) {
  await login(page);
  await page.goto(`/projects/${projectId}/dashboard/?tab=user-stories`);
  return settledStoryList(page);
}

/** The "To send" count once the list has loaded. The tab can render "To send 0" for a moment
 * before the stories arrive (seen on CI's production build), so wait for a non-zero count. */
async function toSendCount(page: Page): Promise<number> {
  const tab = page.getByRole('tab', { name: /^To send \d+$/ });
  const read = async () => Number(((await tab.textContent()) ?? '').replace(/\D+/g, ''));
  await expect.poll(read, { message: 'To send count never loaded' }).toBeGreaterThan(0);
  return read();
}

test.describe('user stories review', () => {
  let projectId: string;

  test.beforeEach(async ({ api }) => {
    projectId = (await api.analysedProject()).id;
  });

  test('every story carries a numeric priority badge and a type badge, and the detail shows priority and type', async ({ page }) => {
    const list = await openReview(page, projectId);
    const options = list.getByRole('option');
    const count = await options.count();
    expect(count).toBeGreaterThan(1);
    for (let i = 0; i < count; i++) {
      await expect(options.nth(i).getByLabel(PRIORITY_BADGE)).toHaveCount(1);
      await expect(options.nth(i).getByLabel(PRIORITY_BADGE)).toHaveText(/^[1-4]$/);
      await expect(options.nth(i).getByText(/^(bug|story|feature|task)$/)).toHaveCount(1);
    }
    // The first item is selected and its detail has the priority and type pickers.
    await expect(options.first()).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('button', { name: /^Priority: [1-4] · (Critical|High|Medium|Low)$/ })).toBeVisible();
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
    await expect(page.getByRole('listbox', { name: 'User stories' }).getByRole('option', { name: new RegExp(newTitle) })).toBeVisible();
  });

  test('stories are grouped by problem area by default; Select all still covers every story', async ({ page }) => {
    const list = await openReview(page, projectId);
    const total = await toSendCount(page);
    const headings = list.locator('[data-area-heading]');
    await expect(headings.first()).toBeVisible();
    await expect(headings.first()).toHaveText(/\d+ customers? · \d+ (draft|drafts)$/);
    await expect(page.getByRole('radio', { name: 'By area' })).toHaveAttribute('aria-checked', 'true');

    await page.getByRole('checkbox', { name: `Select all ${total} ${total === 1 ? 'draft' : 'drafts'}` }).click();
    await expect(page.locator('[data-selected-count]')).toHaveText(new RegExp(`^${total} selected`));
    await page.getByRole('button', { name: 'Clear selection' }).click();

    // By impact: one list with every story, and the choice survives a reload.
    await page.getByRole('radio', { name: 'By impact' }).click();
    await expect(list.locator('[data-area-heading]')).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole('radio', { name: 'By impact' })).toHaveAttribute('aria-checked', 'true');
  });

  test('nothing is ticked by default; ticking toggles and Select all ticks every story', async ({ page }) => {
    await useImpactView(page); // every row on screen, so the boxes are every story
    const list = await openReview(page, projectId);
    const boxes = list.getByRole('checkbox');
    const first = boxes.first();
    // The bulk bar only appears once a story is ticked.
    await expect(page.locator('[data-bulk-actions]')).toHaveCount(0);
    for (const box of await boxes.all()) await expect(box).toHaveAttribute('aria-checked', 'false');
    await expect(page.getByRole('button', { name: /^Push to / }).or(page.getByRole('button', { name: 'Configure & Push' }))).toBeVisible();

    await first.click();
    await expect(first).toHaveAttribute('aria-checked', 'true');
    await expect(page.getByText('1 selected')).toBeVisible();
    await first.click();
    await expect(first).toHaveAttribute('aria-checked', 'false');

    const selectAll = page.getByRole('checkbox', { name: 'Select all' });
    await selectAll.click();
    await expect(page.getByText(`${await boxes.count()} selected`)).toBeVisible();
    await expect(selectAll).toHaveAttribute('aria-checked', 'true');
    await page.getByRole('button', { name: 'Clear selection' }).click();
    await expect(page.locator('[data-bulk-actions]')).toHaveCount(0);
  });

  test('delete a story for good after confirming', async ({ page }) => {
    const list = await openReview(page, projectId);
    const total = await toSendCount(page);
    const title = (await page.getByRole('textbox', { name: 'Title' }).inputValue()).trim();
    await page.locator('[data-detail-footer]').getByRole('button', { name: 'More story actions' }).click();
    await page.getByRole('menuitem', { name: 'Delete…' }).click();
    const dialog = page.getByRole('dialog', { name: 'Delete this user story?' });
    await expect(dialog).toContainText('This cannot be undone.');
    await dialog.getByRole('button', { name: 'Delete', exact: true }).click();
    await expect(page.getByRole('tab', { name: `To send ${total - 1}` })).toBeVisible();
    await expect(list.getByRole('option', { name: new RegExp(escape(title)) })).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole('tab', { name: `To send ${total - 1}` })).toBeVisible();
  });

  test('remove an item, undo it, then remove and put it back from Removed', async ({ page }) => {
    const list = await openReview(page, projectId);
    const total = await toSendCount(page);
    const selected = list.getByRole('option', { selected: true });
    const title = (await page.getByRole('textbox', { name: 'Title' }).inputValue()).trim();

    // Remove from the footer's More menu with a reason; the toast offers Undo.
    await page.locator('[data-detail-footer]').getByRole('button', { name: 'More story actions' }).click();
    await page.getByRole('menuitem', { name: 'Duplicate' }).click();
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
    await page.locator('[data-detail-footer]').getByRole('button', { name: 'Put back', exact: true }).click();
    await expect(page.getByRole('tab', { name: 'Removed 0' })).toBeVisible();
    await expect(page.getByRole('tab', { name: `To send ${total}` })).toBeVisible();
  });

  test('the User stories tab survives a reload, and All analyses shows the review queue', async ({ page }) => {
    await login(page);
    await page.goto(`/projects/${projectId}/dashboard/`);
    await page
      .getByRole('tab', { name: 'User stories', exact: true })
      .or(page.getByRole('button', { name: 'User stories', exact: true }))
      .first()
      .click();
    await expect(page).toHaveURL(/[?&]tab=user-stories/);

    await page.reload();
    await expect(page).toHaveURL(/[?&]tab=user-stories/);
    const list = page.getByRole('listbox', { name: 'User stories' });
    await expect(list.getByRole('option').first()).toBeVisible();

    await page.getByRole('button', { name: 'Scope: This analysis' }).click();
    await page.getByRole('menuitemradio', { name: /All analyses/ }).click();
    await expect(page.getByRole('combobox', { name: 'Filter by status' })).toBeVisible();
    await expect(page.getByRole('button', { name: /^Approve all/ })).toBeVisible();
    await expect(list.getByRole('option').first()).toBeVisible();
  });
});

function escape(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}
