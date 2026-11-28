import { expect, login, test } from './support/fixtures';
import { USER } from './support/env';

test.describe('authentication', () => {
  test('a wrong password is refused and the form stays', async ({ page }) => {
    await page.goto('/login/');
    await page.getByLabel('Email Address').fill(USER.email);
    await page.getByLabel('Password', { exact: true }).fill('not-the-password');
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();

    await expect(page.getByText('Invalid credentials')).toBeVisible();
    await expect(page).toHaveURL(/\/login\/?$/);
    await expect(page.getByLabel('Email Address')).toHaveValue(USER.email);
  });

  test('log in, then log out from the account menu', async ({ page }) => {
    await login(page);
    const account = page.getByRole('button', { name: /^Account: / });
    await expect(account).toBeVisible();

    await account.click();
    const menu = page.getByRole('menu', { name: 'Account' });
    await expect(menu).toContainText(USER.email);
    await menu.getByRole('menuitem', { name: 'Log out' }).click();

    await expect(page).toHaveURL(/\/login\/?/);
    // The session is gone: a protected page sends us back to the login form.
    await page.goto('/projects/');
    await expect(page).toHaveURL(/\/login\/\?redirect=/);
    await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
  });

  test('a protected page asks for a login and returns there afterwards', async ({ page }) => {
    await page.goto('/projects/');
    await expect(page).toHaveURL(/\/login\/\?redirect=%2Fprojects/);
    await page.getByLabel('Email Address').fill(USER.email);
    await page.getByLabel('Password', { exact: true }).fill(USER.password);
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    await expect(page).toHaveURL(/\/projects\/?$/);
    await expect(page.getByRole('heading', { name: /^Projects/, level: 1 })).toBeVisible();
  });
});
