/**
 * Single source of truth for the placeholder ID convention used to mark
 * an in-flight analysis in Redux state.
 *
 * Convention: when an upload is dispatched, frontend creates an
 * AnalysisHistoryEntry with id = `analyzing_<suffix>` and uses that same
 * string as the placeholder for state.selectedAnalysisId. When the analysis
 * run reaches a terminal state, both are swapped to the real run id.
 */
export const ANALYZING_PREFIX = 'analyzing_';

export function makeAnalyzingId(taskId: string): string {
  return `${ANALYZING_PREFIX}${taskId}`;
}

export function isAnalyzingPlaceholder(id: string | null | undefined): boolean {
  return typeof id === 'string' && id.startsWith(ANALYZING_PREFIX);
}

export function extractTaskIdFromPlaceholder(id: string | null | undefined): string | null {
  if (!isAnalyzingPlaceholder(id)) return null;
  return (id as string).slice(ANALYZING_PREFIX.length);
}

/**
 * Client-only synthetic id of the form `analysis_<Date.now()>`. It is never a
 * backend run, so it must never be fetched. Match ONLY the digit-suffixed
 * timestamp form so that no real id is misclassified.
 */
const SYNTHETIC_ID_RE = /^analysis_\d+$/;

export function isSyntheticAnalysisId(id: string | null | undefined): boolean {
  return typeof id === 'string' && SYNTHETIC_ID_RE.test(id);
}

/**
 * True only for ids that correspond to a real backend analysis row and can be
 * fetched from the server. Excludes both the in-flight `analyzing_<task_id>`
 * placeholder and the synthetic `analysis_<ts>` fallback — fetching either can
 * only ever 404.
 */
export function isFetchableAnalysisId(id: string | null | undefined): id is string {
  return (
    typeof id === 'string' &&
    id.trim().length > 0 &&
    !isAnalyzingPlaceholder(id) &&
    !isSyntheticAnalysisId(id)
  );
}

/** Status values used on AnalysisHistoryEntry.status. */
export const HISTORY_STATUS = {
  ANALYZING: 'analyzing',
  COMPLETED: 'completed',
  CANCELLED: 'cancelled',
  FAILED: 'failed',
} as const;
export type HistoryStatus = (typeof HISTORY_STATUS)[keyof typeof HISTORY_STATUS];

// ============================================================================
// STATE MACHINE TYPE DEFINITION
// ============================================================================

/**
 * Analysis Lifecycle State Machine
 *
 * Single source of truth for all analysis lifecycle states.
 */

export enum AnalysisLifecycleState {
  /** No analysis running, viewing historical results */
  IDLE = 'idle',

  /** Task submitted to backend, waiting for processing to start */
  QUEUED = 'queued',

  /** Backend is reading/parsing uploaded file */
  INGESTING = 'ingesting',

  /** Running sentiment analysis & feature extraction on feedback */
  ANALYZING = 'analyzing',

  /** GPT generating narrative insights from analysis results */
  SYNTHESIZING = 'synthesizing',

  /** Creating actionable work items from insights */
  GENERATING_WORKITEMS = 'generating_workitems',

  /** Analysis pipeline complete, showing final results */
  COMPLETED = 'completed',

  /** Task was cancelled by user or system */
  CANCELLED = 'cancelled',

  /** Error occurred during any pipeline stage */
  FAILED = 'failed',
}

/**
 * Per-run tracking structure. Keyed by analysis ID (either placeholder
 * `analyzing_<suffix>` for in-flight or the run id for completed).
 */
export interface AnalysisTaskState {
  /** Current lifecycle state */
  state: AnalysisLifecycleState;

  /** Project this analysis belongs to */
  projectId: string;

  /** Analysis run id being polled */
  taskId: string | null;

  /** Real run id once known (null while in-flight) */
  insightId: string | null;

  /** Timestamp when this task entered current state */
  stateEnteredAt: number;

  /** Error message if state is FAILED */
  error: string | null;

  /** AbortController for work items generation (if GENERATING_WORKITEMS) */
  workItemsAbortController: AbortController | null;

  /** Metadata for history sidebar (updated as task progresses) */
  metadata: {
    fileName?: string;
    commentsCount: number;
    positivePct: number;
    analysisDate: string;
    name?: string | null;
  };
}
