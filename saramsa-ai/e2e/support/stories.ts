import { expect, type Locator, type Page } from '@playwright/test';

/**
 * The User stories list once it has settled. The tab first loads with the project-wide scope, then
 * switches to "This analysis" once the run is known and reloads the list (briefly empty). On a
 * production build that happens fast enough to race a test that counts items straight away.
 */
export async function settledStoryList(page: Page): Promise<Locator> {
  const list = page.getByRole('listbox', { name: 'User stories' });
  await expect(page.getByRole('button', { name: 'Scope: This analysis' })).toBeVisible();
  await expect(list.getByRole('option').first()).toBeVisible();
  let last = -1;
  await expect
    .poll(
      async () => {
        const now = await list.getByRole('option').count();
        const stable = now > 0 && now === last;
        last = now;
        return stable;
      },
      { message: 'user story list never settled', intervals: [250, 250, 500, 500, 1000] },
    )
    .toBe(true);
  return list;
}

/**
 * Show the User stories list as one list by impact (the "By impact" view) instead of grouped by
 * problem area, for tests about the list's rows and focus order. Call before the page loads.
 */
export async function useImpactView(page: Page): Promise<void> {
  await page.addInitScript(() => window.localStorage.setItem('saramsa.userStories.view', 'impact'));
}
