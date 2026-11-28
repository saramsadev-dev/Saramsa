import AES from 'crypto-js/aes';
import Utf8 from 'crypto-js/enc-utf8';
import { isProjectUuid } from './projectRoutes';

/**
 * Decode-only shim for project links minted by older builds, which put
 * `AES.encrypt(projectId, key)` (URL-safe base64, padding stripped) in the
 * route. The key below was the public fallback; it shipped in the browser
 * bundle, so this was never secret. Only used to redirect an old bookmark to
 * its canonical `/projects/{uuid}/...` URL.
 *
 * Import via `resolveLegacyProjectSegment` so crypto-js loads lazily.
 */
const LEGACY_KEY = 'saramsa-ai-project-encryption-key-2024';

/** The project UUID inside a legacy encrypted segment, or null. Never throws. */
export function decodeLegacyProjectId(segment: string): string | null {
  try {
    let b64 = segment.replace(/-/g, '+').replace(/_/g, '/');
    while (b64.length % 4) b64 += '=';
    const plain = AES.decrypt(b64, LEGACY_KEY).toString(Utf8);
    return isProjectUuid(plain) ? plain : null;
  } catch {
    return null;
  }
}
