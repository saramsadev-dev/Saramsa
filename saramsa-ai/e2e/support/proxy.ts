import fs from 'node:fs';
import path from 'node:path';
import type { Page, Route } from '@playwright/test';
import { API_URL, APP_API_URL } from './env';

/**
 * Forwards the page's API calls from the API the app was built against (E2E_APP_API_URL) to the
 * API under test (E2E_API_URL). A no-op when they are the same, as in CI.
 *
 * Chromium does not hand intercepted requests the bytes of an uploaded File, so a multipart body
 * arrives with an empty file part. Files passed to `chooseFile` are remembered by name and put
 * back when the request is forwarded.
 */
const files = new Map<string, Buffer>();

export const proxying = APP_API_URL !== API_URL;

/** Set a file on the page's file input, remembering its bytes for the proxy. */
export async function chooseFile(page: Page, filePath: string): Promise<void> {
  files.set(path.basename(filePath), fs.readFileSync(filePath));
  await page.locator('input[type=file]').setInputFiles(filePath);
}

function emptyFilePart(body: Buffer | null): string | null {
  const text = body?.toString('latin1') ?? '';
  const match = /filename="([^"]+)"\r\nContent-Type: [^\r]*\r\n\r\n\r\n--/.exec(text);
  return match ? match[1] : null;
}

async function forward(route: Route): Promise<void> {
  const request = route.request();
  const url = API_URL + request.url().slice(APP_API_URL.length);
  const name = (request.headers()['content-type'] || '').startsWith('multipart/') ? emptyFilePart(request.postDataBuffer()) : null;
  const buffer = name ? files.get(name) : undefined;
  try {
    if (name && buffer) {
      const boundary = `----e2e${Date.now().toString(16)}`;
      const mimeType = name.endsWith('.csv') ? 'text/csv' : 'application/octet-stream';
      const postData = Buffer.concat([
        Buffer.from(`--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="${name}"\r\nContent-Type: ${mimeType}\r\n\r\n`),
        buffer,
        Buffer.from(`\r\n--${boundary}--\r\n`),
      ]);
      const headers: Record<string, string> = { ...request.headers(), 'content-type': `multipart/form-data; boundary=${boundary}` };
      delete headers['content-length'];
      await route.fulfill({ response: await route.fetch({ url, headers, postData }) });
      return;
    }
    await route.fulfill({ response: await route.fetch({ url }) });
  } catch {
    // The API could not be reached, or the page closed while the request was in flight: the page
    // sees a network error, as it would without the proxy.
    await route.abort().catch(() => {});
  }
}

export async function installProxy(page: Page): Promise<void> {
  if (!proxying) return;
  await page.route(`${APP_API_URL}/**`, forward);
}
