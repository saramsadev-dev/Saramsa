import { describe, test, expect, vi, afterEach } from 'vitest'
import { buildApiUrl, getApiBase, getApiServerRoot, RUNTIME_CONFIG_GLOBAL } from './apiBase'

function stubEnv(env: Record<string, string | undefined>) {
  for (const [key, value] of Object.entries(env)) {
    vi.stubEnv(key, value as string)
  }
}

function setRuntimeConfig(config: unknown) {
  ;(window as unknown as Record<string, unknown>)[RUNTIME_CONFIG_GLOBAL] = config
}

afterEach(() => {
  vi.unstubAllEnvs()
  delete (window as unknown as Record<string, unknown>)[RUNTIME_CONFIG_GLOBAL]
})

describe('API base URL (build-time fallbacks)', () => {
  test('server root from NEXT_PUBLIC_API_BASE_URL gets /api/v1', () => {
    stubEnv({ NEXT_PUBLIC_API_BASE_URL: 'https://api.example.com/', NEXT_PUBLIC_API_URL: '' })
    expect(getApiBase()).toBe('https://api.example.com/api/v1')
  })

  test('defaults to the local API', () => {
    stubEnv({ NEXT_PUBLIC_API_BASE_URL: '', NEXT_PUBLIC_API_URL: '' })
    expect(getApiBase()).toBe('http://127.0.0.1:8000/api/v1')
  })

  test('a legacy /api suffix on NEXT_PUBLIC_API_URL is replaced by /api/v1', () => {
    stubEnv({ NEXT_PUBLIC_API_BASE_URL: '', NEXT_PUBLIC_API_URL: 'http://127.0.0.1:8000/api' })
    expect(getApiBase()).toBe('http://127.0.0.1:8000/api/v1')
  })

  test('buildApiUrl: v1 paths and absolute URLs', () => {
    stubEnv({ NEXT_PUBLIC_API_BASE_URL: 'https://api.example.com', NEXT_PUBLIC_API_URL: '' })
    expect(buildApiUrl('/projects/p1')).toBe('https://api.example.com/api/v1/projects/p1')
    expect(buildApiUrl('projects/p1')).toBe('https://api.example.com/api/v1/projects/p1')
    expect(buildApiUrl('')).toBe('https://api.example.com/api/v1')
    expect(buildApiUrl('https://other.example.com/x')).toBe('https://other.example.com/x')
  })
})

describe('API base URL (runtime config, browser)', () => {
  test('the runtime config wins over the build-time value', () => {
    stubEnv({ NEXT_PUBLIC_API_BASE_URL: 'https://baked.example.com' })
    setRuntimeConfig({ apiBaseUrl: 'https://api-staging.example.com/' })
    expect(getApiServerRoot()).toBe('https://api-staging.example.com')
    expect(buildApiUrl('/me')).toBe('https://api-staging.example.com/api/v1/me')
  })

  test('is read at call time, not at import time', () => {
    stubEnv({ NEXT_PUBLIC_API_BASE_URL: 'https://baked.example.com' })
    expect(getApiBase()).toBe('https://baked.example.com/api/v1')
    setRuntimeConfig({ apiBaseUrl: 'https://late.example.com/api/v1' })
    expect(getApiBase()).toBe('https://late.example.com/api/v1')
  })

  test.each([{}, { apiBaseUrl: '' }, { apiBaseUrl: '   ' }, { apiBaseUrl: 42 }, null])(
    'an empty or invalid runtime config (%j) falls back to NEXT_PUBLIC_API_BASE_URL',
    (config) => {
      stubEnv({ NEXT_PUBLIC_API_BASE_URL: 'https://baked.example.com' })
      setRuntimeConfig(config)
      expect(getApiBase()).toBe('https://baked.example.com/api/v1')
    },
  )

  test('the server-only API_BASE_URL is ignored in the browser', () => {
    stubEnv({ NEXT_PUBLIC_API_BASE_URL: 'https://baked.example.com', API_BASE_URL: 'https://server.example.com' })
    expect(getApiBase()).toBe('https://baked.example.com/api/v1')
  })
})
