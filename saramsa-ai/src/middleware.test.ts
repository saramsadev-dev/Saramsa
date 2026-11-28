// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { NextRequest } from 'next/server';
import { isPublicPath, middleware } from './middleware';

const run = (path: string, token?: string) => {
  const req = new NextRequest(new URL(path, 'http://localhost:3001'));
  if (token) req.cookies.set('saramsa_access_token', token);
  return middleware(req);
};

describe('isPublicPath', () => {
  it.each([
    '/',
    '/login/',
    '/login',
    '/register/',
    '/signup/',
    '/signup',
    '/forgot-password/',
    '/forgot-password',
    '/reset-password/',
    '/reset-password',
    '/invites/abc123/',
    '/invites/abc123',
    '/api/auth/login/',
    '/runtime-config.js',
  ])('%s is public', (p) => {
    expect(isPublicPath(p)).toBe(true);
  });

  it.each(['/projects/', '/projects/1/dashboard/', '/settings/', '/config/', '/upload/', '/login-x/'])(
    '%s needs a session',
    (p) => {
      expect(isPublicPath(p)).toBe(false);
    },
  );
});

describe('middleware', () => {
  it('lets a logged-out visitor open /forgot-password/', () => {
    const res = run('/forgot-password/');
    expect(res.headers.get('location')).toBeNull();
  });

  it('lets a logged-out visitor open an invite link', () => {
    expect(run('/invites/tok/').headers.get('location')).toBeNull();
  });

  it('redirects a logged-out visitor on a private page to login with the return path', () => {
    const res = run('/projects/');
    const loc = new URL(res.headers.get('location')!);
    expect(loc.pathname).toBe('/login/');
    expect(loc.searchParams.get('redirect')).toBe('/projects/');
  });

  it('lets a signed-in visitor through', () => {
    expect(run('/projects/', 'tok').headers.get('location')).toBeNull();
  });
});
