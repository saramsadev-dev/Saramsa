import { describe, test, expect, vi, afterEach } from 'vitest'

async function loadWithEnv(env: Record<string, string | undefined>) {
  vi.resetModules()
  for (const [key, value] of Object.entries(env)) {
    vi.stubEnv(key, value as string)
  }
  return import('./apiBase')
}

afterEach(() => {
  vi.unstubAllEnvs()
})

describe('API base URL', () => {
  test('server root from NEXT_PUBLIC_API_BASE_URL gets /api/v1', async () => {
    const { API_BASE } = await loadWithEnv({
      NEXT_PUBLIC_API_BASE_URL: 'https://api.example.com/',
      NEXT_PUBLIC_API_URL: '',
    })
    expect(API_BASE).toBe('https://api.example.com/api/v1')
  })

  test('a legacy /api suffix on NEXT_PUBLIC_API_URL is replaced by /api/v1', async () => {
    const { API_BASE } = await loadWithEnv({
      NEXT_PUBLIC_API_BASE_URL: '',
      NEXT_PUBLIC_API_URL: 'http://127.0.0.1:8000/api',
    })
    expect(API_BASE).toBe('http://127.0.0.1:8000/api/v1')
  })

  test('buildApiUrl: v1 paths, legacy /api paths and absolute URLs', async () => {
    const { buildApiUrl } = await loadWithEnv({
      NEXT_PUBLIC_API_BASE_URL: 'https://api.example.com',
      NEXT_PUBLIC_API_URL: '',
    })
    expect(buildApiUrl('/projects/p1')).toBe('https://api.example.com/api/v1/projects/p1')
    expect(buildApiUrl('/api/work-items/review/')).toBe('https://api.example.com/api/work-items/review/')
    expect(buildApiUrl('https://other.example.com/x')).toBe('https://other.example.com/x')
  })
})
