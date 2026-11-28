/**
 * Static scan of the frontend's backend calls, for the API-contract check
 * (api-contract.test.ts). Pure functions over source text so the scanner
 * itself is unit-tested.
 *
 * A call is `METHOD /api/v1/path/{}` with every path parameter written `{}`,
 * so it can be compared with the backend's OpenAPI paths (also normalised).
 */

const API_PREFIX = '/api/v1';
const PLACEHOLDER = '__contract_param__';

export type EndpointCall = { method: string; key: string; file: string };

/** `{project_id}` / `{}` / a placeholder segment → `{}`. */
export function normalisePath(path: string): string {
  return path.replace(/\{[^}]*\}/g, '{}').replaceAll(PLACEHOLDER, '{}');
}

/** `METHOD /path` → `METHOD /path` with normalised parameters. */
export function normaliseRoute(route: string): string {
  const [method, path] = route.split(' ');
  return `${method.toUpperCase()} ${normalisePath(path)}`;
}

/**
 * Every helper of the `endpoints` object, keyed by its dotted name
 * (`workItems.detail`), resolved to its full `/api/v1/...` template.
 */
export function endpointTemplates(endpoints: Record<string, unknown>): Map<string, string> {
  const out = new Map<string, string>();
  const walk = (node: unknown, prefix: string) => {
    if (typeof node === 'function') {
      const args = Array.from({ length: node.length }, () => PLACEHOLDER);
      out.set(prefix, normalisePath(`${API_PREFIX}${(node as (...a: string[]) => string)(...args)}`));
      return;
    }
    if (node && typeof node === 'object') {
      for (const [k, v] of Object.entries(node)) walk(v, prefix ? `${prefix}.${k}` : k);
    }
  };
  walk(endpoints, '');
  return out;
}

const METHOD = `['"\`](get|post|put|patch|delete)['"\`]`;
const KEY = `endpoints\\.([\\w.]+)\\(`;
// apiRequest('get', endpoints.x.y(...)) — arguments may span lines.
const API_REQUEST = new RegExp(`apiRequest\\s*(?:<[^>]*>)?\\(\\s*${METHOD}\\s*,\\s*${KEY}`, 'gi');
// axiosInstance.get<Page<Workspace>>(endpoints.x.y(), ...)
const AXIOS = new RegExp(`axiosInstance\\s*\\.(get|post|put|patch|delete)\\s*(?:<(?:[^<>]|<[^<>]*>)*>)?\\(\\s*${KEY}`, 'gi');
// fetch(buildApiUrl(endpoints.x.y(...)), { method: 'POST', ... }) — GET when no method is given.
const FETCH = new RegExp(`fetch\\(\\s*buildApiUrl\\(\\s*${KEY}`, 'g');
const ANY_USE = /endpoints\.([\w.]+)\(/g;

/**
 * The calls in one file. Every `endpoints.x.y(` must belong to one of the
 * recognised call forms; anything else lands in `unrecognised` so a new way
 * of calling the API can't slip past the check unnoticed.
 */
export function scanSource(source: string, file: string): { calls: EndpointCall[]; unrecognised: string[] } {
  const calls: EndpointCall[] = [];
  const claimed = new Set<number>();
  const claim = (match: RegExpExecArray, keyGroup: number) => {
    const key = match[keyGroup];
    claimed.add(match.index + match[0].lastIndexOf(`endpoints.${key}(`));
    return key;
  };

  for (const m of Array.from(source.matchAll(API_REQUEST))) {
    calls.push({ method: m[1].toUpperCase(), key: claim(m, 2), file });
  }
  for (const m of Array.from(source.matchAll(AXIOS))) {
    calls.push({ method: m[1].toUpperCase(), key: claim(m, 2), file });
  }
  for (const m of Array.from(source.matchAll(FETCH))) {
    const key = claim(m, 1);
    const rest = source.slice(m.index + m[0].length);
    const next = rest.search(/\bfetch\(/);
    const options = next === -1 ? rest.slice(0, 600) : rest.slice(0, Math.min(next, 600));
    const method = /method:\s*['"`](\w+)['"`]/.exec(options)?.[1] ?? 'GET';
    calls.push({ method: method.toUpperCase(), key, file });
  }

  const unrecognised: string[] = [];
  for (const m of Array.from(source.matchAll(ANY_USE))) {
    if (!claimed.has(m.index)) {
      const line = source.slice(0, m.index).split('\n').length;
      unrecognised.push(`${file}:${line} endpoints.${m[1]}(`);
    }
  }
  return { calls, unrecognised };
}

/** `apiRequest(...)` calls whose path is not an `endpoints` helper (a hand-written URL). */
export function rawApiRequests(source: string, file: string): string[] {
  const out: string[] = [];
  const call = new RegExp(`apiRequest\\s*(?:<[^>]*>)?\\(\\s*${METHOD}\\s*,\\s*(?!\\s|endpoints\\.)`, 'gi');
  for (const m of Array.from(source.matchAll(call))) {
    const line = source.slice(0, m.index).split('\n').length;
    out.push(`${file}:${line}`);
  }
  return out;
}
