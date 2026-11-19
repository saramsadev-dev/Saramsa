import { describe, test, expect, vi, beforeEach } from 'vitest'

vi.mock('@/lib/apiRequest', () => ({ apiRequest: vi.fn() }))

import { apiRequest } from '@/lib/apiRequest'
import {
  approveAndPushWorkItem,
  listAllWorkItems,
  pushWorkItems,
  updateWorkItem,
  waitForUserStory,
} from './workItemsApi'

beforeEach(() => vi.clearAllMocks())

describe('workItemsApi', () => {
  test('bulk push sends only the stored item ids (and an optional provider)', async () => {
    ;(apiRequest as any).mockResolvedValue({ data: { items: [], pushed: 0, failed: 0, skipped: 0 } })
    await pushWorkItems('p1', ['a', 'b'])
    expect(apiRequest).toHaveBeenCalledWith('post', '/projects/p1/work-items/push', { ids: ['a', 'b'] })
    await pushWorkItems('p1', ['a'], 'jira')
    expect(apiRequest).toHaveBeenLastCalledWith('post', '/projects/p1/work-items/push', { ids: ['a'], provider: 'jira' })
  })

  test('approve no longer pushes: "approve & push" is approve, then push', async () => {
    ;(apiRequest as any).mockResolvedValue({ data: { id: 'w1' } })
    await approveAndPushWorkItem('p1', 'w1')
    const paths = (apiRequest as any).mock.calls.map((c: any[]) => `${c[0]} ${c[1]}`)
    expect(paths).toEqual(['post /projects/p1/work-items/w1/approve', 'post /projects/p1/work-items/w1/push'])
  })

  test('edits PATCH exactly the given fields', async () => {
    ;(apiRequest as any).mockResolvedValue({ data: { id: 'w1' } })
    await updateWorkItem('p1', 'w1', { title: 't', acceptanceCriteria: 'ac' })
    expect(apiRequest).toHaveBeenCalledWith('patch', '/projects/p1/work-items/w1', { title: 't', acceptanceCriteria: 'ac' })
  })

  test('listAllWorkItems pages until it has every item', async () => {
    const page = (n: number, offset: number) => ({
      data: { items: Array.from({ length: n }, (_, i) => ({ id: `w${offset + i}` })), total: 250, limit: 200, offset },
    })
    ;(apiRequest as any).mockResolvedValueOnce(page(200, 0)).mockResolvedValueOnce(page(50, 200))
    const items = await listAllWorkItems('p1', { userStoryId: 's1' })
    expect(items).toHaveLength(250)
    expect(apiRequest).toHaveBeenLastCalledWith('get', '/projects/p1/work-items', { userStoryId: 's1', limit: 200, offset: 200 })
  })

  test('waitForUserStory polls until the generation finishes', async () => {
    ;(apiRequest as any)
      .mockResolvedValueOnce({ data: { id: 's1', status: 'running' } })
      .mockResolvedValueOnce({ data: { id: 's1', status: 'completed' } })
    const story = await waitForUserStory('p1', 's1', { intervalMs: 1 })
    expect(story.status).toBe('completed')
    expect(apiRequest).toHaveBeenCalledTimes(2)
  })

  test('waitForUserStory rejects with the generation error', async () => {
    ;(apiRequest as any).mockResolvedValue({ data: { id: 's1', status: 'failed', error: 'no usable items' } })
    await expect(waitForUserStory('p1', 's1', { intervalMs: 1 })).rejects.toThrow('no usable items')
  })
})
