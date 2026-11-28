import { describe, test, expect, vi, afterEach } from 'vitest'
import AES from 'crypto-js/aes'
import { runHref } from './analysisActivity'
import { decodeLegacyProjectId } from './legacyProjectId'
import {
  isLegacyProjectSegment,
  isProjectUuid,
  projectHref,
  projectIdFromPath,
  resolveLegacyProjectSegment,
} from './projectRoutes'

const ID = '11d1d1ff-ec5a-4c7f-8b87-7a04d16a4c09'

/** What the retired `encryptProjectId` put in URLs. */
function legacyEncrypt(plain: string, key = 'saramsa-ai-project-encryption-key-2024'): string {
  return AES.encrypt(plain, key)
    .toString()
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=/g, '')
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllEnvs()
})

describe('project routes', () => {
  test('links carry the plain UUID, the same every time', () => {
    expect(projectHref(ID)).toBe(`/projects/${ID}/dashboard/`)
    expect(projectHref(ID)).toBe(projectHref(ID))
    expect(projectHref(ID, { analysisId: 'run-1' })).toBe(`/projects/${ID}/dashboard/?analysisId=run-1`)
    expect(runHref({ projectId: ID, runId: 'run 2' })).toBe(`/projects/${ID}/dashboard/?analysisId=run+2`)
  })

  test('projectIdFromPath reads the UUID and skips legacy segments without logging', () => {
    const error = vi.spyOn(console, 'error')
    expect(projectIdFromPath(null)).toBeNull()
    expect(projectIdFromPath('/projects')).toBeNull()
    expect(projectIdFromPath(`/projects/${ID}/dashboard/`)).toBe(ID)
    expect(projectIdFromPath(`/projects/${legacyEncrypt(ID)}/dashboard/`)).toBeNull()
    expect(error).not.toHaveBeenCalled()
  })

  test('UUIDs are never mistaken for legacy segments', () => {
    expect(isProjectUuid(ID)).toBe(true)
    expect(isProjectUuid(ID.toUpperCase())).toBe(true)
    expect(isProjectUuid('not-a-uuid')).toBe(false)
    expect(isLegacyProjectSegment(ID)).toBe(false)
    expect(isLegacyProjectSegment(legacyEncrypt(ID))).toBe(true)
  })

  test('old encrypted bookmarks decode to their UUID', async () => {
    const error = vi.spyOn(console, 'error')
    const segment = legacyEncrypt(ID)
    expect(decodeLegacyProjectId(segment)).toBe(ID)
    await expect(resolveLegacyProjectSegment(segment)).resolves.toBe(ID)
    expect(error).not.toHaveBeenCalled()
  })

  test('segments that do not decode to a UUID resolve to null, quietly', async () => {
    const error = vi.spyOn(console, 'error')
    await expect(resolveLegacyProjectSegment(ID)).resolves.toBeNull()
    await expect(resolveLegacyProjectSegment('U2FsdGVkX1garbage')).resolves.toBeNull()
    await expect(resolveLegacyProjectSegment(legacyEncrypt('p1'))).resolves.toBeNull()
    expect(decodeLegacyProjectId('U2FsdGVkX1' + 'A'.repeat(40))).toBeNull()
    expect(error).not.toHaveBeenCalled()
  })

  test('links encrypted with NEXT_PUBLIC_ENCRYPTION_KEY decode, and fallback-key links still do', () => {
    vi.stubEnv('NEXT_PUBLIC_ENCRYPTION_KEY', 'custom-env-key')
    expect(decodeLegacyProjectId(legacyEncrypt(ID, 'custom-env-key'))).toBe(ID)
    expect(decodeLegacyProjectId(legacyEncrypt(ID))).toBe(ID)
    expect(decodeLegacyProjectId(legacyEncrypt(ID, 'some-other-key'))).toBeNull()
  })

  test('without the env key only the fallback key is tried', () => {
    vi.stubEnv('NEXT_PUBLIC_ENCRYPTION_KEY', '')
    expect(decodeLegacyProjectId(legacyEncrypt(ID))).toBe(ID)
    expect(decodeLegacyProjectId(legacyEncrypt(ID, 'custom-env-key'))).toBeNull()
  })
})
