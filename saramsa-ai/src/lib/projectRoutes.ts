/**
 * Project URLs carry the plain project UUID: `/projects/{uuid}/dashboard/`.
 *
 * Access control lives in the backend (workspace/project membership is checked
 * on every /api/v1 call), so the id is not secret. Older builds put an
 * AES-"encrypted" id in the URL instead; `legacyProjectId.ts` decodes those so
 * bookmarked links keep working (see `resolveLegacyProjectSegment`).
 */

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** crypto-js passphrase ciphertext is base64 of "Salted__..." (URL-safe variant in old links). */
const LEGACY_PREFIX = 'U2FsdGVkX1';

export function isProjectUuid(value: string): boolean {
  return UUID_RE.test(value);
}

/** True when a route segment looks like an id from the old encrypted-URL scheme. */
export function isLegacyProjectSegment(segment: string): boolean {
  return segment.startsWith(LEGACY_PREFIX);
}

/** The dashboard URL for a project, with optional query params. */
export function projectHref(projectId: string, query?: Record<string, string>): string {
  const qs = query && Object.keys(query).length ? `?${new URLSearchParams(query).toString()}` : '';
  return `/projects/${encodeURIComponent(projectId)}/dashboard/${qs}`;
}

/**
 * The project id in a `/projects/{id}/...` route; null outside a project, and
 * null for a legacy encrypted segment (the dashboard page redirects those to
 * the canonical UUID URL, after which this resolves).
 */
export function projectIdFromPath(pathname: string | null): string | null {
  const match = pathname?.match(/^\/projects\/([^/]+)/);
  if (!match) return null;
  let segment = match[1];
  try {
    segment = decodeURIComponent(segment);
  } catch {
    // Keep the raw segment when it isn't valid percent-encoding.
  }
  return isLegacyProjectSegment(segment) ? null : segment;
}

/**
 * Decodes a legacy encrypted segment to its project UUID, or null when it
 * doesn't decode to one. Loads crypto-js lazily so it stays out of the main
 * bundle; never throws or logs.
 */
export async function resolveLegacyProjectSegment(segment: string): Promise<string | null> {
  if (!isLegacyProjectSegment(segment)) return null;
  try {
    const { decodeLegacyProjectId } = await import('./legacyProjectId');
    return decodeLegacyProjectId(segment);
  } catch {
    return null;
  }
}
