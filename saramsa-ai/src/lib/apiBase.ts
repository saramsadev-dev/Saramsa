/**
 * Backend base URLs.
 *
 * NEXT_PUBLIC_API_BASE_URL is the server root (`https://host`).
 * NEXT_PUBLIC_API_URL may be the server root or include a legacy `/api`
 * (or `/api/v1`) suffix; the suffix is stripped. Either way every call goes
 * to `<server root>/api/v1`.
 */

function serverRoot(): string {
  const apiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  const apiUrl = process.env.NEXT_PUBLIC_API_URL?.trim();
  const raw = apiBaseUrl || apiUrl || 'http://127.0.0.1:8000';
  return raw.replace(/\/+$/, '').replace(/\/api(\/v1)?$/, '');
}

export const API_SERVER_ROOT: string = serverRoot();
export const API_BASE: string = `${API_SERVER_ROOT}/api/v1`;

/**
 * Resolve a path to a full URL. Absolute URLs pass through; paths starting
 * with `/api/` are taken relative to the server root (legacy, pre-v1 routes);
 * everything else is relative to `/api/v1`.
 */
export function buildApiUrl(pathOrUrl: string): string {
  if (!pathOrUrl) return API_BASE;
  if (/^https?:\/\//i.test(pathOrUrl)) return pathOrUrl;
  const path = pathOrUrl.startsWith('/') ? pathOrUrl : `/${pathOrUrl}`;
  if (path.startsWith('/api/')) return `${API_SERVER_ROOT}${path}`;
  return `${API_BASE}${path}`;
}
