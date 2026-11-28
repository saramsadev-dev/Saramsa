/**
 * Open-redirect guard for `?returnTo=` style parameters.
 *
 * Accepts only same-origin, root-relative paths such as `/projects/1/dashboard?tab=user-stories`.
 * Rejects absolute URLs (`https://evil.com`), protocol-relative URLs (`//evil.com`), backslash
 * tricks (`/\evil.com`, which browsers normalise to `//evil.com`), control characters, and
 * anything that would resolve to another origin. Returns the normalised path or null.
 */
export function safeReturnTo(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const value = raw.trim();
  if (!value.startsWith('/') || value.startsWith('//')) return null;
  if (value.includes('\\')) return null;
  if (/[\u0000-\u001f\u007f]/.test(value)) return null;
  const base = 'https://saramsa.invalid';
  let url: URL;
  try {
    url = new URL(value, base);
  } catch {
    return null;
  }
  if (url.origin !== base) return null;
  return `${url.pathname}${url.search}${url.hash}`;
}
