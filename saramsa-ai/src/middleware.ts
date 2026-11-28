import { NextRequest, NextResponse } from 'next/server';

/**
 * Pages a logged-out visitor must be able to open. Matched with or without the trailing slash
 * (next.config sets `trailingSlash: true`, but a hand-typed `/forgot-password` arrives without it
 * before Next redirects).
 */
const PUBLIC_PATHS = new Set([
  '/runtime-config.js', // runtime config script, loaded on every page (also the login page)
  '/login',
  '/register',
  '/signup',
  '/forgot-password',
  '/reset-password',
]);
const PUBLIC_PREFIXES = ['/api/', '/_next/', '/favicon', '/images/', '/logo/', '/invites/'];

export function isPublicPath(pathname: string): boolean {
  if (pathname === '/' || pathname === '') return true;
  const bare = pathname.length > 1 && pathname.endsWith('/') ? pathname.slice(0, -1) : pathname;
  if (PUBLIC_PATHS.has(bare)) return true;
  // `/invites` itself and `/invites/<token>`.
  if (bare === '/invites') return true;
  return PUBLIC_PREFIXES.some((p) => pathname.startsWith(p));
}

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;

  if (isPublicPath(pathname)) {
    return NextResponse.next();
  }

  const token = request.cookies.get('saramsa_access_token')?.value;

  if (!token) {
    const loginUrl = request.nextUrl.clone();
    loginUrl.pathname = '/login/';
    loginUrl.searchParams.set('redirect', pathname);
    return NextResponse.redirect(loginUrl);
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    '/((?!_next/static|_next/image|favicon.ico|images/|logo/).*)',
  ],
};
