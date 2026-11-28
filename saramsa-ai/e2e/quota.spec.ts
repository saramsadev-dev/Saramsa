import { chooseFile } from './support/proxy';
import { Api, expect, FEEDBACK_CSV, login, test, uniqueName } from './support/fixtures';
import { QUOTA_USER } from './support/env';

// QUOTA_USER's workspace has a work-item generation quota of 0 (seeded with `app.cli set-quota`).
test('a used-up quota skips user stories with a calm Billing notice', async ({ page }) => {
  const api = await Api.as(QUOTA_USER);
  const project = await api.createProject(uniqueName('Quota'));
  await api.dispose();

  await login(page, QUOTA_USER);
  await page.goto(`/projects/${project.id}/dashboard/`);
  await chooseFile(page, FEEDBACK_CSV);
  await page.getByRole('button', { name: 'Analyze', exact: true }).click();

  // The analysis itself still completes...
  await expect(page.getByRole('complementary').getByRole('button', { name: /^Analysis #1 / })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('2 skipped as not feedback')).toBeVisible();

  // ...and the refused generation is a status message linking to Billing, not an error.
  const notice = page.getByRole('status').filter({ hasText: "User stories weren't generated" });
  await expect(notice).toBeVisible({ timeout: 30_000 });
  await expect(notice).toContainText("this month's work item generation limit is reached");
  await expect(notice.getByRole('link', { name: 'See Billing' })).toHaveAttribute('href', /\/settings\/?\?tab=billing/);
  await expect(page.getByRole('alert').filter({ hasText: /generation limit/ })).toHaveCount(0);

  await notice.getByRole('button', { name: 'Dismiss' }).click();
  await expect(notice).toBeHidden();
});
