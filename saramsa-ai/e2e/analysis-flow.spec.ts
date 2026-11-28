import { chooseFile } from './support/proxy';
import { expect, FEEDBACK_CSV, FEEDBACK_ROWS, login, NOT_FEEDBACK_ROWS, test, uniqueName } from './support/fixtures';

const COMMENTS = FEEDBACK_ROWS - NOT_FEEDBACK_ROWS;

test('create a project, upload feedback, read the analysis and get work items', async ({ page }) => {
  const name = uniqueName('Upload flow');
  await login(page);

  // Create the project.
  await page.goto('/projects/');
  await page.getByRole('button', { name: 'New project' }).click();
  const dialog = page.getByRole('dialog', { name: 'New project' });
  const create = dialog.getByRole('button', { name: 'Create project' });
  await expect(create).toBeDisabled();
  await dialog.getByLabel('Name').fill(name);
  await create.click();
  await expect(dialog).toBeHidden();
  await page.getByRole('searchbox', { name: 'Search projects' }).fill(name);
  await page.getByRole('button', { name, exact: true }).click();
  await expect(page).toHaveURL(/\/projects\/[0-9a-f-]{36}\/dashboard\//);

  // Upload the CSV and analyse it.
  await chooseFile(page, FEEDBACK_CSV);
  await expect(page.getByText(`${FEEDBACK_ROWS} rows`)).toBeVisible();
  await page.getByRole('button', { name: 'Analyze', exact: true }).click();

  const analyses = page.getByRole('complementary');
  await expect(analyses.getByRole('button', { name: new RegExp(`^Analysis #1 .*${COMMENTS} comments \\(\\+${NOT_FEEDBACK_ROWS} skipped\\)`) }))
    .toBeVisible({ timeout: 60_000 });

  // The overview: comment count, the skipped non-feedback lines and the features the fake LLM finds.
  await expect(page.getByText(`${NOT_FEEDBACK_ROWS} skipped as not feedback`)).toBeVisible();
  await expect(page.getByRole('img', { name: 'Overall sentiment' })).toContainText(new RegExp(`^${COMMENTS}\\s*comments$`));
  for (const [feature, mentions] of [['Performance', 4], ['Pricing', 3], ['Login', 2], ['Dark Mode', 1]] as const) {
    const row = page.getByRole('listitem').filter({ has: page.getByRole('button', { name: `Show details of ${feature}`, exact: true }) });
    await expect(row).toContainText(`${feature}(${mentions})`);
  }

  // A feature row expands to the comments behind it.
  await page.getByRole('button', { name: 'Show details of Performance', exact: true }).click();
  const negative = page.getByRole('region', { name: 'Negative comments on Performance' });
  await expect(negative.getByRole('heading', { name: 'Negative (4)' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Positive comments on Performance' }).getByRole('heading', { name: 'Positive (0)' })).toBeVisible();
  await expect(negative).toContainText('The app crashes every time I open the reports page');
  await page.getByRole('button', { name: 'Hide details of Performance', exact: true }).click();
  await expect(negative).toBeHidden();

  // User stories are generated after the analysis without being asked.
  // The shell's Insights | User stories switch (tabs or buttons, whichever the shell renders).
  await page
    .getByRole('tab', { name: 'User stories', exact: true })
    .or(page.getByRole('button', { name: 'User stories', exact: true }))
    .first()
    .click();
  await expect(page).toHaveURL(/[?&]tab=user-stories/);
  await expect(page.getByRole('tab', { name: /^To send [1-9]\d*$/ })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('listbox', { name: 'User stories' }).getByRole('option').first()).toBeVisible();
});
