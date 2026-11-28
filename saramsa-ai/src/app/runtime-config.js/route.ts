// GET /runtime-config.js: the browser's runtime configuration, read from the server's environment
// on every request (src/lib/runtimeConfig.ts). Loaded by the root layout before the app starts.
import { renderRuntimeConfigScript, runtimeConfigFromEnv } from '@/lib/runtimeConfig';

// Never prerender: the whole point is to read the environment of the running container.
export const dynamic = 'force-dynamic';

export function GET(): Response {
  return new Response(renderRuntimeConfigScript(runtimeConfigFromEnv(process.env)), {
    headers: {
      'Content-Type': 'application/javascript; charset=utf-8',
      // Tiny and must follow a config change immediately (a new revision with another API_BASE_URL).
      'Cache-Control': 'no-store, max-age=0',
    },
  });
}
