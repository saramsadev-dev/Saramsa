'use client';

import { useEffect, useState, useMemo, useRef, useCallback } from 'react';
import { AnimatePresence } from 'framer-motion';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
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
import { getProviderLabel, type WorkProvider } from '@/lib/providers';
import type { AnalysisRunSummary, Page } from '@/types/api';
import { toast } from 'sonner';
import { TRACKERS, isTracker } from '@/components/projects/trackers';
import { AnalysisRunList } from './AnalysisRunList';
import { runDisplayName } from './AnalysisRunItem';
import { ProjectOverview, card } from './ProjectOverview';
import { FeaturePanel } from './FeaturePanel';
import { landingTab, type Tab } from './dashboardTabs';
import { NewAnalysisPanel } from './NewAnalysisPanel';
import { WorkItemsReview } from './workItems/WorkItemsReview';
import { useProjectWorkItems } from './workItems/useProjectWorkItems';
import { ProjectSettings, type SettingsSection } from './ProjectSettings';
import { useSlackFeedback } from './useSlackFeedback';
import { QuotaNotice } from '@/components/ui/QuotaNotice';
import { BILLING_HREF, QUOTA_EXCEEDED } from '@/lib/quota';

interface DashboardProps {
  initialProjectId: string;
  initialSelectedAnalysisId?: string | null;
  initialTab?: Tab;
}

export type { Tab } from './dashboardTabs';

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

export function DashboardComponent({ initialProjectId, initialSelectedAnalysisId, initialTab }: DashboardProps) {
  const dispatch = useDispatch<AppDispatch>();
  const projectId = initialProjectId;

  const [tab, setTab] = useState<Tab>(initialTab ?? 'overview');
  /** Set once the empty-project landing tab has been decided. */
  const landingDecidedRef = useRef(false);
  /** Set when the user picks a tab, so the landing default never overrides it. */
  const tabTouchedRef = useRef(false);
  const [topFile, setTopFile] = useState<File | null>(null);
  const [topError, setTopError] = useState<string | null>(null);
  const [isSwitchingAnalysis, setIsSwitchingAnalysis] = useState(false);
  const [historyReady, setHistoryReady] = useState(false);
  const [openFeature, setOpenFeature] = useState<FeatureSentiment | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [settingsSection, setSettingsSection] = useState<SettingsSection>('general');
  const [topErrorIsQuota, setTopErrorIsQuota] = useState(false);
  /** Auto-generation after an analysis was refused: the monthly AI token budget is used up. */
  const [workItemsQuotaHit, setWorkItemsQuotaHit] = useState<{ quotaKind?: string } | null>(null);

  // Keep the tab in the URL (`?tab=`), replacing rather than pushing so tab
  // switches don't pile up in history; refresh and back then keep the tab.
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  useEffect(() => {
    const want = tab === 'overview' ? null : tab;
    if ((searchParams.get('tab') ?? null) === want) return;
    const params = new URLSearchParams(searchParams.toString());
    if (want) params.set('tab', want);
    else params.delete('tab');
    const qs = params.toString();
    router.replace(`${pathname}${qs ? `?${qs}` : ''}`, { scroll: false });
    // Only a tab change writes the URL; searchParams/router are read, not watched.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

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
  const isPlatformAdmin = useSelector((state: RootState) => state.auth.user?.isPlatformAdmin === true);
  const { accounts: integrationAccounts } = useSelector((state: RootState) => state.integrations);
  const {
    workItems: runWorkItems,
  } = useSelector((state: RootState) => state.userStories);

  const project = useMemo(() => projects.find((p) => p.id === projectId) ?? null, [projects, projectId]);
  const slackAccount = useMemo(() => integrationAccounts.find((a) => a.provider === 'slack') ?? null, [integrationAccounts]);
  const link = project?.externalLinks?.[0] ?? null;
  const trackerName = link
    ? isTracker(link.provider)
      ? TRACKERS[link.provider].name
      : getProviderLabel(link.provider as WorkProvider)
    : null;
  const projectWorkItems = useProjectWorkItems(projectId, isGeneratingWorkItems);
  const openSettings = (section: SettingsSection = 'general') => {
    setSettingsSection(section);
    tabTouchedRef.current = true;
    setTab('settings');
  };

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
    landingDecidedRef.current = false;
    dispatch(setProjectId(projectId));
    dispatch(fetchAnalysisHistory({ projectId })).finally(() => setHistoryReady(true));
  }, [projectId, dispatch]);

  // Show the newest analysis when nothing is selected.
  useEffect(() => {
    if (!historyReady || selectedAnalysisId || tab === 'new') return;
    if (analysisHistory.length > 0) dispatch(setSelectedAnalysisId(analysisHistory[0].id));
  }, [historyReady, selectedAnalysisId, analysisHistory, tab, dispatch]);

  // An empty project opens on "New analysis", decided once when its history first loads and
  // only when no tab was asked for: a `?tab=` link or a tab the user picks is never overridden.
  useEffect(() => {
    if (!historyReady || landingDecidedRef.current) return;
    landingDecidedRef.current = true;
    const next = landingTab({
      requested: initialTab ?? (tabTouchedRef.current ? tab : undefined),
      runCount: analysisHistory.length,
    });
    if (next) setTab(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [historyReady]);
  /** A tab change made by the user (tab bar, New analysis button, settings links). */
  const chooseTab = (t: Tab) => {
    tabTouchedRef.current = true;
    setTab(t);
  };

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
      } catch {
        // The slice keeps the error (selectedAnalysisError) and the page shows it.
        if (controller.signal.aborted) return;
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
      // Only the word-cloud counts need the texts; the overview works without them.
      .catch((err) => console.warn('Could not load the comment texts:', getApiErrorMessage(err)));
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
    const action = await dispatch(generateUserStories({ projectId, analysisRunId: runId }));
    if (generateUserStories.fulfilled.match(action)) {
      setWorkItemsQuotaHit(null);
      if (typeof window !== 'undefined') window.dispatchEvent(new Event('usage-updated'));
      return;
    }
    if (action.meta.apiCode === QUOTA_EXCEEDED) {
      // Not something the user did wrong: say so calmly, inline, with a way to Billing.
      setWorkItemsQuotaHit({ quotaKind: action.meta.quotaKind });
      return;
    }
    toast.error(action.payload ?? getApiErrorMessage(action.error, 'Work item generation failed.'));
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
      setTopErrorIsQuota(false);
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

      const action = await dispatch(ingestFile({ file: fileToSubmit, projectId, placeholderId: tempId }));
      if (!ingestFile.fulfilled.match(action)) {
        dispatch(removeFromHistory(tempId));
        dispatch(setSelectedAnalysisId(null));
        setTab('new');
        setTopError(action.payload ?? getApiErrorMessage(action.error, 'File ingestion failed. Please try again.'));
        setTopErrorIsQuota(action.meta.apiCode === QUOTA_EXCEEDED);
        return;
      }
      await applyAnalysisResult(action.payload, tempId);
    } catch (e: any) {
      dispatch(removeFromHistory(tempId));
      dispatch(setSelectedAnalysisId(null));
      setTab('new');
      setTopError(getApiErrorMessage(e, 'File ingestion failed. Please try again.'));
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
      toast.error(typeof err === 'string' ? err : 'Failed to cancel the analysis.');
    }
  };

  const handleRetry = async (id: string) => {
    setRetrying(true);
    try {
      const action = await dispatch(retriggerAnalysis({ analysisId: id, projectId }));
      if (!retriggerAnalysis.rejected.match(action)) return;
      const message = action.payload ?? 'Failed to re-run the analysis.';
      if (action.meta.apiCode === QUOTA_EXCEEDED) {
        toast(message, { duration: 8000, action: { label: 'Billing', onClick: () => router.push(BILLING_HREF) } });
      } else {
        toast.error(message);
      }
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
  const featureNames = useMemo(
    () => Object.fromEntries((analysisData?.analysisData?.features ?? []).map((f) => [f.featureId, f.name])),
    [analysisData?.analysisData?.features],
  );
  const hasResults =
    !!analysisData?.analysisData &&
    (analysisData.analysisData.counts.total > 0 || analysisData.analysisData.features.length > 0);
  const fetchError = error || topError;
  /** Lines skipped as not feedback, when that was every line of the run. */
  const skippedAll = !hasResults ? analysisData?.analysisData?.counts.notFeedback ?? 0 : 0;

  const renderOverview = () => {
    if (historyReady && !historyLoading && analysisHistory.length === 0 && !analysisData) {
      return (
        <div className={`p-5 ${card}`} data-empty-state="overview">
          <div className="text-[15px] text-zinc-900 dark:text-zinc-100">No analysis yet</div>
          <div className="mt-1 text-sm text-zinc-500">
            Upload customer feedback or connect a source to see features, sentiment and work items here.
          </div>
          <button
            type="button"
            onClick={() => {
              setTopError(null);
              chooseTab('new');
            }}
            className="mt-4 h-9 rounded-lg bg-orange-500 px-4 text-sm font-medium text-zinc-950 transition hover:bg-orange-400"
          >
            Start an analysis
          </button>
        </div>
      );
    }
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
              analysis={analysisData}
              workItems={runWorkItems}
              comments={loadedComments}
              onFeatureClick={setOpenFeature}
            />
          ) : skippedAll > 0 ? (
            <div className={`p-5 text-sm ${card}`}>
              <div className="text-zinc-900 dark:text-zinc-100">Nothing to analyse in this file.</div>
              <div className="mt-1 text-zinc-500">
                All {skippedAll.toLocaleString('en-US')} {skippedAll === 1 ? 'line was' : 'lines were'} skipped as not
                customer feedback (bot messages, auto-replies, bare thanks and the like).
              </div>
            </div>
          ) : (
            <div className={`p-5 text-sm text-zinc-500 ${card}`}>No comment in this analysis could be analysed.</div>
          )}
        </div>
      </div>
    );
  };

  const tabClass = (on: boolean) =>
    `flex h-12 shrink-0 items-center whitespace-nowrap text-sm transition ${
      on
        ? 'text-zinc-900 shadow-[inset_0_-2px_0_var(--color-zinc-900)] dark:text-zinc-50 dark:shadow-[inset_0_-2px_0_#fafafa]'
        : 'text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-300'
    }`;

  return (
    <div className="relative flex h-full flex-col overflow-hidden bg-background">
      <div className="flex h-12 shrink-0 items-center gap-4 border-b border-zinc-200 px-4 sm:px-6 dark:border-zinc-800">
        <nav className="-mx-1 flex min-w-0 gap-6 overflow-x-auto px-1 [scrollbar-width:none]" aria-label="Project">
          <button type="button" className={tabClass(tab === 'overview')} aria-current={tab === 'overview' ? 'page' : undefined} onClick={() => chooseTab('overview')}>
            Overview
          </button>
          <button type="button" className={tabClass(tab === 'work')} aria-current={tab === 'work' ? 'page' : undefined} onClick={() => chooseTab('work')}>
            Work items
          </button>
          <button type="button" className={tabClass(tab === 'settings')} aria-current={tab === 'settings' ? 'page' : undefined} onClick={() => openSettings()}>
            Settings
          </button>
        </nav>
        <div className="flex-1" />
        <div className="hidden min-w-0 truncate text-xs text-zinc-500 md:block">
          {link && trackerName ? (
            <>
              Work items go to <span className="font-mono text-zinc-700 dark:text-zinc-400">{link.externalKey || link.externalId}</span> in {trackerName}
            </>
          ) : (
            <button type="button" onClick={() => openSettings('tool')} className="underline-offset-2 hover:text-zinc-800 hover:underline dark:hover:text-zinc-300">
              No work item tool linked
            </button>
          )}
        </div>
        <button
          type="button"
          onClick={() => {
            setTopError(null);
            chooseTab('new');
          }}
          aria-current={tab === 'new' ? 'page' : undefined}
          className={`flex h-8 shrink-0 items-center whitespace-nowrap rounded-lg bg-orange-500 px-3 text-sm font-medium text-zinc-950 transition hover:bg-orange-400 ${
            tab === 'new' ? 'ring-2 ring-zinc-900 ring-offset-2 ring-offset-background dark:ring-zinc-100' : ''
          }`}
        >
          New analysis
        </button>
      </div>

      {tab === 'settings' ? (
        <div className="min-h-0 flex-1">
          <ProjectSettings key={settingsSection} projectId={projectId} initialSection={settingsSection} />
        </div>
      ) : tab === 'work' ? (
        <div className="flex min-h-0 flex-1 flex-col">
        {workItemsQuotaHit && (
          <div className="shrink-0 px-4 pt-4 sm:px-6">
            <QuotaNotice what="Work items" quotaKind={workItemsQuotaHit.quotaKind} onDismiss={() => setWorkItemsQuotaHit(null)} />
          </div>
        )}
        <WorkItemsReview
          projectId={projectId}
          items={projectWorkItems.items}
          loading={projectWorkItems.loading}
          error={projectWorkItems.error}
          merge={projectWorkItems.merge}
          tool={link && trackerName ? { provider: link.provider, name: trackerName, key: link.externalKey || null } : null}
          onLinkTool={() => openSettings('tool')}
          isPlatformAdmin={isPlatformAdmin}
          isGenerating={isGeneratingWorkItems}
          generateRunId={displayedRunId && isFetchableAnalysisId(displayedRunId) && displayedRunFinished ? displayedRunId : null}
          onGenerate={generateWorkItemsForRun}
          featureNames={featureNames}
        />
        </div>
      ) : (
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto md:flex-row md:overflow-hidden">
        <AnalysisRunList
          entries={analysisHistory}
          selectedId={tab === 'new' ? null : selectedAnalysisId}
          isLoading={historyLoading || !historyReady}
          onSelect={handleRunSelect}
          onRename={handleRunRename}
          onDelete={handleRunDelete}
          onCancel={handleCancelTask}
        />
        <div className="min-w-0 flex-1 px-4 pt-6 pb-16 sm:px-8 md:overflow-y-auto">
          {workItemsQuotaHit && tab !== 'new' && (
            <div className="mb-4">
              <QuotaNotice what="Work items" quotaKind={workItemsQuotaHit.quotaKind} onDismiss={() => setWorkItemsQuotaHit(null)} />
            </div>
          )}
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
                setTopErrorIsQuota(false);
              }}
              error={topError}
              errorIsQuota={topErrorIsQuota}
              isAnalysing={isProjectAnalyzing}
              onAnalyseFile={handleAnalyseFile}
              onOpenSettings={() => openSettings()}
            />
          ) : (
            renderOverview()
          )}
        </div>
      </div>
      )}

      <AnimatePresence>
        {openFeature && <FeaturePanel key={openFeature.featureId} feature={openFeature} workItems={runWorkItems} onClose={closeFeature} />}
      </AnimatePresence>
    </div>
  );
}
