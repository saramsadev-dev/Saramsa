import { describe, expect, test } from 'vitest'
import { finishedNotice, type RunActivity } from './analysisActivity'
import { runName } from './runName'

function run(runId: string, status: RunActivity['status'], projectName = 'Demo Checkout'): RunActivity {
  return {
    runId,
    projectId: `p-${runId}`,
    projectName,
    displayNumber: 1,
    name: 'Run',
    status,
    commentCount: 5,
    startedAt: '2026-11-20T10:00:00Z',
    completedAt: status === 'running' || status === 'queued' ? null : '2026-11-20T10:01:00Z',
  }
}

describe('finishedNotice', () => {
  test('nothing to say while everything seen running still runs', () => {
    expect(finishedNotice(new Set(['a']), { running: [run('a', 'running')], recent: [] })).toBeNull()
  })

  test('one finished run names its project and links to it', () => {
    const notice = finishedNotice(new Set(['a']), { running: [], recent: [run('a', 'completed')] })
    expect(notice).toMatchObject({ text: 'Analysis finished', project: 'Demo Checkout' })
    expect(notice?.run?.runId).toBe('a')
  })

  test('several finishing at once are grouped and open the menu', () => {
    const notice = finishedNotice(new Set(['a', 'b', 'c']), {
      running: [],
      recent: [run('a', 'completed'), run('b', 'partial'), run('c', 'completed')],
    })
    expect(notice).toEqual({ text: '3 analyses finished', project: null, run: null })
  })

  test('a failed run is reported as stopped early with its project', () => {
    const notice = finishedNotice(new Set(['a', 'b', 'c']), {
      running: [],
      recent: [run('a', 'completed'), run('b', 'failed', 'Mobile app'), run('c', 'completed')],
    })
    expect(notice).toEqual({ text: '2 analyses finished, 1 stopped early', project: 'Mobile app', run: null })
  })

  test('cancelled runs are not announced; runs already finished before are ignored', () => {
    expect(finishedNotice(new Set(['a']), { running: [], recent: [run('a', 'cancelled')] })).toBeNull()
    expect(finishedNotice(new Set(), { running: [], recent: [run('a', 'completed')] })).toBeNull()
  })
})

describe('runName', () => {
  test('old auto-named and nameless runs show as "Analysis #n"; real names are kept', () => {
    expect(runName('Run 2026-11-19 21:23 UTC', 2)).toBe('Analysis #2')
    expect(runName('', 3)).toBe('Analysis #3')
    expect(runName('Analysis #4', 4)).toBe('Analysis #4')
    expect(runName('Checkout launch week', 5)).toBe('Checkout launch week')
  })
})
