// @vitest-environment node
import { afterEach, describe, expect, test, vi } from 'vitest'
import { renderRuntimeConfigScript, runtimeConfigFromEnv } from './runtimeConfig'
import { getApiBase, RUNTIME_CONFIG_GLOBAL } from './apiBase'
import { GET } from '@/app/runtime-config.js/route'

afterEach(() => {
  vi.unstubAllEnvs()
})

describe('runtimeConfigFromEnv', () => {
  test('API_BASE_URL becomes apiBaseUrl', () => {
    expect(runtimeConfigFromEnv({ API_BASE_URL: ' https://api.example.com ' })).toEqual({
      apiBaseUrl: 'https://api.example.com',
    })
  })

  test.each([undefined, '', '  ', 'not a url', 'javascript:alert(1)', 'ftp://api.example.com'])(
    'API_BASE_URL=%j is omitted (client falls back to the build-time value)',
    (value) => {
      expect(runtimeConfigFromEnv({ API_BASE_URL: value })).toEqual({})
    },
  )

  test('nothing else from the environment leaks into the public config', () => {
    expect(runtimeConfigFromEnv({ API_BASE_URL: 'https://a.example.com', SECRET_KEY: 's3cret' })).toEqual({
      apiBaseUrl: 'https://a.example.com',
    })
  })
})

describe('renderRuntimeConfigScript', () => {
  test('assigns the config to the window global', () => {
    const script = renderRuntimeConfigScript({ apiBaseUrl: 'https://api.example.com' })
    expect(script).toBe(`window.${RUNTIME_CONFIG_GLOBAL} = {"apiBaseUrl":"https://api.example.com"};\n`)
  })

  test('cannot break out of the script', () => {
    const lineSeparator = String.fromCharCode(0x2028)
    const evil = `https://x.example.com/</script><script>alert(1)//${lineSeparator}`
    const script = renderRuntimeConfigScript({ apiBaseUrl: evil })
    expect(script).not.toContain('</script>')
    expect(script).not.toContain(lineSeparator)
    const window: Record<string, unknown> = {}
    new Function('window', script)(window)
    expect(window[RUNTIME_CONFIG_GLOBAL]).toEqual({ apiBaseUrl: evil })
  })
})

describe('GET /runtime-config.js', () => {
  test('reads API_BASE_URL at request time, uncached', async () => {
    vi.stubEnv('API_BASE_URL', 'https://api-one.example.com')
    let res = GET()
    expect(res.headers.get('content-type')).toContain('application/javascript')
    expect(res.headers.get('cache-control')).toContain('no-store')
    expect(await res.text()).toContain('"apiBaseUrl":"https://api-one.example.com"')

    vi.stubEnv('API_BASE_URL', 'https://api-two.example.com')
    res = GET()
    expect(await res.text()).toContain('"apiBaseUrl":"https://api-two.example.com"')
  })

  test('without API_BASE_URL the config is empty', async () => {
    vi.stubEnv('API_BASE_URL', '')
    expect(await GET().text()).toBe(`window.${RUNTIME_CONFIG_GLOBAL} = {};\n`)
  })
})

describe('server-side API base', () => {
  test('server code reads API_BASE_URL from the environment first', () => {
    vi.stubEnv('API_BASE_URL', 'https://server.example.com/')
    vi.stubEnv('NEXT_PUBLIC_API_BASE_URL', 'https://baked.example.com')
    expect(getApiBase()).toBe('https://server.example.com/api/v1')
  })
})
