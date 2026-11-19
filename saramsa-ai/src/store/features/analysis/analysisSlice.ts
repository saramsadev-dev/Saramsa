/**
 * Analysis state management.
 *
 * Principles:
 * 1. Backend is the ONLY source of truth
 * 2. No localStorage caching of analysis data
 * 3. Force refetch on every mount
 * 4. Simple loading states
 * 5. No optimistic updates
 * 6. No race conditions
 */

import { createSlice, PayloadAction, createAsyncThunk } from '@reduxjs/toolkit';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import type { AnalysisData, FeatureSentiment } from '@/types/analysis';
import type {
  AnalysisRun,
  AnalysisRunStatus,
  AnalysisRunSummary,
  FeedbackDataset,
  FeedbackItem,
  Page,
} from '@/types/api';
import type { RootState } from '@/store/store';
import { AnalysisLifecycleState, isFetchableAnalysisId } from '@/lib/analysisConstants';

// ============================================================================
// TYPES
// ============================================================================

export interface AnalysisHistoryEntry {
  id: string;
  analysis_date: string;
  comments_count: number;
  positive_pct: number;
  status: string;
  display_number?: number;
  name?: string;
  /** Run id to cancel while the run is queued/running. */
  task_id?: string;
  file_name?: string;
}

/** What the run-starting/polling thunks resolve with. */
export interface AnalysisRunOutcome {
  id: string;
  run: AnalysisRun;
  analysisData: AnalysisData;
  partial: boolean;
  cancelled: boolean;
}

interface AnalysisState {
  // History list for sidebar
  analysisHistory: AnalysisHistoryEntry[];
  historyLoading: boolean;
  historyError: string | null;

  // Currently selected analysis
  selectedAnalysisId: string | null;
  selectedAnalysisData: AnalysisData | null;
  selectedAnalysisLoading: boolean;
  selectedAnalysisError: string | null;

  // Currently running analysis (upload → analyze flow); the id is the run id
  currentTaskId: string | null;
  currentTaskStatus: 'idle' | 'uploading' | 'analyzing' | 'completed' | 'failed';
  currentTaskError: string | null;

  // Whether a work-item (user-story) generation request is in flight
  isGeneratingWorkItems: boolean;

  // Project context
  projectId: string | null;

  // Fields consumed by components that read these directly.
  analysisData: AnalysisData | null;
  deepAnalysis: any | null;
  loadedComments: string[] | null;
}

const initialState: AnalysisState = {
  analysisHistory: [],
  historyLoading: false,
  historyError: null,

  selectedAnalysisId: null,
  selectedAnalysisData: null,
  selectedAnalysisLoading: false,
  selectedAnalysisError: null,

  currentTaskId: null,
  currentTaskStatus: 'idle',
  currentTaskError: null,

  isGeneratingWorkItems: false,

  projectId: null,

  analysisData: null,
  deepAnalysis: null,
  loadedComments: null,
};

// ============================================================================
// HELPERS
// ============================================================================

const ACTIVE_RUN_STATUSES: ReadonlySet<string> = new Set<AnalysisRunStatus>(['queued', 'running']);

export function isRunActive(status: string | null | undefined): boolean {
  return typeof status === 'string' && ACTIVE_RUN_STATUSES.has(status);
}

/** Map a run status to the sidebar's history vocabulary. */
export function runHistoryStatus(status: AnalysisRunStatus): string {
  return isRunActive(status) ? 'analyzing' : status;
}

/** Sidebar row for a run. */
export function runToHistoryEntry(run: AnalysisRunSummary | AnalysisRun): AnalysisHistoryEntry {
  const results = 'results' in run ? run.results : null;
  return {
    id: run.id,
    analysis_date: run.createdAt,
    comments_count: run.progress?.itemsTotal ?? 0,
    positive_pct: results ? Math.round(results.overall.positive) : 0,
    status: runHistoryStatus(run.status),
    display_number: run.displayNumber,
    name: run.name,
    task_id: isRunActive(run.status) ? run.id : undefined,
  };
}

/**
 * Adapt a `/api/v1` analysis run to the dashboard's AnalysisData shape.
 * Sentiment shares stay percentages (0-100), as the charts expect.
 */
export function runToAnalysisData(run: AnalysisRun): AnalysisData {
  const results = run.results;
  const features: FeatureSentiment[] = (results?.features ?? []).map((f) => ({
    featureId: f.key,
    name: f.name,
    description: f.description ?? '',
    sentiment: {
      positive: f.sentiment.positive,
      negative: f.sentiment.negative,
      neutral: f.sentiment.neutral,
    },
    keywords: f.keywords ?? [],
    comment_count: f.commentCount,
    sample_comments: {
      positive: (f.sampleComments?.positive ?? []).map((c) => c.text),
      negative: (f.sampleComments?.negative ?? []).map((c) => c.text),
      neutral: (f.sampleComments?.neutral ?? []).map((c) => c.text),
    },
  }));

  return {
    id: run.id,
    projectId: run.projectId,
    datasetId: run.datasetId,
    name: run.name,
    status: run.status,
    createdAt: run.completedAt ?? run.createdAt,
    completedAt: run.completedAt,
    insights: results?.insights ?? [],
    dimensions: results?.dimensions ?? {},
    analysisData: {
      overall: {
        positive: results?.overall.positive ?? 0,
        negative: results?.overall.negative ?? 0,
        neutral: results?.overall.neutral ?? 0,
      },
      counts: {
        total: results?.totals.items ?? run.progress?.itemsTotal ?? 0,
        positive: results?.totals.positive ?? 0,
        negative: results?.totals.negative ?? 0,
        neutral: results?.totals.neutral ?? 0,
      },
      features,
      positive_keywords: results?.positiveKeywords ?? [],
      negative_keywords: results?.negativeKeywords ?? [],
    },
    work_items: [],
  };
}

const POLL_INTERVAL_MS = 2000;
const MAX_POLLS = 900; // 30 minutes

/**
 * Poll a run until it leaves queued/running. Resolves with the finished run
 * (completed, partial or cancelled); rejects with the run's error when it failed.
 */
function waitForRun(projectId: string, runId: string, signal?: AbortSignal): Promise<AnalysisRun> {
  return new Promise((resolve, reject) => {
    let pollCount = 0;
    let stopped = false;
    const stop = () => {
      stopped = true;
      clearInterval(pollInterval);
    };

    const pollInterval = setInterval(async () => {
      if (stopped) return;
      try {
        pollCount++;
        const response = await apiRequest('get', endpoints.analysisRuns.detail(projectId, runId));
        if (stopped) return;
        const run = response.data as AnalysisRun;
        if (run.status === 'failed') {
          stop();
          reject(new Error(run.error || 'Analysis failed'));
        } else if (!isRunActive(run.status)) {
          stop();
          resolve(run);
        } else if (pollCount >= MAX_POLLS) {
          stop();
          reject(new Error('Analysis timeout'));
        }
      } catch (error) {
        stop();
        reject(error);
      }
    }, POLL_INTERVAL_MS);

    if (signal) {
      const abort = () => {
        stop();
        reject(new DOMException('Analysis polling aborted', 'AbortError'));
      };
      if (signal.aborted) abort();
      else signal.addEventListener('abort', abort, { once: true });
    }
  });
}

function toOutcome(run: AnalysisRun): AnalysisRunOutcome {
  return {
    id: run.id,
    run,
    analysisData: runToAnalysisData(run),
    partial: run.status === 'partial',
    cancelled: run.status === 'cancelled',
  };
}

/**
 * Guard against an out-of-order completion yanking the selection away from a
 * deliberate user choice: only auto-select the finished run if the user is still
 * on its placeholder, hasn't selected anything, or is already on it.
 */
function shouldSelect(getState: () => any, newId: string): boolean {
  const cur = getState()?.analysis?.selectedAnalysisId;
  return !cur || cur === newId || String(cur).startsWith('analyzing_');
}

function projectIdFrom(getState: () => any, explicit?: string | null): string {
  const projectId = explicit || getState()?.analysis?.projectId;
  if (!projectId) {
    throw new Error('No project selected');
  }
  return projectId;
}

function dedupeHistory(entries: AnalysisHistoryEntry[]): AnalysisHistoryEntry[] {
  const seen = new Set<string>();
  return entries.filter((entry) => {
    if (!entry?.id) return false;
    if (seen.has(entry.id)) return false;
    seen.add(entry.id);
    return true;
  });
}

const MAX_COMMENT_PAGES = 20;
const COMMENT_PAGE_SIZE = 500;

/**
 * The comment texts of a feedback dataset (`GET .../feedback-items?datasetId=`),
 * paged through up to MAX_COMMENT_PAGES * COMMENT_PAGE_SIZE items.
 */
export async function loadDatasetComments(projectId: string, datasetId: string): Promise<string[]> {
  const texts: string[] = [];
  for (let page = 0; page < MAX_COMMENT_PAGES; page++) {
    const response = await apiRequest('get', endpoints.feedback.items(projectId), {
      datasetId,
      limit: COMMENT_PAGE_SIZE,
      offset: page * COMMENT_PAGE_SIZE,
    });
    const data = response.data as Page<FeedbackItem>;
    texts.push(...data.items.map((item) => item.text));
    if (texts.length >= data.total || data.items.length < COMMENT_PAGE_SIZE) break;
  }
  return texts;
}

function runErrorMessage(err: any, fallback: string): string {
  if (err?.response?.status === 401) return 'Authentication required. Please login again.';
  if (err?.response?.status >= 500 && !err?.response?.data?.error?.message) {
    return 'Server error. Please try again later.';
  }
  return getApiErrorMessage(err, fallback);
}

// ============================================================================
// ASYNC THUNKS
// ============================================================================

/**
 * Fetch the project's analysis runs for the sidebar.
 */
export const fetchAnalysisHistory = createAsyncThunk<
  AnalysisHistoryEntry[],
  { projectId: string },
  { rejectValue: string }
>(
  'analysis/fetchHistory',
  async ({ projectId }, { rejectWithValue }) => {
    try {
      const response = await apiRequest('get', endpoints.analysisRuns.list(projectId), { limit: 100 });
      const page = response.data as Page<AnalysisRunSummary>;
      return (page.items ?? []).map(runToHistoryEntry);
    } catch (error: any) {
      return rejectWithValue(getApiErrorMessage(error, 'Failed to fetch history'));
    }
  }
);

// Sentinel rejectWithValue payload for "the id isn't a real backend row" — the
// rejected reducer treats this as a no-op rather than a user-facing failure.
const NON_FETCHABLE_REJECTION = 'No analysis selected';

/**
 * Fetch one analysis run, adapted to AnalysisData.
 */
export const fetchAnalysisById = createAsyncThunk<
  AnalysisData,
  { analysisId: string; projectId?: string },
  { rejectValue: string }
>(
  'analysis/fetchById',
  async ({ analysisId, projectId }, { rejectWithValue, getState }) => {
    try {
      // Placeholder ids are client-only; fetching them is a guaranteed 404.
      if (!isFetchableAnalysisId(analysisId)) {
        return rejectWithValue(NON_FETCHABLE_REJECTION);
      }
      const pid = projectIdFrom(getState, projectId);
      const response = await apiRequest('get', endpoints.analysisRuns.detail(pid, analysisId));
      return runToAnalysisData(response.data as AnalysisRun);
    } catch (error: any) {
      return rejectWithValue(getApiErrorMessage(error, 'Analysis not found'));
    }
  }
);

/**
 * Delete an analysis run, then refetch history to stay in sync.
 */
export const deleteAnalysis = createAsyncThunk<
  { deletedId: string; projectId: string },
  { analysisId: string; projectId: string },
  { rejectValue: string }
>(
  'analysis/delete',
  async ({ analysisId, projectId }, { rejectWithValue, dispatch }) => {
    try {
      await apiRequest('delete', endpoints.analysisRuns.detail(projectId, analysisId));
      dispatch(fetchAnalysisHistory({ projectId }));
      return { deletedId: analysisId, projectId };
    } catch (error: any) {
      return rejectWithValue(getApiErrorMessage(error, 'Failed to delete analysis'));
    }
  }
);

/**
 * Rename an analysis run.
 */
export const renameAnalysis = createAsyncThunk<
  { analysisId: string; newName: string },
  { analysisId: string; newName: string; projectId?: string },
  { rejectValue: string }
>(
  'analysis/rename',
  async ({ analysisId, newName, projectId }, { rejectWithValue, getState }) => {
    try {
      const pid = projectIdFrom(getState, projectId);
      const response = await apiRequest('patch', endpoints.analysisRuns.detail(pid, analysisId), {
        name: newName,
      });
      const run = response.data as AnalysisRunSummary | undefined;
      return { analysisId, newName: run?.name ?? newName };
    } catch (error: any) {
      return rejectWithValue(getApiErrorMessage(error, 'Failed to rename analysis'));
    }
  }
);

// ============================================================================
// SLICE
// ============================================================================

const analysisSlice = createSlice({
  name: 'analysis',
  initialState,
  reducers: {
    // Set project context
    setProjectId: (state, action: PayloadAction<string>) => {
      console.log(`[setProjectId] ${action.payload}`);
      state.projectId = action.payload;
    },

    // Set selected analysis ID
    setSelectedAnalysisId: (state, action: PayloadAction<string | null>) => {
      console.log(`[setSelectedAnalysisId] ${action.payload}`);
      state.selectedAnalysisId = action.payload;

      // A new selection must not inherit the previous selection's error, or a
      // stale "failed to load" sticks to the screen until the next success.
      state.selectedAnalysisError = null;

      // Clear data when deselecting
      if (action.payload === null) {
        state.selectedAnalysisData = null;

        // BACKWARD COMPATIBILITY - also clear old fields
        state.analysisData = null;
        state.deepAnalysis = null;
        state.loadedComments = null;
      }
    },

    // Clear current task
    clearCurrentTask: (state) => {
      console.log(`[clearCurrentTask]`);
      state.currentTaskId = null;
      state.currentTaskStatus = 'idle';
      state.currentTaskError = null;
    },

    // A run was created for the in-flight upload/analyze: track it as current.
    runStartedAction: (state, action: PayloadAction<{ runId: string }>) => {
      state.currentTaskId = action.payload.runId;
      state.currentTaskStatus = 'analyzing';
    },

    // Add placeholder to history (for "Analyzing..." state)
    prependToHistoryAction: (state, action: PayloadAction<AnalysisHistoryEntry>) => {
      console.log(`[prependToHistory] Adding placeholder:`, action.payload.id);
      state.analysisHistory = state.analysisHistory.filter(e => e.id !== action.payload.id);
      state.analysisHistory.unshift(action.payload);
    },

    // Remove from history (cleanup placeholders)
    removeFromHistoryAction: (state, action: PayloadAction<string>) => {
      console.log(`[removeFromHistory] Removing:`, action.payload);
      state.analysisHistory = state.analysisHistory.filter(e => e.id !== action.payload);
    },

    // Resolve an "analyzing" placeholder to a terminal state (cancelled / completed
    // / failed). Used by the hydration sweeper and cancelAnalysisTask: patch the
    // placeholder row, swap its id to the real run id when known, release the
    // selection, and clear the current-task tracking.
    resolveAnalyzingTaskAction: (
      state,
      action: PayloadAction<{ placeholderId?: string; taskId?: string; historyStatus?: string; insightId?: string | null }>
    ) => {
      const { placeholderId, taskId, historyStatus, insightId } = action.payload || {};
      if (placeholderId) {
        const row = state.analysisHistory.find(e => e.id === placeholderId);
        if (row) {
          if (historyStatus) row.status = historyStatus;
          if (insightId) row.id = insightId;
        }
        state.analysisHistory = dedupeHistory(state.analysisHistory);
        if (state.selectedAnalysisId === placeholderId) {
          state.selectedAnalysisId = insightId ?? null;
        }
      }
      if (taskId && state.currentTaskId === taskId) {
        state.currentTaskId = null;
        state.currentTaskStatus = 'idle';
      }
    },

    // Swap a history row (e.g. replace an "analyzing" placeholder with the real
    // completed run). Used by the analyzeComments result handler.
    replaceInHistoryAction: (state, action: PayloadAction<{ oldId: string; entry: AnalysisHistoryEntry }>) => {
      state.analysisHistory = state.analysisHistory.filter(
        e => e.id === action.payload.oldId || e.id !== action.payload.entry.id
      );
      const idx = state.analysisHistory.findIndex(e => e.id === action.payload.oldId);
      if (idx >= 0) {
        state.analysisHistory[idx] = action.payload.entry;
      } else {
        state.analysisHistory.unshift(action.payload.entry);
      }
      state.analysisHistory = dedupeHistory(state.analysisHistory);
    },

    // Attach the run id to a placeholder row (so Cancel can target it).
    setTaskIdForEntryAction: (state, action: PayloadAction<{ tempId: string; taskId: string }>) => {
      const entry = state.analysisHistory.find(e => e.id === action.payload.tempId);
      if (entry) {
        entry.task_id = action.payload.taskId;
      }
    },

    // Reset entire state
    resetAnalysisState: () => {
      console.log(`[reset] Resetting all state`);
      return initialState;
    },

    // Dashboard sets the displayed analysis (already adapted by runToAnalysisData).
    setAnalysisDataAction: (state, action: PayloadAction<AnalysisData | null>) => {
      const data = action.payload;
      state.selectedAnalysisData = data;
      state.analysisData = data;
      // WorkItemsPanel expects { work_items: [...] }, not just the array.
      state.deepAnalysis = data?.work_items?.length ? { work_items: data.work_items } : null;
      // Comments belong to the run's dataset; the Dashboard reloads them.
      state.loadedComments = null;
    },

    // BACKWARD COMPATIBILITY: Dashboard calls setDeepAnalysis for work items
    setDeepAnalysisAction: (state, action: PayloadAction<any>) => {
      console.log(`[setDeepAnalysis] Setting deep analysis`);
      state.deepAnalysis = action.payload;
    },

    // BACKWARD COMPATIBILITY: Dashboard calls setLoadedComments
    setLoadedCommentsAction: (state, action: PayloadAction<string[] | null>) => {
      console.log(`[setLoadedComments] Setting ${action.payload?.length || 0} comments`);
      state.loadedComments = action.payload;
    },

    // Track in-flight work-item (user-story) generation so the UI can show a loader.
    setGeneratingWorkItemsAction: (state, action: PayloadAction<boolean>) => {
      state.isGeneratingWorkItems = action.payload;
    },

    // Clear the currently-displayed analysis WITHOUT touching the history list.
    // Used on project switch / unmount to prevent a flash of the previous
    // project's analysis. Deliberately leaves analysisHistory intact.
    clearAnalysisDataAction: (state) => {
      state.selectedAnalysisData = null;
      state.selectedAnalysisError = null;
      state.analysisData = null;
      state.deepAnalysis = null;
      state.loadedComments = null;
    },

    // Clear all analysis error state (e.g. when dismissing an error banner or
    // before starting a new run).
    clearErrorAction: (state) => {
      state.selectedAnalysisError = null;
      state.historyError = null;
      state.currentTaskError = null;
    },
  },

  extraReducers: (builder) => {
    // ========================================
    // fetchAnalysisHistory
    // ========================================
    builder.addCase(fetchAnalysisHistory.pending, (state) => {
      state.historyLoading = true;
      state.historyError = null;
    });

    builder.addCase(fetchAnalysisHistory.fulfilled, (state, action) => {
      state.historyLoading = false;
      state.analysisHistory = dedupeHistory(action.payload);
      console.log(`[fetchHistory.fulfilled] Loaded ${action.payload.length} items`);
    });

    builder.addCase(fetchAnalysisHistory.rejected, (state, action) => {
      state.historyLoading = false;
      state.historyError = action.payload || 'Failed to load history';
      console.error(`[fetchHistory.rejected]`, action.payload);
    });

    // ========================================
    // fetchAnalysisById
    // ========================================
    builder.addCase(fetchAnalysisById.pending, (state) => {
      state.selectedAnalysisLoading = true;
      state.selectedAnalysisError = null;
    });

    builder.addCase(fetchAnalysisById.fulfilled, (state, action) => {
      state.selectedAnalysisLoading = false;

      state.selectedAnalysisData = action.payload;
      state.analysisData = action.payload;
    });

    builder.addCase(fetchAnalysisById.rejected, (state, action) => {
      state.selectedAnalysisLoading = false;
      // A non-fetchable placeholder id isn't a real failure — clear, don't surface
      // a spurious "failed to load" (this is the bug this PR removes, kept fixed
      // in one place rather than relying on every caller to pre-guard).
      if (action.payload === NON_FETCHABLE_REJECTION) {
        state.selectedAnalysisError = null;
        return;
      }
      state.selectedAnalysisError = action.payload || 'Failed to load analysis';
      console.error(`[fetchById.rejected]`, action.payload);
    });

    // ========================================
    // deleteAnalysis
    // ========================================
    builder.addCase(deleteAnalysis.fulfilled, (state, action) => {
      const { deletedId } = action.payload;

      // If we deleted the currently selected item, clear it
      if (state.selectedAnalysisId === deletedId) {
        state.selectedAnalysisId = null;
        state.selectedAnalysisData = null;

        // BACKWARD COMPATIBILITY - also clear old fields
        state.analysisData = null;
        state.deepAnalysis = null;
        state.loadedComments = null;
      }

      console.log(`[delete.fulfilled] Deleted ${deletedId}`);
    });

    // ========================================
    // renameAnalysis
    // ========================================
    builder.addCase(renameAnalysis.fulfilled, (state, action) => {
      const { analysisId, newName } = action.payload;

      // Update in history
      const entry = state.analysisHistory.find(e => e.id === analysisId);
      if (entry) {
        entry.name = newName;
      }

      console.log(`[rename.fulfilled] Renamed ${analysisId}`);
    });

    // ========================================
    // ingestFile (upload + analyze flow)
    // ========================================
    builder.addCase(ingestFile.pending, (state) => {
      state.currentTaskStatus = 'uploading';
      state.currentTaskError = null;
      console.log(`[ingestFile.pending] Starting upload...`);
    });

    builder.addCase(ingestFile.fulfilled, (state) => {
      state.currentTaskStatus = 'completed';
      state.currentTaskId = null;
    });

    builder.addCase(ingestFile.rejected, (state, action) => {
      state.currentTaskStatus = 'failed';
      state.currentTaskError = action.payload || 'Upload failed';
      console.error(`[ingestFile.rejected]`, action.payload);
    });
  },
});

// ============================================================================
// EXPORTS
// ============================================================================

export const {
  setProjectId,
  setSelectedAnalysisId,
  clearCurrentTask,
  runStartedAction,
  prependToHistoryAction,
  removeFromHistoryAction,
  resolveAnalyzingTaskAction,
  replaceInHistoryAction,
  setTaskIdForEntryAction,
  resetAnalysisState,
  setAnalysisDataAction,
  setDeepAnalysisAction,
  setLoadedCommentsAction,
  setGeneratingWorkItemsAction,
  clearAnalysisDataAction,
  clearErrorAction,
} = analysisSlice.actions;

export default analysisSlice.reducer;

// ============================================================================
// SELECTORS
// ============================================================================

export const selectAnalysisHistory = (state: RootState) => state.analysis.analysisHistory;
export const selectHistoryLoading = (state: RootState) => state.analysis.historyLoading;
export const selectSelectedAnalysisId = (state: RootState) => state.analysis.selectedAnalysisId;
export const selectSelectedAnalysisData = (state: RootState) => state.analysis.selectedAnalysisData;
export const selectSelectedAnalysisLoading = (state: RootState) => state.analysis.selectedAnalysisLoading;
export const selectCurrentTaskStatus = (state: RootState) => state.analysis.currentTaskStatus;

// ============================================================================
// COMPATIBILITY ALIASES
// ============================================================================

// Aliases mapping legacy action names to the current actions.
export const prependToHistory = prependToHistoryAction;
export const removeFromHistory = removeFromHistoryAction;
export const setAnalysisData = setAnalysisDataAction;
export const setDeepAnalysis = setDeepAnalysisAction;
export const setLoadedComments = setLoadedCommentsAction;

// Resolve a stale "analyzing" placeholder to its terminal state.
export const resolveAnalyzingTask = resolveAnalyzingTaskAction;

// Placeholder row management.
export const setTaskIdForEntry = setTaskIdForEntryAction;
export const replaceInHistory = replaceInHistoryAction;

// Clears the displayed analysis (not the history). See clearAnalysisDataAction.
// The optional arg is ignored; kept for call-site compat.
export const clearAnalysisData = (_params?: any) => clearAnalysisDataAction();
// Clears analysis error state. See clearErrorAction.
export const clearError = (_params?: any) => clearErrorAction();

/**
 * Start an analysis run on a stored dataset, then poll it until it finishes.
 * When `placeholderId` is given, the placeholder history row gets the run id
 * as soon as the run exists, so it can be cancelled while it runs.
 */
async function startRunAndWait(
  args: { projectId: string; datasetId: string; name?: string; placeholderId?: string },
  dispatch: any,
  signal?: AbortSignal,
): Promise<AnalysisRun> {
  const body: Record<string, unknown> = { datasetId: args.datasetId };
  if (args.name) body.name = args.name;
  const response = await apiRequest('post', endpoints.analysisRuns.create(args.projectId), body);
  const started = response.data as AnalysisRun;
  dispatch(runStartedAction({ runId: started.id }));
  if (args.placeholderId) {
    dispatch(setTaskIdForEntryAction({ tempId: args.placeholderId, taskId: started.id }));
  }
  return waitForRun(args.projectId, started.id, signal);
}

/** After a run finished: refresh the sidebar and select the run if appropriate. */
async function refreshAndSelect(run: AnalysisRun, dispatch: any, getState: () => any): Promise<void> {
  await dispatch(fetchAnalysisHistory({ projectId: run.projectId })).unwrap();
  if (shouldSelect(getState, run.id)) {
    dispatch(setSelectedAnalysisId(run.id));
  }
}

/**
 * Re-attach to a run that is still queued/running on cold mount (the
 * hydration sweeper dispatches this). Polls to completion and refreshes history.
 */
export const resumeInFlightTask = createAsyncThunk<
  AnalysisRunOutcome,
  { taskId: string; projectId?: string },
  { rejectValue: string }
>('analysis/resumeInFlightTask', async ({ taskId, projectId }, { dispatch, rejectWithValue, getState, signal }) => {
  try {
    const pid = projectIdFrom(getState, projectId);
    const run = await waitForRun(pid, taskId, signal);
    await refreshAndSelect(run, dispatch, getState);
    return toOutcome(run);
  } catch (err: any) {
    return rejectWithValue(getApiErrorMessage(err, 'Failed to resume analysis.'));
  }
});

/**
 * Start an analysis run on an existing dataset (e.g. one synced from Slack)
 * and wait for it to finish.
 */
export const startAnalysisRun = createAsyncThunk<
  AnalysisRunOutcome,
  { projectId: string; datasetId: string; name?: string; placeholderId?: string },
  { rejectValue: string }
>('analysis/startAnalysisRun', async (args, { dispatch, rejectWithValue, getState, signal }) => {
  try {
    const run = await startRunAndWait(args, dispatch, signal);
    await refreshAndSelect(run, dispatch, getState);
    return toOutcome(run);
  } catch (err: any) {
    return rejectWithValue(runErrorMessage(err, 'Analysis failed. Please try again.'));
  }
});

/**
 * Upload a feedback file (stored as a dataset), start an analysis run on it
 * and wait for the run to finish.
 */
export const ingestFile = createAsyncThunk<
  AnalysisRunOutcome,
  { file: File; projectId?: string; placeholderId?: string },
  { rejectValue: string }
>('analysis/ingestFile', async ({ file, projectId, placeholderId }, { dispatch, rejectWithValue, getState, signal }) => {
  try {
    const pid = projectIdFrom(getState, projectId);
    const form = new FormData();
    form.append('file', file);

    const upload = await apiRequest('post', endpoints.feedback.uploads(pid), form, true, true);
    const dataset = upload.data as FeedbackDataset;

    const run = await startRunAndWait({ projectId: pid, datasetId: dataset.id, placeholderId }, dispatch, signal);
    await refreshAndSelect(run, dispatch, getState);
    return toOutcome(run);
  } catch (err: any) {
    return rejectWithValue(runErrorMessage(err, 'File ingestion failed. Please try again.'));
  }
});

/**
 * Retry a failed, partial or cancelled run in place: only the comments
 * without a result are classified again. Polls the same run to completion.
 */
export const retriggerAnalysis = createAsyncThunk<
  AnalysisRunOutcome,
  { analysisId: string; projectId?: string },
  { rejectValue: string }
>('analysis/retrigger', async ({ analysisId, projectId }, { dispatch, rejectWithValue, getState, signal }) => {
  try {
    const pid = projectIdFrom(getState, projectId);
    await apiRequest('post', endpoints.analysisRuns.retry(pid, analysisId));
    // Show the run as in progress while it is retried.
    dispatch(fetchAnalysisHistory({ projectId: pid }));
    const run = await waitForRun(pid, analysisId, signal);
    await refreshAndSelect(run, dispatch, getState);
    return toOutcome(run);
  } catch (err: any) {
    if (err?.response?.status === 404) return rejectWithValue('Analysis not found.');
    return rejectWithValue(getApiErrorMessage(err, 'Re-run failed. Please try again.'));
  }
});

/**
 * Analyze comments that are not in a stored file: save them as a dataset,
 * start a run on it and wait for it to finish.
 */
export const analyzeComments = createAsyncThunk<
  AnalysisRunOutcome,
  { comments: string[]; projectId?: string; fileName?: string; placeholderId?: string },
  { rejectValue: string }
>('analysis/analyzeComments', async (data, { dispatch, rejectWithValue, getState, signal }) => {
  try {
    const pid = projectIdFrom(getState, data.projectId);
    const datasetResponse = await apiRequest('post', endpoints.feedback.datasets(pid), {
      name: data.fileName || `Pasted feedback ${new Date().toISOString().slice(0, 16).replace('T', ' ')}`,
      items: data.comments.map((text) => ({ text })),
    });
    const dataset = datasetResponse.data as FeedbackDataset;

    const run = await startRunAndWait(
      { projectId: pid, datasetId: dataset.id, placeholderId: data.placeholderId },
      dispatch,
      signal,
    );
    await refreshAndSelect(run, dispatch, getState);
    return toOutcome(run);
  } catch (err: any) {
    return rejectWithValue(runErrorMessage(err, 'Sentiment analysis failed. Please try again.'));
  }
});

/**
 * Generate work items / user stories from an analysis (the "Generate" button).
 * `platform` is the work-item provider (azure/jira/asana/linear).
 */
// TODO(work_items v1): legacy endpoint and payload; migrate with the work_items slice.
export const generateUserStories = createAsyncThunk<
  any,
  { analysisData: any; comments: string[]; platform: string; processTemplate?: string; projectId?: string; projectMetadata?: any },
  { rejectValue: string }
>('analysis/generateUserStories', async (data, { rejectWithValue, dispatch }) => {
  dispatch(setGeneratingWorkItemsAction(true));
  try {
    const payload: any = {
      analysis_data: data.analysisData,
      comments: data.comments,
      platform: data.platform,
      process_template: data.processTemplate || 'Agile',
    };
    if (data.projectId) payload.project_id = data.projectId;
    if (data.projectMetadata) payload.project_metadata = data.projectMetadata;

    // LLM generation can be slow — 3-minute timeout.
    const response = await apiRequest(
      'post', endpoints.legacyWorkItems.generate(), payload, true, false, { timeout: 180000 }
    );
    const innerData = response.data?.data || response.data;
    return innerData?.user_stories?.[0] || innerData;
  } catch (err: any) {
    const status = err.response?.status;
    const body = err.response?.data;
    const apiDetail = typeof body?.detail === 'string' ? body.detail : body?.data?.detail;
    let errorMessage = 'Work item generation failed. Please try again.';
    if (err.code === 'ECONNABORTED' || err.message?.includes('timeout')) {
      errorMessage = 'Work item generation is taking longer than expected. Please try again or reduce the number of comments.';
    } else if (status === 401) errorMessage = apiDetail || 'Authentication required. Please login again.';
    else if (status === 400) errorMessage = body?.error || apiDetail || 'Invalid input data.';
    else if (status === 429) errorMessage = apiDetail || 'Quota exceeded.';
    else if (status === 503) errorMessage = apiDetail || 'Service unavailable. Please try again later.';
    else if (status && status >= 500) errorMessage = apiDetail || 'Server error. Please try again later.';
    else if (err.message) errorMessage = err.message;
    return rejectWithValue(errorMessage);
  } finally {
    dispatch(setGeneratingWorkItemsAction(false));
  }
});

/**
 * Submit/push generated work items to the external tracker.
 */
// TODO(work_items v1): legacy endpoint and payload; migrate with the work_items slice.
export const submitUserStories = createAsyncThunk<
  any,
  { userId: string; projectId: string; userStories: any[]; platform: string; processTemplate?: string; time?: string },
  { rejectValue: string }
>('analysis/submitUserStories', async (data, { rejectWithValue }) => {
  try {
    const payload = {
      user_id: data.userId,
      project_id: data.projectId,
      user_stories: data.userStories,
      platform: data.platform,
      process_template: data.processTemplate || 'Agile',
      time: data.time || new Date().toISOString(),
    };
    const response = await apiRequest('post', endpoints.legacyWorkItems.submit(), payload, true, false);
    return response.data;
  } catch (err: any) {
    let errorMessage = 'Work item submission failed. Please try again.';
    if (err.response?.status === 401) errorMessage = 'Authentication required. Please login again.';
    else if (err.response?.status === 400) errorMessage = err.response?.data?.error || err.response?.data?.detail || 'Invalid input data.';
    else if (err.response?.status === 404) errorMessage = 'Project not found. Please check your project configuration.';
    else if (err.response?.status >= 500) errorMessage = 'Server error. Please try again later.';
    else if (err.message) errorMessage = err.message;
    return rejectWithValue(errorMessage);
  }
});

/**
 * Cancel a running analysis run, then mark its placeholder row cancelled and
 * release the selection. `tempId` is the history row id; `taskId` the run id.
 */
export const cancelAnalysisTask = createAsyncThunk<
  { taskId: string; tempId: string },
  { taskId: string; tempId: string; projectId?: string },
  { rejectValue: string }
>('analysis/cancelAnalysisTask', async ({ taskId, tempId, projectId }, { dispatch, rejectWithValue, getState }) => {
  try {
    const pid = projectIdFrom(getState, projectId);
    await apiRequest('post', endpoints.analysisRuns.cancel(pid, taskId));
    dispatch(resolveAnalyzingTaskAction({ placeholderId: tempId, taskId, historyStatus: 'cancelled' }));
    return { taskId, tempId };
  } catch (err: any) {
    return rejectWithValue(getApiErrorMessage(err, 'Failed to cancel analysis.'));
  }
});

// Wraps deleteAnalysis({ analysisId, projectId }) with a single-id signature.
export const deleteAnalysisRun = createAsyncThunk<
  { deletedId: string; projectId: string },
  string,
  { rejectValue: string; state: RootState }
>(
  'analysis/deleteAnalysisRun',
  async (analysisId, { rejectWithValue, dispatch, getState }) => {
    try {
      const state = getState();
      const projectId = state.analysis.projectId;

      if (!projectId) {
        throw new Error('No project ID available');
      }

      // Call the new delete function
      const result = await dispatch(deleteAnalysis({ analysisId, projectId })).unwrap();
      return result;
    } catch (error: any) {
      return rejectWithValue(error.message || 'Failed to delete analysis');
    }
  }
);

// Alias for rename (same signature).
export const renameAnalysisRun = renameAnalysis;

// Real selectors for UI state
export const selectIsProjectAnalyzing = (state: { analysis: AnalysisState }, _projectId?: string | null) => {
  // Check if currently uploading or analyzing
  const taskStatus = state.analysis.currentTaskStatus;
  if (taskStatus === 'uploading' || taskStatus === 'analyzing') {
    return true;
  }

  // Check if there are any "analyzing_" placeholders in history
  const hasAnalyzingPlaceholder = state.analysis.analysisHistory.some(
    entry => entry.id.startsWith('analyzing_') || entry.status === 'analyzing'
  );

  return hasAnalyzingPlaceholder;
};

export const selectIsViewingActiveAnalysis = (state: { analysis: AnalysisState }) => {
  const selectedId = state.analysis.selectedAnalysisId;
  if (!selectedId) return false;

  // Check if selected item is an analyzing placeholder
  return selectedId.startsWith('analyzing_');
};

export const selectAnalysisDisplayStatus = (state: { analysis: AnalysisState }, analysisId: string | null) => {
  if (!analysisId) return '';

  const taskStatus = state.analysis.currentTaskStatus;

  if (taskStatus === 'uploading') return 'Uploading file...';
  if (taskStatus === 'analyzing') return 'Analyzing feedback...';

  return 'Processing...';
};

// Map the flat task status to the lifecycle enum. The granular backend phases
// (queued/synthesizing/generating_workitems) are not tracked, so this is a
// coarse mapping: it drives the progress UI while an analysis is active.
export const selectAnalysisLifecycleState = (
  state: { analysis: AnalysisState },
  analysisId: string | null,
): AnalysisLifecycleState => {
  if (!analysisId) return AnalysisLifecycleState.IDLE;
  const taskStatus = state.analysis.currentTaskStatus;
  switch (taskStatus) {
    case 'uploading':
      return AnalysisLifecycleState.INGESTING;
    case 'analyzing':
      return AnalysisLifecycleState.ANALYZING;
    case 'failed':
      return AnalysisLifecycleState.FAILED;
    case 'completed':
      return AnalysisLifecycleState.COMPLETED;
    default:
      return AnalysisLifecycleState.IDLE;
  }
};

export const selectIsGeneratingWorkItems = (state?: { analysis: AnalysisState }) =>
  Boolean(state?.analysis?.isGeneratingWorkItems);
