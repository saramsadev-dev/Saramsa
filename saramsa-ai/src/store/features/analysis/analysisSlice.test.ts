import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { configureStore } from '@reduxjs/toolkit'

// apiRequest is the only side-effecting dependency the tested thunks use.
vi.mock('@/lib/apiRequest', () => ({
  apiRequest: vi.fn(),
  getApiErrorMessage: (e: any, fallback = 'Something went wrong') =>
    e?.response?.data?.error?.message || e?.message || fallback,
}))

import { apiRequest } from '@/lib/apiRequest'
import analysisReducer, {
  resolveAnalyzingTask,
  replaceInHistory,
  setTaskIdForEntry,
  cancelAnalysisTask,
  generateUserStories,
  analyzeComments,
  retriggerAnalysis,
  resumeInFlightTask,
  ingestFile,
  startAnalysisRun,
  clearAnalysisData,
  clearError,
  selectIsGeneratingWorkItems,
  selectAnalysisLifecycleState,
  runToAnalysisData,
  runToHistoryEntry,
  keepSkippedCounts,
} from './analysisSlice'
import { AnalysisLifecycleState } from '@/lib/analysisConstants'

// Full initial state (reducer with unknown action), to spread + override.
const baseState = () => analysisReducer(undefined, { type: '@@init' } as any)
const entry = (over: any = {}) => ({
  id: 'e1', analysis_date: '', comments_count: 0, positive_pct: 0, status: 'analyzing', ...over,
})

beforeEach(() => vi.clearAllMocks())

describe('analysisSlice reducers (restored)', () => {
  test('resolveAnalyzingTask resolves a placeholder to terminal + releases selection + clears current task', () => {
    const start = {
      ...baseState(),
      analysisHistory: [entry({ id: 'analyzing_t1' })],
      selectedAnalysisId: 'analyzing_t1',
      currentTaskId: 't1',
      currentTaskStatus: 'analyzing' as const,
    }
    const next = analysisReducer(start, resolveAnalyzingTask({ placeholderId: 'analyzing_t1', taskId: 't1', historyStatus: 'cancelled' }))
    expect(next.analysisHistory[0].status).toBe('cancelled')
    expect(next.selectedAnalysisId).toBeNull()
    expect(next.currentTaskId).toBeNull()
    expect(next.currentTaskStatus).toBe('idle')
  })

  test('resolveAnalyzingTask swaps the placeholder id to the real insight id', () => {
    const start = {
      ...baseState(),
      analysisHistory: [entry({ id: 'analyzing_t2' })],
      selectedAnalysisId: 'analyzing_t2',
    }
    const next = analysisReducer(start, resolveAnalyzingTask({ placeholderId: 'analyzing_t2', historyStatus: 'completed', insightId: 'insight_abc' }))
    expect(next.analysisHistory[0].id).toBe('insight_abc')
    expect(next.analysisHistory[0].status).toBe('completed')
    expect(next.selectedAnalysisId).toBe('insight_abc')
  })

  test('replaceInHistory swaps the matching row, prepends when missing', () => {
    const start = { ...baseState(), analysisHistory: [entry({ id: 'analyzing_x' })] }
    const next = analysisReducer(start, replaceInHistory({ oldId: 'analyzing_x', entry: entry({ id: 'insight_x', status: 'completed' }) }))
    expect(next.analysisHistory).toHaveLength(1)
    expect(next.analysisHistory[0].id).toBe('insight_x')

    const next2 = analysisReducer(next, replaceInHistory({ oldId: 'missing', entry: entry({ id: 'insight_y', status: 'completed' }) }))
    expect(next2.analysisHistory).toHaveLength(2)
    expect(next2.analysisHistory[0].id).toBe('insight_y')
  })

  test('setTaskIdForEntry attaches the run id to the matching row', () => {
    const start = { ...baseState(), analysisHistory: [entry({ id: 'analyzing_z' })] }
    const next = analysisReducer(start, setTaskIdForEntry({ tempId: 'analyzing_z', taskId: 'run-1' }))
    expect(next.analysisHistory[0].task_id).toBe('run-1')
  })
})

describe('analysisSlice thunks (restored)', () => {
  const invoke = (thunk: any, dispatch = vi.fn()) =>
    thunk(dispatch, vi.fn(() => ({ analysis: {} })), undefined)

  const story = (over: any = {}) => ({
    id: 's1', projectId: 'p1', analysisRunId: 'run-1', title: 't', status: 'queued', error: null,
    requestedById: null, workItemCount: 0, report: {}, createdAt: '', completedAt: null, ...over,
  })
  const respondTo = (routes: Record<string, any>) =>
    (apiRequest as any).mockImplementation((method: string, path: string) => {
      const hit = routes[`${method} ${path}`]
      return hit instanceof Error ? Promise.reject(hit) : Promise.resolve(hit)
    })

  test('generateUserStories starts generation for the run, waits for it, then loads its items', async () => {
    respondTo({
      'post /projects/p1/user-stories': { data: story() },
      'get /projects/p1/user-stories/s1': { data: story({ status: 'completed', workItemCount: 1 }) },
      'get /projects/p1/work-items': { data: { items: [{ id: 'wi1' }], total: 1, limit: 200, offset: 0 } },
    })
    const dispatch = vi.fn()
    const res: any = await invoke(generateUserStories({ projectId: 'p1', analysisRunId: 'run-1' }), dispatch)
    expect(apiRequest).toHaveBeenCalledWith('post', '/projects/p1/user-stories', { analysisRunId: 'run-1' })
    expect(apiRequest).toHaveBeenCalledWith('get', '/projects/p1/work-items', expect.objectContaining({ userStoryId: 's1' }))
    expect(res.type).toContain('/fulfilled')
    expect(res.payload.workItems[0].id).toBe('wi1')
    // The items are handed to the work-items view for this run.
    expect(dispatch).toHaveBeenCalledWith(expect.objectContaining({
      type: 'userStories/setRunWorkItems',
      payload: expect.objectContaining({ runId: 'run-1' }),
    }))
  })

  test('generateUserStories sends regenerate: true when asked to generate again', async () => {
    respondTo({
      'post /projects/p1/user-stories': { data: story() },
      'get /projects/p1/user-stories/s1': { data: story({ status: 'completed', workItemCount: 1 }) },
      'get /projects/p1/work-items': { data: { items: [{ id: 'wi1' }], total: 1, limit: 200, offset: 0 } },
    })
    const res: any = await invoke(generateUserStories({ projectId: 'p1', analysisRunId: 'run-1', regenerate: true }))
    expect(apiRequest).toHaveBeenCalledWith('post', '/projects/p1/user-stories', { analysisRunId: 'run-1', regenerate: true })
    expect(res.type).toContain('/fulfilled')
  })

  test('generateUserStories rejects with the failed generation error', async () => {
    respondTo({
      'post /projects/p1/user-stories': { data: story() },
      'get /projects/p1/user-stories/s1': { data: story({ status: 'failed', error: 'model returned nothing' }) },
    })
    const res: any = await invoke(generateUserStories({ projectId: 'p1', analysisRunId: 'run-1' }))
    expect(res.type).toContain('/rejected')
    expect(res.payload).toBe('model returned nothing')
  })

  test('cancelAnalysisTask POSTs the run cancel and transitions a real store to cancelled', async () => {
    ;(apiRequest as any).mockResolvedValue({ data: { id: 'run-9', status: 'cancelled' } })
    const store = configureStore({
      reducer: { analysis: analysisReducer },
      preloadedState: {
        analysis: {
          ...baseState(),
          analysisHistory: [entry({ id: 'analyzing_9' })],
          selectedAnalysisId: 'analyzing_9',
          projectId: 'p1',
          currentTaskId: 'run-9',
          currentTaskStatus: 'analyzing' as const,
        },
      },
    })
    const res: any = await store.dispatch(cancelAnalysisTask({ taskId: 'run-9', tempId: 'analyzing_9' }) as any)
    expect(apiRequest).toHaveBeenCalledWith('post', '/projects/p1/analysis-runs/run-9/cancel')
    expect(res.type).toContain('/fulfilled')
    // End state: placeholder marked cancelled, selection released, task cleared.
    expect(store.getState().analysis.analysisHistory[0].status).toBe('cancelled')
    expect(store.getState().analysis.selectedAnalysisId).toBeNull()
    expect(store.getState().analysis.currentTaskId).toBeNull()
  })

  test('generateUserStories rejects with the API error message (e.g. quota)', async () => {
    ;(apiRequest as any).mockRejectedValue({
      response: { status: 429, data: { error: { code: 'quota_exceeded', message: 'Work item generation quota used up', details: {} } } },
    })
    const res: any = await invoke(generateUserStories({ projectId: 'p1', analysisRunId: 'run-1' }))
    expect(res.type).toContain('/rejected')
    expect(res.payload).toBe('Work item generation quota used up')
    expect(res.meta.apiCode).toBe('quota_exceeded')
  })

  test('generateUserStories rejections without an API code carry none', async () => {
    ;(apiRequest as any).mockRejectedValue(new Error('network down'))
    const res: any = await invoke(generateUserStories({ projectId: 'p1', analysisRunId: 'run-1' }))
    expect(res.type).toContain('/rejected')
    expect(res.meta.apiCode).toBeUndefined()
  })
})

const run = (over: any = {}) => ({
  id: 'run-1',
  projectId: 'p1',
  datasetId: 'ds-1',
  taxonomyId: null,
  displayNumber: 1,
  name: 'Run 1',
  status: 'completed',
  error: null,
  rediscoverFeatures: false,
  progress: { itemsTotal: 2, itemsClassified: 2, itemsFailed: 0, batchesTotal: 1, batchesDone: 1, batchesFailed: 0 },
  requestedById: null,
  startedAt: '2026-11-19T10:00:00Z',
  completedAt: '2026-11-19T10:01:00Z',
  createdAt: '2026-11-19T10:00:00Z',
  updatedAt: '2026-11-19T10:01:00Z',
  results: {
    totals: { items: 2, classified: 2, failed: 0, mapped: 2, unmapped: 0, positive: 1, negative: 1, neutral: 0, notFeedback: 3 },
    overall: { positive: 50, negative: 50, neutral: 0 },
    features: [{
      key: 'checkout',
      name: 'Checkout',
      description: 'Paying for an order',
      commentCount: 2,
      sentimentCounts: { positive: 1, negative: 1, neutral: 0 },
      sentiment: { positive: 50, negative: 50, neutral: 0 },
      keywords: ['pay'],
      sampleComments: { positive: [{ feedbackItemId: 'f1', text: 'smooth' }], negative: [], neutral: [] },
    }],
    positiveKeywords: ['smooth'],
    negativeKeywords: ['slow'],
    insights: ['Checkout splits opinion'],
    dimensions: { plan: { pro: 2 } },
    domain: null,
  },
  ...over,
})

describe('run adapters', () => {
  test('runToAnalysisData maps a v1 run to the dashboard shape (percentages kept)', () => {
    const data = runToAnalysisData(run() as any)
    expect(data.id).toBe('run-1')
    expect(data.datasetId).toBe('ds-1')
    expect(data.analysisData.overall).toEqual({ positive: 50, negative: 50, neutral: 0, mixed: 0, none: 0 })
    expect(data.analysisData.counts).toEqual({ total: 2, positive: 1, negative: 1, neutral: 0, mixed: 0, none: 0, notFeedback: 3 })
    expect(data.analysisData.features[0]).toMatchObject({
      featureId: 'checkout',
      name: 'Checkout',
      comment_count: 2,
      keywords: ['pay'],
      sample_comments: { positive: ['smooth'], negative: [], neutral: [], mixed: [], none: [] },
    })
    expect(data.analysisData.positive_keywords).toEqual(['smooth'])
    expect(data.insights).toEqual(['Checkout splits opinion'])
  })

  test('runToAnalysisData tolerates a run without results', () => {
    const data = runToAnalysisData(run({ status: 'running', results: null }) as any)
    expect(data.analysisData.features).toEqual([])
    expect(data.analysisData.counts.total).toBe(2)
    expect(data.analysisData.counts.notFeedback).toBe(0)
  })

  test('runToHistoryEntry shows queued/running runs as analyzing and cancellable', () => {
    const e = runToHistoryEntry(run({ status: 'running', results: null }) as any)
    expect(e.status).toBe('analyzing')
    expect(e.task_id).toBe('run-1')
    const done = runToHistoryEntry(run() as any)
    expect(done.status).toBe('completed')
    expect(done.task_id).toBeUndefined()
    expect(done.comments_count).toBe(2)
    expect(done.skipped_count).toBe(3)
    expect(e.skipped_count).toBeUndefined()
  })

  test('keepSkippedCounts carries known skipped counts over a history refetch while the run is unchanged', () => {
    const prev = [
      entry({ id: 'a', status: 'completed', comments_count: 517, skipped_count: 17 }),
      entry({ id: 'b', status: 'partial', comments_count: 10, skipped_count: 2 }),
    ]
    const next = keepSkippedCounts(
      [
        entry({ id: 'a', status: 'completed', comments_count: 517 }),
        entry({ id: 'b', status: 'completed', comments_count: 10 }), // retried since
        entry({ id: 'c', status: 'completed', comments_count: 5 }),
      ],
      prev,
    )
    expect(next.map((e) => e.skipped_count)).toEqual([17, undefined, undefined])
  })

  test('loading a finished run records its skipped count on the sidebar row', () => {
    const start = { ...baseState(), analysisHistory: [entry({ id: 'run-1', status: 'completed', comments_count: 5 })] }
    const next = analysisReducer(start, {
      type: 'analysis/fetchById/fulfilled',
      payload: runToAnalysisData(run() as any),
    } as any)
    expect(next.analysisHistory[0].skipped_count).toBe(3)
  })
})

// The polling thunks poll the run with setInterval. We drive them with a real
// store (so nested dispatches like fetchAnalysisHistory run) + fake timers,
// and route apiRequest by method + URL.
describe('analysisSlice polling thunks', () => {
  const makeStore = () => configureStore({ reducer: { analysis: analysisReducer } })

  // Match apiRequest(method, url, ...) by "METHOD url-substring" → response.
  const route = (handlers: Array<[string, any]>) => {
    ;(apiRequest as any).mockImplementation((method: string, url: string) => {
      for (const [pattern, resp] of handlers) {
        const [m, path] = pattern.split(' ')
        if (method === m && url.includes(path)) {
          return resp instanceof Error ? Promise.reject(resp) : Promise.resolve(resp)
        }
      }
      return Promise.resolve({ data: { items: [], total: 0, limit: 0, offset: 0 } })
    })
  }

  beforeEach(() => { vi.clearAllMocks(); vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers() })

  test('analyzeComments stores a dataset, starts a run, polls to completion', async () => {
    route([
      ['post /projects/p1/feedback-datasets', { data: { id: 'ds-1' } }],
      ['post /projects/p1/analysis-runs', { data: run({ status: 'queued', results: null }) }],
      ['get /projects/p1/analysis-runs/run-1', { data: run() }],
    ])
    const store = makeStore()
    const p = store.dispatch(analyzeComments({ comments: ['a'], projectId: 'p1' }) as any)
    await vi.advanceTimersByTimeAsync(2000)
    const res: any = await p
    expect(res.type).toContain('/fulfilled')
    expect(res.payload.id).toBe('run-1')
    expect(res.payload.partial).toBe(false)
    expect(res.payload.analysisData.analysisData.counts.total).toBe(2)
    expect(apiRequest).toHaveBeenCalledWith(
      'post', '/projects/p1/feedback-datasets',
      expect.objectContaining({ items: [{ text: 'a' }] }),
    )
    expect(apiRequest).toHaveBeenCalledWith('post', '/projects/p1/analysis-runs', { datasetId: 'ds-1' })
  })

  test('a partial run is terminal (no 30-min hang)', async () => {
    route([
      ['post /projects/p1/feedback-datasets', { data: { id: 'ds-1' } }],
      ['post /projects/p1/analysis-runs', { data: run({ status: 'queued', results: null }) }],
      ['get /projects/p1/analysis-runs/run-1', { data: run({ status: 'partial' }) }],
    ])
    const store = makeStore()
    const p = store.dispatch(analyzeComments({ comments: ['a'], projectId: 'p1' }) as any)
    await vi.advanceTimersByTimeAsync(2000)
    const res: any = await p
    expect(res.type).toContain('/fulfilled')
    expect(res.payload.partial).toBe(true)
  })

  test('analyzeComments rejects with the run error when the run fails', async () => {
    route([
      ['post /projects/p1/feedback-datasets', { data: { id: 'ds-1' } }],
      ['post /projects/p1/analysis-runs', { data: run({ status: 'queued', results: null }) }],
      ['get /projects/p1/analysis-runs/run-1', { data: run({ status: 'failed', error: 'kaboom', results: null }) }],
    ])
    const store = makeStore()
    const p = store.dispatch(analyzeComments({ comments: ['a'], projectId: 'p1' }) as any)
    await vi.advanceTimersByTimeAsync(2000)
    const res: any = await p
    expect(res.type).toContain('/rejected')
    expect(res.payload).toContain('kaboom')
  })

  test('starting a run surfaces the API error message (quota)', async () => {
    const quota: any = new Error('Monthly analysis quota used up')
    quota.response = { status: 429, data: { error: { code: 'quota_exceeded', message: 'Monthly analysis quota used up' } } }
    route([
      ['post /projects/p1/feedback-datasets', { data: { id: 'ds-1' } }],
      ['post /projects/p1/analysis-runs', quota],
    ])
    const store = makeStore()
    const res: any = await store.dispatch(analyzeComments({ comments: ['a'], projectId: 'p1' }) as any)
    expect(res.type).toContain('/rejected')
    expect(res.payload).toBe('Monthly analysis quota used up')
  })

  test('retriggerAnalysis POSTs retry, polls the same run, refreshes history, selects it', async () => {
    route([
      ['post /projects/p1/analysis-runs/run-1/retry', { data: run({ status: 'queued' }) }],
      ['get /projects/p1/analysis-runs/run-1', { data: run() }],
      ['get /projects/p1/analysis-runs', { data: { items: [run()], total: 1, limit: 100, offset: 0 } }],
    ])
    const store = makeStore()
    const p = store.dispatch(retriggerAnalysis({ analysisId: 'run-1', projectId: 'p1' }) as any)
    await vi.advanceTimersByTimeAsync(2000)
    const res: any = await p
    expect(res.type).toContain('/fulfilled')
    expect(apiRequest).toHaveBeenCalledWith('post', '/projects/p1/analysis-runs/run-1/retry')
    expect(store.getState().analysis.selectedAnalysisId).toBe('run-1')
    expect(store.getState().analysis.analysisHistory.some(e => e.id === 'run-1')).toBe(true)
  })

  test('ingestFile uploads (multipart), starts a run on the dataset, tags the placeholder, refreshes history', async () => {
    route([
      ['post /projects/p1/feedback-uploads', { data: { id: 'ds-1', itemCount: 2 } }],
      ['post /projects/p1/analysis-runs', { data: run({ status: 'queued', results: null }) }],
      ['get /projects/p1/analysis-runs/run-1', { data: run() }],
    ])
    const store = makeStore()
    store.dispatch({ type: 'analysis/prependToHistoryAction', payload: entry({ id: 'analyzing_1' }) })
    const file = new File(['x'], 'f.csv', { type: 'text/csv' })
    const p = store.dispatch(ingestFile({ file, projectId: 'p1', placeholderId: 'analyzing_1' }) as any)
    await vi.advanceTimersByTimeAsync(0)
    expect(store.getState().analysis.analysisHistory.find(e => e.id === 'analyzing_1')?.task_id).toBe('run-1')
    await vi.advanceTimersByTimeAsync(2000)
    const res: any = await p
    expect(res.type).toContain('/fulfilled')
    expect(res.payload.id).toBe('run-1')
    expect(apiRequest).toHaveBeenCalledWith('post', '/projects/p1/feedback-uploads', expect.any(FormData), true, true)
    expect(apiRequest).toHaveBeenCalledWith('post', '/projects/p1/analysis-runs', { datasetId: 'ds-1' })
  })

  test('re-analyzing preserves all source datasets and asks to rediscover features', async () => {
    route([
      ['post /projects/p1/analysis-runs', { data: run({ status: 'queued', results: null }) }],
      ['get /projects/p1/analysis-runs/run-1', { data: run() }],
    ])
    const store = makeStore()
    const pending = store.dispatch(startAnalysisRun({ projectId: 'p1', datasetIds: ['ds-1', 'ds-2'], rediscoverFeatures: true }) as any)
    await vi.advanceTimersByTimeAsync(2000)
    expect((await pending).type).toContain('/fulfilled')
    expect(apiRequest).toHaveBeenCalledWith('post', '/projects/p1/analysis-runs', { datasetIds: ['ds-1', 'ds-2'], rediscoverFeatures: true })
  })

  test('resumeInFlightTask polls an existing run to completion + selects it', async () => {
    route([
      ['get /projects/p1/analysis-runs/run-z', { data: run({ id: 'run-z' }) }],
    ])
    const store = makeStore()
    const p = store.dispatch(resumeInFlightTask({ taskId: 'run-z', projectId: 'p1' }) as any)
    await vi.advanceTimersByTimeAsync(2000)
    const res: any = await p
    expect(res.type).toContain('/fulfilled')
    expect(res.payload.id).toBe('run-z')
    expect(store.getState().analysis.selectedAnalysisId).toBe('run-z')
  })
})

describe('analysisSlice work-item generation flag + clearAnalysisData (I2)', () => {
  const makeStore = () => configureStore({ reducer: { analysis: analysisReducer } })

  test('generateUserStories sets isGeneratingWorkItems true in-flight, false after success', async () => {
    let resolveReq: (v: any) => void = () => {}
    ;(apiRequest as any).mockImplementationOnce(() => new Promise(r => { resolveReq = r }))
    // After the start call: the story is complete and has no items.
    ;(apiRequest as any).mockResolvedValue({ data: { id: 's1', status: 'completed', items: [], total: 0 } })
    const store = makeStore()
    const p = store.dispatch(generateUserStories({ projectId: 'p1', analysisRunId: 'run-1' }) as any)
    // pending → loader on
    expect(store.getState().analysis.isGeneratingWorkItems).toBe(true)
    resolveReq({ data: { id: 's1', status: 'completed', items: [], total: 0 } })
    await p
    // finally → loader off
    expect(store.getState().analysis.isGeneratingWorkItems).toBe(false)
  })

  test('generateUserStories resets isGeneratingWorkItems on error', async () => {
    ;(apiRequest as any).mockRejectedValue({ response: { status: 500 } })
    const store = makeStore()
    await store.dispatch(generateUserStories({ projectId: 'p1', analysisRunId: 'run-1' }) as any)
    expect(store.getState().analysis.isGeneratingWorkItems).toBe(false)
  })

  test('clearAnalysisData clears displayed data but preserves history', () => {
    const start = {
      ...baseState(),
      analysisHistory: [entry({ id: 'insight_keep' })],
      analysisData: { id: 'x' } as any,
      selectedAnalysisData: { id: 'x' } as any,
      selectedRun: { id: 'x' } as any,
    }
    const next = analysisReducer(start, clearAnalysisData())
    expect(next.analysisData).toBeNull()
    expect(next.selectedAnalysisData).toBeNull()
    expect(next.selectedRun).toBeNull()
    expect(next.analysisHistory).toHaveLength(1) // history untouched
  })

  test('clearError clears all error fields (fixes stuck error banner)', () => {
    const start = {
      ...baseState(),
      selectedAnalysisError: 'load failed',
      historyError: 'history failed',
      currentTaskError: 'task failed',
      analysisData: { id: 'x' } as any,
    }
    const next = analysisReducer(start, clearError())
    expect(next.selectedAnalysisError).toBeNull()
    expect(next.historyError).toBeNull()
    expect(next.currentTaskError).toBeNull()
    expect(next.analysisData).not.toBeNull() // data left intact — only errors cleared
  })
})

describe('analysisSlice derived selectors (I2)', () => {
  const mk = (over: any = {}) => ({ analysis: { ...baseState(), ...over } })

  test('selectIsGeneratingWorkItems reflects the flag', () => {
    expect(selectIsGeneratingWorkItems(mk({ isGeneratingWorkItems: true }))).toBe(true)
    expect(selectIsGeneratingWorkItems(mk())).toBe(false)
    expect(selectIsGeneratingWorkItems(undefined)).toBe(false)
  })

  test('selectAnalysisLifecycleState maps the flat task status to the enum', () => {
    expect(selectAnalysisLifecycleState(mk({ currentTaskStatus: 'uploading' }), 'a')).toBe(AnalysisLifecycleState.INGESTING)
    expect(selectAnalysisLifecycleState(mk({ currentTaskStatus: 'analyzing' }), 'a')).toBe(AnalysisLifecycleState.ANALYZING)
    expect(selectAnalysisLifecycleState(mk({ currentTaskStatus: 'failed' }), 'a')).toBe(AnalysisLifecycleState.FAILED)
    expect(selectAnalysisLifecycleState(mk({ currentTaskStatus: 'analyzing' }), null)).toBe(AnalysisLifecycleState.IDLE)
  })
})
