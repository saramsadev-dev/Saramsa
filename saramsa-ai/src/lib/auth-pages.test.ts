import { describe, expect, it } from 'vitest';
import { isAuthPage, shouldShowNavbar } from './auth-pages';

describe('auth pages', () => {
  it.each(['/login/', '/register/', '/signup/', '/forgot-password/', '/reset-password/'])(
    '%s is an auth page without the app navbar',
    (p) => {
      expect(isAuthPage(p)).toBe(true);
      expect(shouldShowNavbar(p, false)).toBe(false);
    },
  );

  it('app pages keep the navbar', () => {
    expect(shouldShowNavbar('/projects/', true)).toBe(true);
  });
});
