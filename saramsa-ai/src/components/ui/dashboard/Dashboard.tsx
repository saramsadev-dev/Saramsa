'use client';

import { useEffect, useState, useMemo, useRef, useCallback } from 'react';
import Link from 'next/link';
import { AnimatePresence } from 'framer-motion';
import { useDispatch, useSelector } from 'react-redux';
import type { AppDispatch, RootState } from '@/store/store';
import {
  ingestFile,
  generateUserStories,
  fetchAnalysisHistory,
  fetchAnalysisById,
  setAnalysisData,
  setLoadedComments,
  clearError,
  setSelectedAnalysisId,
  setProjectId,
  prependToHistory,
  replaceInHistory,
  removeFromHistory,
  renameAnalysisRun,
  deleteAnalysisRun,
  cancelAnalysisTask,
  retriggerAnalysis,
  resolveAnalyzingTask,
  resumeInFlightTask,
  loadDatasetComments,
  isRunActive,
  runHistoryStatus,
  runToHistoryEntry,
  selectAnalysisDisplayStatus,
  selectIsProjectAnalyzing,
  selectIsViewingActiveAnalysis,
  selectIsGeneratingWorkItems,
} from '../../../store/features/analysis/analysisSlice';
import type { AnalysisRunOutcome } from '../../../store/features/analysis/analysisSlice';
import {
  HISTORY_STATUS,
  isAnalyzingPlaceholder,
  isFetchableAnalysisId,
  makeAnalyzingId,
} from '@/lib/analysisConstants';
import { fetchIntegrationAccounts } from '../../../store/features/integrations/integrationsSlice';
import {
  clearCurrentProjectUserStories,
  fetchRunWorkItems,
} from '../../../store/features/userStories/userStoriesSlice';
import type { FeatureSentiment } from '@/types/analysis';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import { encryptProjectId } from '@/lib/encryption';
import { getProviderLabel, type WorkProvider } from '@/lib/providers';
import type { AnalysisRunSummary, Page } from '@/types/api';
import { toast } from 'sonner';
import { TRACKERS, isTracker } from '@/components/projects/trackers';
import { AnalysisRunList } from './AnalysisRunList';
import { runDisplayName } from './AnalysisRunItem';
import { ProjectOverview, card } from './ProjectOverview';
import { FeaturePanel } from './FeaturePanel';
import { NewAnalysisPanel } from './NewAnalysisPanel';
import { WorkItemsPanel } from './WorkItemsPanel';
import { useSlackFeedback } from './useSlackFeedback';

interface DashboardProps {
  initialProjectId: string;
  initialSelectedAnalysisId?: string | null;
}

type Tab = 'overview' | 'work' | 'new';

const MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024; // 10MB

function validateSelectedFile(file: File): { isValid: boolean; error?: string } {
  const name = file.name.toLowerCase();
  const isSupported = ['.csv', '.xlsx', '.json', '.pdf', '.txt', '.docx'].some((ext) => name.endsWith(ext));
  if (!isSupported) {
    return { isValid: false, error: 'Please upload a CSV, XLSX, JSON, PDF, TXT, or DOCX file.' };
  }
  if (file.size <= 0) {
    return { isValid: false, error: 'Selected file is empty.' };
  }
  if (file.size > MAX_UPLOAD_SIZE_BYTES) {
    return { isValid: false, error: 'File is too large. Max size is 10MB.' };
  }
  return { isValid: true };
}

function timeAgo(iso: string | null | undefined): string {
  if (!iso) return '';
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (!Number.isFinite(minutes)) return '';
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days} ${days === 1 ? 'day' : 'days'} ago`;
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

const secondaryButton =
  'h-9 rounded-lg px-4 text-sm text-zinc-700 ring-1 ring-zinc-300 transition hover:bg-zinc-50 disabled:opacity-60 dark:text-zinc-200 dark:ring-zinc-700 dark:hover:bg-zinc-900';

export function DashboardComponent({ initialProjectId, initialSelectedAnalysisId }: DashboardProps) {
  const dispatch = useDispatch<AppDispatch>();
  const projectId = initialProjectId;

  const [tab, setTab] = useState<Tab>('overview');
  const [topFile, setTopFile] = useState<File | null>(null);
  const [topError, setTopError] = useState<string | null>(null);
  const [isSwitchingAnalysis, setIsSwitchingAnalysis] = useState(false);
  const [historyReady, setHistoryReady] = useState(false);
  const [openFeature, setOpenFeature] = useState<FeatureSentiment | null>(null);
  const [retrying, setRetrying] = useState(false);

  const {
    analysisData,
    selectedAnalysisLoading: fetchingAnalysisById,
    selectedAnalysisError: error,
    loadedComments,
    historyLoading,
    selectedAnalysisId,
    analysisHistory,
  } = useSelector((state: RootState) => state.analysis);

  const isProjectAnalyzing = useSelector((state: RootState) => selectIsProjectAnalyzing(state, projectId));
  const isViewingActiveAnalysis = useSelector((state: RootState) => selectIsViewingActiveAnalysis(state));
  const displayStatus = useSelector((state: RootState) => selectAnalysisDisplayStatus(state, selectedAnalysisId));
  const isGeneratingWorkItems = useSelector((state: RootState) => selectIsGeneratingWorkItems(state));
  const { projects } = useSelector((state: RootState) => state.projects);
  const { accounts: integrationAccounts } = useSelector((state: RootState) => state.integrations);
  const {
    workItems: runWorkItems,
    story: runUserStory,
    loading: userStoriesLoading,
    error: workItemsError,
  } = useSelector((state: RootState) => state.userStories);

  const project = useMemo(() => projects.find((p) => p.id === projectId) ?? null, [projects, projectId]);
  const slackAccount = useMemo(() => integrationAccounts.find((a) => a.provider === 'slack') ?? null, [integrationAccounts]);
  const link = project?.externalLinks?.[0] ?? null;
  const selectedPlatform = (link?.provider as WorkProvider | undefined) ?? null;
  const trackerName = link
    ? isTracker(link.provider)
      ? TRACKERS[link.provider].name
      : getProviderLabel(link.provider as WorkProvider)
    : null;
  const encryptedId = useMemo(() => encryptProjectId(projectId), [projectId]);
  const settingsHref = `/projects/${encryptedId}/settings/`;

  // The in-flight AbortController for the analysis-switch fetch, so an
  // abandoned fetch can't overwrite the new selection's data.
  const analysisFetchAbortRef = useRef<AbortController | null>(null);
  useEffect(() => {
    return () => {
      analysisFetchAbortRef.current?.abort();
      analysisFetchAbortRef.current = null;
    };
  }, []);

  useEffect(() => {
    dispatch(fetchIntegrationAccounts());
  }, [dispatch]);

  // Hydration sweeper: reconcile in-flight task state against the live run list
  // on mount, once.
  // A) A persisted `analyzing_*` placeholder whose run is now terminal or gone
  //    is resolved so the loading state releases.
  // B) With no placeholder but a queued/running run on the server (a refresh
  //    wiped the non-persisted analysis slice), the placeholder is re-seeded and
  //    polled so the running analysis reappears.
  const hydrationSweptRef = useRef(false);
  useEffect(() => {
    if (hydrationSweptRef.current || !projectId) return;
    hydrationSweptRef.current = true;

    const placeholderRunId = isAnalyzingPlaceholder(selectedAnalysisId)
      ? analysisHistory.find((e) => e.id === selectedAnalysisId)?.task_id ?? null
      : null;

    (async () => {
      try {
        const resp = await apiRequest('get', endpoints.analysisRuns.list(projectId), { limit: 20 });
        const runs: AnalysisRunSummary[] = (resp.data as Page<AnalysisRunSummary>)?.items ?? [];

        if (placeholderRunId) {
          const match = runs.find((r) => r.id === placeholderRunId);
          if (!match || !isRunActive(match.status)) {
            dispatch(resolveAnalyzingTask({
              taskId: placeholderRunId,
              placeholderId: selectedAnalysisId as string,
              historyStatus: match ? runHistoryStatus(match.status) : HISTORY_STATUS.FAILED,
              insightId: match?.id ?? null,
            }));
          }
        }

        const liveRun = runs
          .filter((r) => isRunActive(r.status))
          .sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)))[0];

        if (liveRun && liveRun.id !== placeholderRunId) {
          const tempId = makeAnalyzingId(liveRun.id);
          dispatch(prependToHistory({ ...runToHistoryEntry(liveRun), id: tempId }));
          dispatch(setSelectedAnalysisId(tempId));
          dispatch(resumeInFlightTask({ taskId: liveRun.id, projectId }));
        }
      } catch {
        // If the runs list is unreachable, leave state alone; the next poll reconciles.
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, dispatch]);

  const initialSelectionAppliedRef = useRef<string | null>(null);
  useEffect(() => {
    if (!initialSelectedAnalysisId) return;
    if (initialSelectionAppliedRef.current === initialSelectedAnalysisId) return;
    dispatch(setSelectedAnalysisId(initialSelectedAnalysisId));
    initialSelectionAppliedRef.current = initialSelectedAnalysisId;
  }, [dispatch, initialSelectedAnalysisId]);

  // Load the project's analysis history.
  useEffect(() => {
    if (!projectId) return;
    setHistoryReady(false);
    dispatch(setProjectId(projectId));
    dispatch(fetchAnalysisHistory({ projectId })).finally(() => setHistoryReady(true));
  }, [projectId, dispatch]);

  // Show the newest analysis when nothing is selected; with none, open "New analysis".
  useEffect(() => {
    if (!historyReady || selectedAnalysisId || tab === 'new') return;
    if (analysisHistory.length > 0) dispatch(setSelectedAnalysisId(analysisHistory[0].id));
    else setTab('new');
  }, [historyReady, selectedAnalysisId, analysisHistory, tab, dispatch]);

  // Whenever the selected analysis changes, drop the previous run's work items
  // so they never render under a different selected analysis.
  const prevSelectedAnalysisRef = useRef<string | null>(null);
  useEffect(() => {
    const prev = prevSelectedAnalysisRef.current;
    if (prev && prev !== selectedAnalysisId) {
      dispatch(clearCurrentProjectUserStories());
      setOpenFeature(null);
    }
    prevSelectedAnalysisRef.current = selectedAnalysisId ?? null;
  }, [selectedAnalysisId, dispatch]);

  // Load the full analysis of the selected run.
  useEffect(() => {
    if (!selectedAnalysisId || !isFetchableAnalysisId(selectedAnalysisId)) {
      setIsSwitchingAnalysis(false);
      return;
    }
    if (analysisData && analysisData.id === selectedAnalysisId) {
      setIsSwitchingAnalysis(false);
      return;
    }

    setIsSwitchingAnalysis(true);
    dispatch(setAnalysisData(null));
    dispatch(clearCurrentProjectUserStories());

    analysisFetchAbortRef.current?.abort();
    const controller = new AbortController();
    analysisFetchAbortRef.current = controller;

    (async () => {
      try {
        const result = await dispatch(fetchAnalysisById({ analysisId: selectedAnalysisId, projectId })).unwrap();
        if (controller.signal.aborted) return;
        if (result) dispatch(setAnalysisData(result));
      } catch (err) {
        if (controller.signal.aborted) return;
        console.error('Failed to load analysis:', err);
        dispatch(setAnalysisData(null));
      } finally {
        if (!controller.signal.aborted) setIsSwitchingAnalysis(false);
      }
    })();
    return () => {
      controller.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedAnalysisId, dispatch]);

  // Load the work items generated from the displayed run.
  const displayedRunId = analysisData?.id ?? null;
  const displayedRunStatus = analysisData?.status;
  const displayedRunFinished = displayedRunStatus === 'completed' || displayedRunStatus === 'partial';
  useEffect(() => {
    if (!projectId || !displayedRunId || !isFetchableAnalysisId(displayedRunId)) return;
    if (displayedRunStatus && !displayedRunFinished) return;
    dispatch(fetchRunWorkItems({ projectId, runId: displayedRunId }));
  }, [displayedRunId, displayedRunStatus, displayedRunFinished, projectId, dispatch]);

  // Load the comment texts of the displayed run's dataset (word-cloud counts).
  useEffect(() => {
    const datasetId = analysisData?.datasetId;
    if (loadedComments || !projectId || !datasetId) return;
    let cancelled = false;
    loadDatasetComments(projectId, datasetId)
      .then((comments) => {
        if (!cancelled) dispatch(setLoadedComments(comments));
      })
      .catch((err) => console.error('Error loading comments:', getApiErrorMessage(err)));
    return () => {
      cancelled = true;
    };
  }, [loadedComments, projectId, analysisData, dispatch]);

  // Replaces the optimistic "analysing" history entry (`tempId`) with the resolved run.
  async function applyAnalysisResult(result: AnalysisRunOutcome, tempId: string) {
    const { run, analysisData: payload } = result;
    dispatch(replaceInHistory({ oldId: tempId, entry: runToHistoryEntry(run) }));
    if (typeof window !== 'undefined') window.dispatchEvent(new Event('usage-updated'));
    if (isAnalyzingPlaceholder(selectedAnalysisId) || selectedAnalysisId === tempId || selectedAnalysisId === run.id) {
      dispatch(setSelectedAnalysisId(run.id));
      dispatch(setAnalysisData(payload));
    }
    if (result.cancelled) return;
    // Generate work items for every finished analysis, even when the user has moved on.
    generateWorkItemsForRun(run.id);
  }

  // Generate work items from a finished run (charges one work-item generation).
  async function generateWorkItemsForRun(runId: string) {
    if (!projectId) return;
    try {
      await dispatch(generateUserStories({ projectId, analysisRunId: runId })).unwrap();
      if (typeof window !== 'undefined') window.dispatchEvent(new Event('usage-updated'));
    } catch (e: any) {
      const message = typeof e === 'string' ? e : getApiErrorMessage(e, 'Work item generation failed.');
      console.error('Work item generation failed:', message);
      toast.error(message);
    }
  }

  async function handleAnalyseFile() {
    if (!topFile) {
      setTopError('Please select a file first');
      return;
    }
    const validation = validateSelectedFile(topFile);
    if (!validation.isValid) {
      setTopError(validation.error ?? null);
      return;
    }

    dispatch(setAnalysisData(null));
    dispatch(clearCurrentProjectUserStories());

    const tempId = makeAnalyzingId(String(Date.now()));
    const fileToSubmit = topFile;
    try {
      setTopError(null);
      dispatch(clearError());
      setTopFile(null);
      dispatch(prependToHistory({
        id: tempId,
        analysis_date: new Date().toISOString(),
        comments_count: 0,
        positive_pct: 0,
        status: 'analyzing',
        file_name: fileToSubmit.name,
      }));
      dispatch(setSelectedAnalysisId(tempId));
      setTab('overview');

      const result = await dispatch(ingestFile({ file: fileToSubmit, projectId, placeholderId: tempId })).unwrap();
      await applyAnalysisResult(result, tempId);
    } catch (e: any) {
      dispatch(removeFromHistory(tempId));
      dispatch(setSelectedAnalysisId(null));
      setTab('new');
      setTopError(typeof e === 'string' ? e : getApiErrorMessage(e, 'File ingestion failed. Please try again.'));
    }
  }

  const slack = useSlackFeedback(projectId, slackAccount?.id ?? null, () => setTab('overview'));

  const handleRunSelect = (id: string) => {
    if (selectedAnalysisId !== id) setIsSwitchingAnalysis(true);
    dispatch(setSelectedAnalysisId(id));
    setTab((t) => (t === 'new' ? 'overview' : t));
  };

  const handleRunRename = async (id: string, name: string) => {
    try {
      await dispatch(renameAnalysisRun({ analysisId: id, newName: name })).unwrap();
    } catch (err: any) {
      toast.error(typeof err === 'string' ? err : 'Failed to rename the analysis.');
    }
  };

  const handleRunDelete = async (id: string) => {
    try {
      await dispatch(deleteAnalysisRun(id)).unwrap();
    } catch (err: any) {
      toast.error(typeof err === 'string' ? err : 'Failed to delete the analysis.');
    }
  };

  const handleCancelTask = async (tempId: string, taskId: string) => {
    try {
      await dispatch(cancelAnalysisTask({ taskId, tempId })).unwrap();
    } catch (err: any) {
      console.error('Failed to cancel task:', err);
    }
  };

  const handleRetry = async (id: string) => {
    setRetrying(true);
    try {
      await dispatch(retriggerAnalysis({ analysisId: id, projectId })).unwrap();
    } catch (err: any) {
      toast.error(typeof err === 'string' ? err : 'Failed to re-run the analysis.');
    } finally {
      setRetrying(false);
    }
  };

  const closeFeature = useCallback(() => setOpenFeature(null), []);

  const selectedIndex = analysisHistory.findIndex((e) => e.id === selectedAnalysisId);
  const selectedEntry = selectedIndex >= 0 ? analysisHistory[selectedIndex] : null;
  const runName = selectedEntry ? runDisplayName(selectedEntry, selectedIndex, analysisHistory.length) : analysisData?.name;
  const isLoadingRun = fetchingAnalysisById || isSwitchingAnalysis;
  const isRunning = selectedEntry?.status === HISTORY_STATUS.ANALYZING || isViewingActiveAnalysis;
  const finishedIds = analysisHistory
    .filter((e) => e.status === 'completed' || e.status === 'partial')
    .map((e) => e.id)
    .join(',');
  const featureNames = useMemo(
    () => Object.fromEntries((analysisData?.analysisData?.features ?? []).map((f) => [f.featureId, f.name])),
    [analysisData?.analysisData?.features],
  );
  const hasResults =
    !!analysisData?.analysisData &&
    (analysisData.analysisData.counts.total > 0 || analysisData.analysisData.features.length > 0);
  const fetchError = error || topError;

  const renderOverview = () => {
    if (!selectedEntry && !analysisData) {
      return <div className="h-40 animate-pulse rounded-xl bg-zinc-100 dark:bg-zinc-900" />;
    }
    if (isRunning) {
      return (
        <div>
          <div className="text-[15px] text-zinc-900 dark:text-zinc-100">
            Analysing {selectedEntry?.file_name || runName}
          </div>
          <div className="mt-1 text-sm text-zinc-500">{displayStatus || 'Processing…'} You can leave this page.</div>
          <div className="mt-5 h-0.5 w-80 max-w-full overflow-hidden rounded-sm bg-zinc-200 dark:bg-zinc-800">
            <span className="block h-full w-2/5 animate-[run-progress_1.6s_ease-in-out_infinite] bg-orange-500" />
          </div>
          {selectedEntry?.task_id && (
            <button
              type="button"
              onClick={() => void handleCancelTask(selectedEntry.id, selectedEntry.task_id!)}
              className="mt-5 text-sm text-zinc-500 transition hover:text-zinc-800 dark:hover:text-zinc-200"
            >
              Cancel
            </button>
          )}
        </div>
      );
    }
    if (selectedEntry?.status === HISTORY_STATUS.FAILED || selectedEntry?.status === HISTORY_STATUS.CANCELLED) {
      const failed = selectedEntry.status === HISTORY_STATUS.FAILED;
      return (
        <div>
          <div className="text-[15px] text-zinc-900 dark:text-zinc-100">{runName}</div>
          <div className={`mt-4 p-5 ${card}`}>
            <div className="text-sm text-zinc-900 dark:text-zinc-100">
              {failed ? 'This analysis stopped before it finished.' : 'This analysis was cancelled.'}
            </div>
            {failed && analysisData?.id === selectedEntry.id && analysisData.error && (
              <div className="mt-1 text-sm text-zinc-500">{analysisData.error}</div>
            )}
            {failed && (
              <button type="button" disabled={retrying} onClick={() => void handleRetry(selectedEntry.id)} className={`mt-4 ${secondaryButton}`}>
                {retrying ? 'Retrying…' : 'Retry'}
              </button>
            )}
          </div>
        </div>
      );
    }
    if (isLoadingRun || !analysisData) {
      return (
        <div className="space-y-4">
          <div className="h-5 w-56 animate-pulse rounded bg-zinc-100 dark:bg-zinc-900" />
          <div className="h-[84px] animate-pulse rounded-xl bg-zinc-100 dark:bg-zinc-900" />
          <div className="h-64 animate-pulse rounded-xl bg-zinc-100 dark:bg-zinc-900" />
        </div>
      );
    }
    return (
      <div>
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <div className="text-[15px] text-zinc-900 dark:text-zinc-100">{runName}</div>
          <div className="text-xs text-zinc-500">Analysed {timeAgo(analysisData.completedAt ?? analysisData.createdAt)}</div>
        </div>
        {analysisData.status === 'partial' && (
          <div className="mt-3 flex flex-wrap items-center gap-x-3 text-sm text-zinc-500">
            Some comments could not be analysed.
            <button
              type="button"
              disabled={retrying}
              onClick={() => void handleRetry(analysisData.id)}
              className="text-zinc-800 underline underline-offset-2 hover:text-zinc-950 dark:text-zinc-200 dark:hover:text-white"
            >
              {retrying ? 'Retrying…' : 'Retry'}
            </button>
          </div>
        )}
        <div className="mt-5">
          {hasResults ? (
            <ProjectOverview
              projectId={projectId}
              analysis={analysisData}
              workItems={runWorkItems}
              comments={loadedComments}
              trendKey={finishedIds}
              onFeatureClick={setOpenFeature}
            />
          ) : (
            <div className={`p-5 text-sm text-zinc-500 ${card}`}>No comment in this analysis could be analysed.</div>
          )}
        </div>
      </div>
    );
  };

  const tabClass = (on: boolean) =>
    `py-3.5 text-sm transition ${
      on
        ? 'text-zinc-900 shadow-[inset_0_-2px_0_#18181b] dark:text-zinc-50 dark:shadow-[inset_0_-2px_0_#fafafa]'
        : 'text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-300'
    }`;

  return (
    <div className="relative h-full overflow-hidden bg-background">
      <div className="h-full overflow-y-auto">
        <div className="flex items-end gap-4 px-4 pt-7 sm:px-10 short:pt-5">
          <div className="min-w-0">
            <h1 className="truncate text-2xl font-medium tracking-tight text-zinc-900 dark:text-zinc-50">{project?.name}</h1>
            <div className="mt-1 text-sm text-zinc-500">
              {link && trackerName ? (
                <>
                  Work items go to <span className="font-mono text-zinc-700 dark:text-zinc-400">{link.externalKey || link.externalId}</span> in {trackerName}
                </>
              ) : (
                <>
                  No tracker linked.{' '}
                  <Link href={settingsHref} className="underline underline-offset-2 hover:text-zinc-800 dark:hover:text-zinc-300">
                    Settings
                  </Link>
                </>
              )}
            </div>
          </div>
          <div className="flex-1" />
          <button
            type="button"
            onClick={() => {
              setTopError(null);
              setTab('new');
            }}
            className="flex h-9 shrink-0 items-center rounded-lg bg-orange-500 px-4 text-sm font-medium text-zinc-950 transition hover:bg-orange-400"
          >
            New analysis
          </button>
        </div>

        <nav className="mt-4 short:mt-2 flex gap-6 border-b border-zinc-200 px-4 sm:px-10 dark:border-zinc-800" aria-label="Project">
          <button type="button" className={tabClass(tab === 'overview')} aria-current={tab === 'overview' ? 'page' : undefined} onClick={() => setTab('overview')}>
            Overview
          </button>
          <button type="button" className={tabClass(tab === 'work')} aria-current={tab === 'work' ? 'page' : undefined} onClick={() => setTab('work')}>
            Work items
            {runWorkItems.length > 0 && <span className="ml-1.5 font-mono text-xs text-zinc-500">{runWorkItems.length}</span>}
          </button>
          <Link href={settingsHref} className={tabClass(false)}>
            Settings
          </Link>
        </nav>

        <div className="flex flex-col gap-6 px-4 pt-6 pb-16 sm:px-10 md:flex-row md:gap-8">
          <AnalysisRunList
            entries={analysisHistory}
            selectedId={tab === 'new' ? null : selectedAnalysisId}
            isLoading={historyLoading || !historyReady}
            onSelect={handleRunSelect}
            onRename={handleRunRename}
            onDelete={handleRunDelete}
            onCancel={handleCancelTask}
          />
          <div className="min-w-0 flex-1">
            {fetchError && tab !== 'new' && (
              <div className="mb-4 flex items-start gap-3 text-sm text-red-600 dark:text-red-400">
                <span className="flex-1">{fetchError}</span>
                <button
                  type="button"
                  onClick={() => {
                    setTopError(null);
                    dispatch(clearError());
                  }}
                  className="shrink-0 text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200"
                >
                  Dismiss
                </button>
              </div>
            )}
            {tab === 'new' ? (
              <NewAnalysisPanel
                slack={slackAccount ? slack : null}
                file={topFile}
                onFileChange={(f) => {
                  setTopFile(f);
                  setTopError(null);
                }}
                error={topError}
                isAnalysing={isProjectAnalyzing}
                onAnalyseFile={handleAnalyseFile}
                settingsHref="/settings?tab=integrations"
              />
            ) : tab === 'work' ? (
              isRunning ? (
                <div className="text-sm text-zinc-500">Work items appear when the analysis finishes.</div>
              ) : (
                <WorkItemsPanel
                  loading={isLoadingRun || userStoriesLoading || isGeneratingWorkItems}
                  isGenerating={isGeneratingWorkItems}
                  selectedPlatform={selectedPlatform}
                  currentProjectId={projectId}
                  workItems={runWorkItems}
                  userStory={runUserStory}
                  workItemsError={workItemsError}
                  analysisRunId={displayedRunId && isFetchableAnalysisId(displayedRunId) && displayedRunFinished ? displayedRunId : null}
                  runName={runName}
                  featureNames={featureNames}
                  reviewHref={`/projects/${encryptedId}/review/`}
                  onGenerate={generateWorkItemsForRun}
                />
              )
            ) : (
              renderOverview()
            )}
          </div>
        </div>
      </div>

      <AnimatePresence>
        {openFeature && <FeaturePanel key={openFeature.featureId} feature={openFeature} workItems={runWorkItems} onClose={closeFeature} />}
      </AnimatePresence>
    </div>
  );
}
