import { describe, test, expect } from 'vitest'
import { pickActiveWorkspace } from './workspace'
import type { Workspace } from '@/types/api'

const ws = (id: string, isDefault = false): Workspace => ({
  id,
  name: id,
  description: '',
  role: 'member',
  isDefault,
  createdAt: '2026-01-01T00:00:00Z',
})

describe('pickActiveWorkspace', () => {
  test('keeps the stored selection while the user is still a member', () => {
    expect(pickActiveWorkspace([ws('a', true), ws('b')], 'b')?.id).toBe('b')
  })

  test('falls back to the server default when the stored one is gone', () => {
    expect(pickActiveWorkspace([ws('a'), ws('b', true)], 'gone')?.id).toBe('b')
  })

  test('falls back to the first workspace when none is default', () => {
    expect(pickActiveWorkspace([ws('a'), ws('b')], null)?.id).toBe('a')
  })

  test('no workspaces: none', () => {
    expect(pickActiveWorkspace([], 'a')).toBeNull()
  })
})
