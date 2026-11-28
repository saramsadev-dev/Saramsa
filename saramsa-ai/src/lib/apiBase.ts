/**
 * Backend base URLs.
 *
 * The API server root (`https://host`) is resolved at CALL time, in this order:
 *
 *   1. runtime config: in the browser, `window.__SARAMSA_RUNTIME_CONFIG__.apiBaseUrl`, set by
 *      `/runtime-config.js` (src/app/runtime-config.js/route.ts), which the root layout loads
 *      `beforeInteractive`; on the server, the `API_BASE_URL` environment variable. This is what
 *      lets one `saramsa-web` image run in every environment (Container Apps sets API_BASE_URL).
 *   2. NEXT_PUBLIC_API_BASE_URL (baked in at build time; local dev, Vercel).
 *   3. NEXT_PUBLIC_API_URL, which may carry a legacy `/api` (or `/api/v1`) suffix.
 *   4. http://127.0.0.1:8000.
 *
 * Any `/api` or `/api/v1` suffix is stripped; every call goes to `<server root>/api/v1`.
 */

export const RUNTIME_CONFIG_GLOBAL = '__SARAMSA_RUNTIME_CONFIG__';

export interface RuntimeConfig {
  apiBaseUrl?: string;
}

const DEFAULT_SERVER_ROOT = 'http://127.0.0.1:8000';

/** Strip trailing slashes and a legacy `/api` or `/api/v1` suffix. */
export function normalizeServerRoot(raw: string): string {
  return raw.trim().replace(/\/+$/, '').replace(/\/api(\/v1)?$/, '');
}

function runtimeApiBaseUrl(): string | undefined {
  if (typeof window !== 'undefined') {
    const config = (window as unknown as Record<string, RuntimeConfig | undefined>)[RUNTIME_CONFIG_GLOBAL];
    const value = config?.apiBaseUrl;
    return typeof value === 'string' && value.trim() ? value : undefined;
  }
  // Server side (server components, route handlers): read the container's environment.
  return process.env.API_BASE_URL?.trim() || undefined;
}

export function getApiServerRoot(): string {
  const raw =
    runtimeApiBaseUrl() ||
    process.env.NEXT_PUBLIC_API_BASE_URL?.trim() ||
    process.env.NEXT_PUBLIC_API_URL?.trim() ||
    DEFAULT_SERVER_ROOT;
  return normalizeServerRoot(raw);
}

/** `<server root>/api/v1`. */
export function getApiBase(): string {
  return `${getApiServerRoot()}/api/v1`;
}

/** Resolve a path to a full URL: absolute URLs pass through, paths are relative to `/api/v1`. */
export function buildApiUrl(pathOrUrl: string): string {
  const base = getApiBase();
  if (!pathOrUrl) return base;
  if (/^https?:\/\//i.test(pathOrUrl)) return pathOrUrl;
  const path = pathOrUrl.startsWith('/') ? pathOrUrl : `/${pathOrUrl}`;
  return `${base}${path}`;
}
