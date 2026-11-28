import AES from 'crypto-js/aes';
import Utf8 from 'crypto-js/enc-utf8';
import { isProjectUuid } from './projectRoutes';

/**
 * Decode-only shim for project links minted by older builds, which put
 * `AES.encrypt(projectId, key)` (URL-safe base64, padding stripped) in the
 * route. The key was `NEXT_PUBLIC_ENCRYPTION_KEY` when set, else the public
 * fallback below; both shipped in the browser bundle, so this was never
 * secret. Only used to redirect an old bookmark to its canonical
 * `/projects/{uuid}/...` URL.
 *
 * Import via `resolveLegacyProjectSegment` so crypto-js loads lazily.
 */
export const LEGACY_FALLBACK_KEY = 'saramsa-ai-project-encryption-key-2024';

/** Keys old builds may have encrypted with: the env key (if set) first, then the fallback. */
function legacyKeys(): string[] {
  const envKey = process.env.NEXT_PUBLIC_ENCRYPTION_KEY;
  return envKey && envKey !== LEGACY_FALLBACK_KEY ? [envKey, LEGACY_FALLBACK_KEY] : [LEGACY_FALLBACK_KEY];
}

function decryptWith(b64: string, key: string): string | null {
  try {
    const plain = AES.decrypt(b64, key).toString(Utf8);
    return isProjectUuid(plain) ? plain : null;
  } catch {
    return null;
  }
}

/** The project UUID inside a legacy encrypted segment, or null. Never throws. */
export function decodeLegacyProjectId(segment: string): string | null {
  try {
    let b64 = segment.replace(/-/g, '+').replace(/_/g, '/');
    while (b64.length % 4) b64 += '=';
    for (const key of legacyKeys()) {
      const id = decryptWith(b64, key);
      if (id) return id;
    }
    return null;
  } catch {
    return null;
  }
}
