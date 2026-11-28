/**
 * Runtime configuration for the browser: "build once, run in any environment".
 *
 * NEXT_PUBLIC_* values are inlined at build time, so one image could only ever talk to one API.
 * Instead the server answers `/runtime-config.js` (src/app/runtime-config.js/route.ts) from its
 * environment AT REQUEST TIME, and the root layout loads it with `strategy="beforeInteractive"`,
 * i.e. before any app code runs. `apiBase.ts` reads the result from `window`.
 *
 * Server environment -> runtime config:
 *   API_BASE_URL   -> apiBaseUrl   (unset or not an http(s) URL: omitted, so the client falls back
 *                                   to NEXT_PUBLIC_API_BASE_URL, i.e. local dev keeps working)
 *
 * Only add values here that are safe to publish: this script is public (no session needed).
 */
import { RUNTIME_CONFIG_GLOBAL, type RuntimeConfig } from './apiBase';

export const RUNTIME_CONFIG_PATH = '/runtime-config.js';

function httpUrl(value: string | undefined): string | undefined {
  const trimmed = value?.trim();
  if (!trimmed) return undefined;
  try {
    const url = new URL(trimmed);
    return url.protocol === 'http:' || url.protocol === 'https:' ? trimmed : undefined;
  } catch {
    return undefined;
  }
}

export function runtimeConfigFromEnv(env: Record<string, string | undefined>): RuntimeConfig {
  const config: RuntimeConfig = {};
  const apiBaseUrl = httpUrl(env.API_BASE_URL);
  if (apiBaseUrl) config.apiBaseUrl = apiBaseUrl;
  return config;
}

// U+2028 / U+2029: valid inside JSON strings, line terminators in older JavaScript engines.
const LINE_SEPARATORS = new RegExp(`[${String.fromCharCode(0x2028, 0x2029)}]`, 'g');

/**
 * The JavaScript body of /runtime-config.js. JSON is a JavaScript expression; `<`, U+2028 and
 * U+2029 are escaped so the value can never close a script tag or break the statement.
 */
export function renderRuntimeConfigScript(config: RuntimeConfig): string {
  const json = JSON.stringify(config)
    .replace(/</g, '\\u003c')
    .replace(LINE_SEPARATORS, (c) => '\\u' + c.charCodeAt(0).toString(16));
  return `window.${RUNTIME_CONFIG_GLOBAL} = ${json};\n`;
}
