import { describe, test, expect } from 'vitest'
import { safeReturnTo } from './safeReturnTo'

describe('safeReturnTo', () => {
  test.each([
    ['/projects/p1/dashboard', '/projects/p1/dashboard'],
    ['/projects/p1/dashboard?tab=user-stories&push=1', '/projects/p1/dashboard?tab=user-stories&push=1'],
    ['/settings#billing', '/settings#billing'],
    ['  /projects  ', '/projects'],
    ['/a/../b', '/b'],
  ])('accepts the same-origin path %s', (raw, expected) => {
    expect(safeReturnTo(raw)).toBe(expected)
  })

  test.each([
    null,
    undefined,
    '',
    'projects',
    'https://evil.example/x',
    'http:/evil.example',
    '//evil.example/x',
    '/\\evil.example',
    '\\\\evil.example',
    '/%0a//evil.example'.replace('%0a', '\n'),
    'javascript:alert(1)',
    'data:text/html,hi',
  ])('rejects %s', (raw) => {
    expect(safeReturnTo(raw)).toBeNull()
  })
})
