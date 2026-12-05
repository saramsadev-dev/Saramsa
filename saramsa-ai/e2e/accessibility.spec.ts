import type { Page } from '@playwright/test';
import { settledStoryList, useImpactView } from './support/stories';
import { expect, login, test } from './support/fixtures';

/**
 * Accessibility checks from the accessibility tree (role queries and ARIA snapshots): landmarks,
 * names on icon-only buttons and keyboard focus order. Not a full audit: an axe-core scan
 * (@axe-core/playwright) is a follow-up.
 *
 * Tests tagged @branch-fixes assert fixes made alongside this suite (a single `main` landmark, a
 * named password toggle); an app built before them fails those.
 */

/** Buttons with no accessible name, as lines of the page's ARIA snapshot. */
async function unnamedButtons(page: Page): Promise<string[]> {
  const snapshot = await page.locator('body').ariaSnapshot();
  return snapshot.split('\n').filter((line) => /^\s*- button(?:\s*\[[^\]]*\])*\s*(?::.*)?$/.test(line));
}

async function expectLandmarks(page: Page) {
  await expect(page.getByRole('main')).toHaveCount(1);
  await expect(page.getByRole('navigation').first()).toBeVisible();
}

test.describe('accessibility', () => {
  test('login form: labelled fields and a named password toggle', { tag: '@branch-fixes' }, async ({ page }) => {
    await page.goto('/login/');
    await expect(page.getByRole('textbox', { name: 'Email Address' })).toBeVisible();
    await expect(page.getByRole('textbox', { name: 'Password' })).toBeVisible();
    await expect(page.getByRole('main')).toHaveCount(1);
    await expect(page.getByRole('button', { name: 'Show password' })).toBeVisible();
    expect(await unnamedButtons(page)).toEqual([]);
  });

  test('app pages have one main landmark, navigation and named buttons', { tag: '@branch-fixes' }, async ({ page, api }) => {
    const project = await api.analysedProject();
    await login(page);

    await page.goto('/projects/');
    await expect(page.getByRole('heading', { name: /^Projects/, level: 1 })).toBeVisible();
    await expectLandmarks(page);
    expect(await unnamedButtons(page)).toEqual([]);

    for (const tab of ['', '?tab=user-stories', '?tab=settings']) {
      await page.goto(`/projects/${project.id}/dashboard/${tab}`);
      await expect(
        page.getByRole('button', { name: 'Project settings' }).or(page.getByRole('heading', { name: 'Project settings' })),
      ).toBeVisible();
      await expect(page.getByRole('progressbar')).toHaveCount(0);
      await page.waitForLoadState('networkidle');
      await expectLandmarks(page);
      expect(await unnamedButtons(page), `unnamed buttons on dashboard${tab}`).toEqual([]);
    }

    await page.goto('/settings/');
    await expectLandmarks(page);
    expect(await unnamedButtons(page)).toEqual([]);
  });

  test('review screen: named controls and a logical focus order', async ({ page, api }) => {
    const project = await api.analysedProject();
    await useImpactView(page); // one list: the focus order runs row by row
    await login(page);
    await page.goto(`/projects/${project.id}/dashboard/?tab=user-stories`);
    const list = await settledStoryList(page);

    // Every item's checkbox is named after the item, and the navbar's icon controls are named.
    const titles = await list.getByRole('option').evaluateAll((options) =>
      options.map((o) => o.querySelector('[role=checkbox]')?.getAttribute('aria-label') ?? ''),
    );
    expect(titles.every((t) => t.startsWith('Select ') && t.length > 7)).toBeTruthy();
    for (const name of [/^Account: /, /^Workspace: /, /^Project: /]) {
      await expect(page.getByRole('button', { name })).toBeVisible();
    }
    await expect(page.getByRole('link', { name: /^Token usage: / })).toBeVisible();
    expect(await unnamedButtons(page)).toEqual([]);

    // Tab from the bucket tabs: the list's checkboxes in order (each row's Push / Edit / Delete
    // follow its checkbox), then the selected item's editor.
    await page.getByRole('tab', { name: /^To send/ }).focus();
    const order: string[] = [];
    for (let i = 0; i < titles.length * 4 + 16; i++) {
      await page.keyboard.press('Tab');
      const name = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (!el || el === document.body) return '<body>';
        return el.getAttribute('aria-label') || (el.textContent || '').trim();
      });
      order.push(name);
      if (name === 'Description') break;
    }
    const at = (name: string | RegExp) => order.findIndex((n) => (typeof name === 'string' ? n === name : name.test(n)));
    expect(order).not.toContain('<body>');
    const firstCheckbox = at(titles[0]);
    expect(firstCheckbox, order.join(' | ')).toBeGreaterThan(-1);
    expect(order.filter((n) => n.startsWith('Select '))).toEqual(titles);
    const lastCheckbox = at(titles[titles.length - 1]);
    const priority = at(/^Priority: /);
    expect(priority).toBeGreaterThan(lastCheckbox);
    expect(at(/^Type: /)).toBe(priority + 1);
    // The feature picker (when the project has features) sits between Type and the title.
    expect(at('Title')).toBeGreaterThan(priority + 1);
    expect(at('Title')).toBeLessThanOrEqual(priority + 3);
    expect(at('Description')).toBe(at('Title') + 1);

    // Arrow keys move the selection through the list.
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    const options = list.getByRole('option');
    await expect(options.nth(0)).toHaveAttribute('aria-selected', 'true');
    await page.keyboard.press('ArrowDown');
    await expect(options.nth(1)).toHaveAttribute('aria-selected', 'true');
    await expect(options.nth(0)).toHaveAttribute('aria-selected', 'false');
    await page.keyboard.press('ArrowUp');
    await expect(options.nth(0)).toHaveAttribute('aria-selected', 'true');
  });
});
