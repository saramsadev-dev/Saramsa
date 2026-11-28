import { apiRequest } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import { projectHref } from '@/lib/projectRoutes';
import type { AnalysisRunStatus } from '@/types/api';

/** Fired on `window` when an analysis run was started, so the navbar's analyses menu refreshes. */
export const ANALYSIS_STARTED_EVENT = 'analysis-started';

export function notifyAnalysisStarted(): void {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(ANALYSIS_STARTED_EVENT));
}

/**
 * Fired on `window` by the analyses menu when runs it saw running have ended (`detail.runIds`),
 * so an open project page refreshes its run list (covers runs it didn't start, e.g. Slack).
 */
export const ANALYSIS_FINISHED_EVENT = 'analysis-finished';

export function notifyAnalysesFinished(runIds: string[]): void {
  if (typeof window !== 'undefined' && runIds.length > 0) {
    window.dispatchEvent(new CustomEvent(ANALYSIS_FINISHED_EVENT, { detail: { runIds } }));
  }
}

export type RunActivity = {
  runId: string;
  projectId: string;
  projectName: string;
  displayNumber: number;
  name: string;
  status: AnalysisRunStatus;
  commentCount: number;
  startedAt: string;
  completedAt: string | null;
};

export type AnalysisActivity = { running: RunActivity[]; recent: RunActivity[] };

/** The workspace's queued/running runs and the last 3 that ended. */
export async function getAnalysisActivity(): Promise<AnalysisActivity> {
  const response = await apiRequest('get', endpoints.analysisRuns.recent());
  return response.data as AnalysisActivity;
}

/** The project page with the run selected. */
export function runHref(run: Pick<RunActivity, 'projectId' | 'runId'>): string {
  return projectHref(run.projectId, { analysisId: run.runId });
}

export type FinishedNotice = {
  /** E.g. "Analysis finished", "3 analyses finished", "2 analyses finished, 1 stopped early". */
  text: string;
  /** Shown after the text ("…: Demo Checkout") when the notice names one project. */
  project: string | null;
  /** Set when the notice is about one run: "View" opens it; otherwise "View" opens the menu. */
  run: RunActivity | null;
};

const plural = (n: number) => (n === 1 ? 'analysis' : 'analyses');

/**
 * What to tell the user about runs that were running at the last poll and no longer are.
 * Runs the user cancelled are left out; a run missing from `recent` (more than 3 ended at
 * once) counts as finished. Null when there is nothing to say.
 */
export function finishedNotice(previouslyRunning: Set<string>, now: AnalysisActivity): FinishedNotice | null {
  const stillRunning = new Set(now.running.map((r) => r.runId));
  const byId = new Map(now.recent.map((r) => [r.runId, r]));
  const finished: (RunActivity | null)[] = [];
  const stopped: RunActivity[] = [];
  for (const id of Array.from(previouslyRunning)) {
    if (stillRunning.has(id)) continue;
    const run = byId.get(id) ?? null;
    if (run?.status === 'cancelled') continue;
    if (run?.status === 'failed') stopped.push(run);
    else finished.push(run);
  }
  const total = finished.length + stopped.length;
  if (total === 0) return null;

  if (total === 1) {
    const run = stopped[0] ?? finished[0];
    const text = stopped.length ? 'Analysis stopped early' : 'Analysis finished';
    return { text, project: run?.projectName ?? null, run };
  }
  const parts: string[] = [];
  if (finished.length) parts.push(`${finished.length} ${plural(finished.length)} finished`);
  if (stopped.length) parts.push(`${stopped.length}${finished.length ? '' : ` ${plural(stopped.length)}`} stopped early`);
  return { text: parts.join(', '), project: stopped.length === 1 ? stopped[0].projectName : null, run: null };
}

/** "1 min", "12 min", "1 h 5 min" since `iso`. */
export function elapsed(iso: string, now: number): string {
  const minutes = Math.max(0, Math.floor((now - new Date(iso).getTime()) / 60_000));
  if (minutes < 1) return 'under 1 min';
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

/** "Just now", "5 min ago", "2 h ago", "Yesterday", "3 days ago", then a date. */
export function ago(iso: string, now: number): string {
  const minutes = Math.floor((now - new Date(iso).getTime()) / 60_000);
  if (minutes < 1) return 'Just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.floor(hours / 24);
  if (days === 1) return 'Yesterday';
  if (days < 30) return `${days} days ago`;
  // No timeZone option: shown in the browser's local time zone.
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}
