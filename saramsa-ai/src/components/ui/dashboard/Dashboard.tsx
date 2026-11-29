'use client';

import { useEffect, useState, useMemo, useRef } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useDispatch, useSelector } from 'react-redux';
import type { AppDispatch, RootState } from '@/store/store';
import {
  ingestFile,
  startAnalysisRun,
  fetchAnalysisHistory,
  fetchAnalysisById,
  setAnalysisData,
  clearError,
  setSelectedAnalysisId,
  setProjectId,
  prependToHistory,
  removeFromHistory,
  renameAnalysisRun,
  deleteAnalysisRun,
  cancelAnalysisTask,
  retriggerAnalysis,
  resolveAnalyzingTask,
  resumeInFlightTask,
  watchRun,
  isRunActive,
  runHistoryStatus,
  runToHistoryEntry,
  runProgressText,
  selectIsProjectAnalyzing,
  setStoryGenerationNoticeAction,
} from '../../../store/features/analysis/analysisSlice';
import {
  HISTORY_STATUS,
  isAnalyzingPlaceholder,
  isFetchableAnalysisId,
  makeAnalyzingId,
} from '@/lib/analysisConstants';
import { ANALYSIS_FINISHED_EVENT } from '@/lib/analysisActivity';
import { fetchIntegrationAccounts } from '../../../store/features/integrations/integrationsSlice';
import { clearCurrentProjectUserStories } from '../../../store/features/userStories/userStoriesSlice';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import type { AnalysisRunSummary, Page } from '@/types/api';
import { toast } from 'sonner';
import { AnalysisRunList } from './AnalysisRunList';
import { runDisplayName } from './AnalysisRunItem';
import { InsightsTab } from './insights';
import { ReviewComments } from './insights/ReviewComments';
import { card } from './insights/insightsUi';
import { UserStoriesTab } from './workItems/UserStoriesTab';
import {
  DEFAULT_TAB,
  landingTab,
  parseTabParam,
  tabParam,
  type Tab,
  type UserStoriesScope,
} from './dashboardTabs';
import { NewAnalysisPanel, validateUploadFile } from './NewAnalysisPanel';
import { ProjectSettings, parseSettingsSection, type SettingsSection } from './ProjectSettings';
import { useSlackFeedback } from './useSlackFeedback';
import { QuotaNotice } from '@/components/ui/QuotaNotice';
import { BILLING_HREF, QUOTA_EXCEEDED } from '@/lib/quota';

interface DashboardProps {
  initialProjectId: string;
  initialSelectedAnalysisId?: string | null;
  initialTab?: Tab;
  /** `?scope=`: which user stories the User stories tab opens on. */
  initialScope?: UserStoriesScope;
  /** `?workItemId=`: the user story the User stories tab opens with selected. */
  initialWorkItemId?: string | null;
}

export type { Tab } from './dashboardTabs';

const EDITOR_ROLES = new Set(['editor', 'admin', 'owner']);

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

/** localStorage key of the User stories tab's sidebar choice ('collapsed' | 'expanded'). */
const STORIES_SIDEBAR_KEY = 'saramsa.storiesSidebar';

const secondaryButton =
  'h-9 rounded-lg border border-border/70 px-4 text-sm font-medium text-foreground transition hover:bg-secondary/60 disabled:opacity-60';
const linkButton = 'text-foreground underline underline-offset-2 hover:text-saramsa-brand disabled:opacity-60';

/**
 * The project page: a sidebar (project name, Project settings gear, "+ New analysis", the
 * analyses) and the selected analysis with its **Insights | User stories** tabs, or the Feedback
 * Upload panel. Project settings open full width (`?tab=settings`, sidebar hidden).
 */
export function DashboardComponent({
  initialProjectId,
  initialSelectedAnalysisId,
  initialTab,
  initialScope,
  initialWorkItemId,
}: DashboardProps) {
  const dispatch = useDispatch<AppDispatch>();
  const projectId = initialProjectId;
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  const [tab, setTab] = useState<Tab>(initialTab ?? parseTabParam(searchParams.get('tab')) ?? DEFAULT_TAB);
  const tabRef = useRef(tab);
  tabRef.current = tab;
  /** The analysis view to go back to from Settings / New analysis. */
  const [lastAnalysisTab, setLastAnalysisTab] = useState<'insights' | 'user-stories'>(
    tab === 'user-stories' ? 'user-stories' : 'insights',
  );
  /** Set once the empty-project landing tab has been decided. */
  const landingDecidedRef = useRef(false);
  /** Set when the user picks a tab, so the landing default never overrides it. */
  const tabTouchedRef = useRef(false);
  const [settingsSection, setSettingsSection] = useState<SettingsSection | undefined>(undefined);
  /** The User stories tab's starting point: scope and selected story (`?scope=`, `?workItemId=`, Insights links). */
  const [storiesTarget, setStoriesTarget] = useState<{ scope?: UserStoriesScope; workItemId: string | null; key: number }>({
    scope: initialScope,
    workItemId: initialWorkItemId ?? null,
    key: 0,
  });
  const [topFile, setTopFile] = useState<File | null>(null);
  const [rediscoverFeatures, setRediscoverFeatures] = useState(false);
  const [topError, setTopError] = useState<string | null>(null);
  const [topErrorIsQuota, setTopErrorIsQuota] = useState(false);
  const [isSwitchingAnalysis, setIsSwitchingAnalysis] = useState(false);
  const [historyReady, setHistoryReady] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [reviewAllSkipped, setReviewAllSkipped] = useState<string | null>(null);
  const [storiesSidebar, setStoriesSidebar] = useState<'collapsed' | 'expanded' | null>(null);
  const [narrowViewport, setNarrowViewport] = useState(false);
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(STORIES_SIDEBAR_KEY);
      if (saved === 'collapsed' || saved === 'expanded') setStoriesSidebar(saved);
    } catch {
      // No storage: fall back to the viewport default.
    }
    if (typeof window.matchMedia !== 'function') return;
    const query = window.matchMedia('(max-width: 1439.98px)');
    const update = () => setNarrowViewport(query.matches);
    update();
    query.addEventListener?.('change', update);
    return () => query.removeEventListener?.('change', update);
  }, []);

  /** `?tab=` values this page wrote and the URL has not shown yet (see the URL follower below). */
  const ownTabWrites = useRef<string[]>([]);
  // Keep the view in the URL (`?tab=`, plus `?section=` in Settings), replacing rather than
  // pushing so tab switches don't pile up in history; refresh and back then keep the view.
  useEffect(() => {
    const params = new URLSearchParams(searchParams.toString());
    const want = tabParam(tab);
    if (want) params.set('tab', want);
    else params.delete('tab');
    if (tab !== 'settings') params.delete('section');
    else if (settingsSection) params.set('section', settingsSection);
    if (tab !== 'user-stories') {
      params.delete('scope');
      params.delete('workItemId');
    } else if (storiesTarget.workItemId) {
      params.set('workItemId', storiesTarget.workItemId);
    }
    const qs = params.toString();
    if (qs === searchParams.toString()) return;
    if ((params.get('tab') ?? '') !== (searchParams.get('tab') ?? '')) ownTabWrites.current.push(params.get('tab') ?? '');
    router.replace(`${pathname}${qs ? `?${qs}` : ''}`, { scroll: false });
    // Only a view change writes the URL; searchParams/router are read, not watched.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, settingsSection, storiesTarget]);

  // ...and follow it: a link elsewhere on the page (e.g. "Link a work item tool") may change it.
  const urlTab = searchParams.get('tab');
  const urlTabRef = useRef(urlTab);
  useEffect(() => {
    if (urlTabRef.current === urlTab) return; // only a change of the URL counts
    urlTabRef.current = urlTab;
    // Our own writes land asynchronously, possibly after a newer tab was picked (Analyze right
    // after the landing tab was written): echoes of them are not navigation, so skip them.
    const own = ownTabWrites.current.indexOf(urlTab ?? '');
    if (own >= 0) {
      ownTabWrites.current.splice(0, own + 1);
      return;
    }
    const next = parseTabParam(urlTab) ?? DEFAULT_TAB;
    if (next !== tabRef.current) setTab(next);
  }, [urlTab]);

  const {
    analysisData,
    selectedRun,
    selectedAnalysisLoading: fetchingAnalysisById,
    selectedAnalysisError: error,
    historyLoading,
    selectedAnalysisId,
    analysisHistory,
    storyGenerationNotice,
    trackedRunIds,
  } = useSelector((state: RootState) => state.analysis);
  const currentTaskStatus = useSelector((state: RootState) => state.analysis.currentTaskStatus);
  const isProjectAnalyzing = useSelector((state: RootState) => selectIsProjectAnalyzing(state, projectId));
  const { projects } = useSelector((state: RootState) => state.projects);
  const { accounts: integrationAccounts, loading: integrationsLoading } = useSelector((state: RootState) => state.integrations);

  const project = useMemo(() => projects.find((p) => p.id === projectId) ?? null, [projects, projectId]);
  // Until the project (and its role) is known, don't hide editing controls.
  const canEdit = !project || EDITOR_ROLES.has(project.role);
  const slackAccount = useMemo(() => integrationAccounts.find((a) => a.provider === 'slack') ?? null, [integrationAccounts]);

  /** A tab change made by the user (tab switcher, sidebar buttons, links). */
  const chooseTab = (t: Tab) => {
    tabTouchedRef.current = true;
    if (t === 'insights' || t === 'user-stories') setLastAnalysisTab(t);
    setTab(t);
  };
  const openSettings = (section?: SettingsSection) => {
    setSettingsSection(section);
    chooseTab('settings');
  };
  const openNewAnalysis = () => {
    setTopError(null);
    chooseTab('new');
  };
  const openUserStory = (workItemId: string) => {
    setStoriesTarget((t) => ({ scope: 'analysis', workItemId, key: t.key + 1 }));
    chooseTab('user-stories');
  };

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

  // Runs that ended elsewhere (the analyses menu saw them finish: Slack, another tab, a
  // teammate) show their final status here too.
  useEffect(() => {
    const refetch = () => void dispatch(fetchAnalysisHistory({ projectId }));
    window.addEventListener(ANALYSIS_FINISHED_EVENT, refetch);
    return () => window.removeEventListener(ANALYSIS_FINISHED_EVENT, refetch);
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
      requested: initialTab ?? parseTabParam(searchParams.get('tab')) ?? (tabTouchedRef.current ? tab : undefined),
      runCount: analysisHistory.length,
    });
    if (next) setTab(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [historyReady]);

  // Whenever the selected analysis changes, drop the previous run's work items
  // so they never render under a different selected analysis.
  const prevSelectedAnalysisRef = useRef<string | null>(null);
  useEffect(() => {
    const prev = prevSelectedAnalysisRef.current;
    if (prev && prev !== selectedAnalysisId) dispatch(clearCurrentProjectUserStories());
    prevSelectedAnalysisRef.current = selectedAnalysisId ?? null;
  }, [selectedAnalysisId, dispatch]);

  // Load the full analysis of the selected run.
  const analysisFetchAbortRef = useRef<AbortController | null>(null);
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

  const selectedIndex = analysisHistory.findIndex((e) => e.id === selectedAnalysisId);
  const selectedEntry = selectedIndex >= 0 ? analysisHistory[selectedIndex] : null;

  // Poll the selected analysis every 2 s while it runs (progress, then its results), unless an
  // upload/retry/resume already does. Runs started elsewhere (Slack, another tab) are covered.
  const resultsPending = selectedRun?.id === selectedAnalysisId &&
    (selectedRun.status === 'completed' || selectedRun.status === 'partial') && selectedRun.results === null;
  const activeSelectedRunId = selectedEntry?.status === HISTORY_STATUS.ANALYZING && selectedEntry.task_id
    ? selectedEntry.task_id
    : selectedRun?.id === selectedAnalysisId && (isRunActive(selectedRun.status) || resultsPending) ? selectedRun.id : null;
  const watchedRunId = activeSelectedRunId && !trackedRunIds.includes(activeSelectedRunId) ? activeSelectedRunId : null;
  const watchesRef = useRef<Map<string, { abort: () => void }>>(new Map());
  useEffect(() => {
    if (!watchedRunId || watchesRef.current.has(watchedRunId)) return;
    const promise = dispatch(watchRun({ projectId, runId: watchedRunId }));
    watchesRef.current.set(watchedRunId, promise);
    void promise.finally(() => watchesRef.current.delete(watchedRunId));
  }, [watchedRunId, projectId, dispatch]);
  useEffect(() => {
    const watches = watchesRef.current;
    return () => {
      watches.forEach((w) => w.abort());
      watches.clear();
    };
  }, []);

  async function handleAnalyseFile() {
    if (!topFile) {
      setTopError('Please select a file first');
      return;
    }
    const invalid = validateUploadFile(topFile);
    if (invalid) {
      setTopError(invalid);
      setTopErrorIsQuota(false);
      return;
    }

    dispatch(setAnalysisData(null));
    dispatch(clearCurrentProjectUserStories());

    const tempId = makeAnalyzingId(String(Date.now()));
    const fileToSubmit = topFile;
    const rediscoverForThisRun = rediscoverFeatures;
    const fail = (message: string, isQuota = false) => {
      dispatch(removeFromHistory(tempId));
      dispatch(setSelectedAnalysisId(null));
      setTab('new');
      setTopError(message);
      setTopErrorIsQuota(isQuota);
    };
    try {
      setTopError(null);
      setTopErrorIsQuota(false);
      dispatch(clearError());
      setTopFile(null);
      setRediscoverFeatures(false);
      dispatch(prependToHistory({
        id: tempId,
        analysis_date: new Date().toISOString(),
        comments_count: 0,
        positive_pct: 0,
        status: 'analyzing',
        file_name: fileToSubmit.name,
      }));
      dispatch(setSelectedAnalysisId(tempId));
      chooseTab('insights');

      // The slice selects the finished run, shows it and follows its user stories, which the
      // backend generates (no generation request from here).
      const action = await dispatch(ingestFile({ file: fileToSubmit, projectId, placeholderId: tempId, rediscoverFeatures: rediscoverForThisRun }));
      if (!ingestFile.fulfilled.match(action)) {
        fail(action.payload ?? getApiErrorMessage(action.error, 'File ingestion failed. Please try again.'), action.meta.apiCode === QUOTA_EXCEEDED);
      }
    } catch (e) {
      fail(getApiErrorMessage(e, 'File ingestion failed. Please try again.'));
    }
  }

  const slack = useSlackFeedback(projectId, slackAccount?.id ?? null, () => chooseTab('insights'));

  const handleRunSelect = (id: string) => {
    if (selectedAnalysisId !== id) setIsSwitchingAnalysis(true);
    dispatch(setSelectedAnalysisId(id));
    if (tab === 'new' || tab === 'settings') chooseTab(lastAnalysisTab);
  };

  const handleRunRename = async (id: string, name: string) => {
    try {
      await dispatch(renameAnalysisRun({ analysisId: id, newName: name })).unwrap();
    } catch (err) {
      toast.error(typeof err === 'string' ? err : 'Failed to rename the analysis.');
    }
  };

  const handleRunDelete = async (id: string) => {
    try {
      await dispatch(deleteAnalysisRun(id)).unwrap();
    } catch (err) {
      toast.error(typeof err === 'string' ? err : 'Failed to delete the analysis.');
    }
  };

  const handleCancelTask = async (tempId: string, taskId: string) => {
    try {
      await dispatch(cancelAnalysisTask({ taskId, tempId })).unwrap();
      watchesRef.current.get(taskId)?.abort();
      dispatch(fetchAnalysisHistory({ projectId }));
    } catch (err) {
      toast.error(typeof err === 'string' ? err : 'Failed to cancel the analysis.');
    }
  };

  const handleRetry = async (id: string) => {
    setRetrying(true);
    dispatch(setSelectedAnalysisId(id));
    if (tab === 'new' || tab === 'settings') chooseTab('insights');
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

  const handleRediscover = async () => {
    if (!selectedRun || isProjectAnalyzing) return;
    const ids = selectedRun.datasetIds?.length ? selectedRun.datasetIds : selectedRun.datasetId ? [selectedRun.datasetId] : [];
    if (!ids.length) {
      toast.error('The source dataset is no longer available.');
      return;
    }
    const tempId = makeAnalyzingId(String(Date.now()));
    dispatch(setAnalysisData(null));
    dispatch(prependToHistory({ id: tempId, analysis_date: new Date().toISOString(), comments_count: 0,
      positive_pct: 0, status: 'analyzing', file_name: 'Rediscovering features' }));
    dispatch(setSelectedAnalysisId(tempId));
    chooseTab('insights');
    const action = await dispatch(startAnalysisRun({ projectId, datasetIds: ids, placeholderId: tempId, rediscoverFeatures: true }));
    if (startAnalysisRun.rejected.match(action)) {
      dispatch(removeFromHistory(tempId));
      dispatch(setSelectedAnalysisId(selectedRun.id));
      toast.error(action.payload ?? 'Failed to start the analysis.');
    }
  };

  const runName = selectedEntry ? runDisplayName(selectedEntry, selectedIndex, analysisHistory.length) : analysisData?.name;
  const isLoadingRun = fetchingAnalysisById || isSwitchingAnalysis;
  const isRunning = selectedEntry?.status === HISTORY_STATUS.ANALYZING || isAnalyzingPlaceholder(selectedAnalysisId)
    || (selectedRun?.id === selectedAnalysisId && isRunActive(selectedRun.status));
  const featureNames = useMemo(
    () => Object.fromEntries((analysisData?.analysisData?.features ?? []).map((f) => [f.featureId, f.name])),
    [analysisData?.analysisData?.features],
  );
  const shownData = analysisData && analysisData.id === selectedAnalysisId ? analysisData : null;
  const hasResults =
    !!shownData?.analysisData &&
    (shownData.analysisData.counts.total > 0 || shownData.analysisData.features.length > 0);
  const fetchError = error || (tab !== 'new' ? topError : null);
  /** Lines skipped as not feedback, when that was every line of the run. */
  const skippedAll = !hasResults ? shownData?.analysisData?.counts.notFeedback ?? 0 : 0;
  const noRuns = historyReady && !historyLoading && analysisHistory.length === 0;
  const showUpload = tab === 'new' || (noRuns && tab !== 'settings' && !isProjectAnalyzing);
  // On User stories the analyses sidebar can fold to a rail: the user's choice is remembered;
  // without one it starts folded below 1440px. Insights keeps it open.
  const onStoriesTab = tab === 'user-stories' && !showUpload;
  const sidebarCollapsed = onStoriesTab && (storiesSidebar ? storiesSidebar === 'collapsed' : narrowViewport);
  const toggleStoriesSidebar = () => {
    const next = sidebarCollapsed ? 'expanded' : 'collapsed';
    setStoriesSidebar(next);
    try {
      window.localStorage.setItem(STORIES_SIDEBAR_KEY, next);
    } catch {
      // Storage may be unavailable (private mode); the choice then lasts for this page only.
    }
  };
  const storiesRunId = selectedAnalysisId && isFetchableAnalysisId(selectedAnalysisId) ? selectedAnalysisId : null;
  const failedOrCancelled =
    !isRunning && (selectedEntry?.status === HISTORY_STATUS.FAILED || selectedEntry?.status === HISTORY_STATUS.CANCELLED);

  const renderRunning = () => {
    const progressEntry = selectedRun?.id === selectedAnalysisId && isRunActive(selectedRun.status)
      ? runToHistoryEntry(selectedRun) : selectedEntry;
    const progressText = runProgressText(progressEntry);
    const p = progressEntry?.progress;
    const pct = p && p.total > 0 ? Math.min(100, Math.round(((p.classified + p.failed) / p.total) * 100)) : null;
    const waiting = currentTaskStatus === 'uploading' && isAnalyzingPlaceholder(selectedAnalysisId) ? 'Uploading the file…' : 'Starting the analysis…';
    return (
      <div data-state="running">
        <div className="text-base font-semibold text-foreground">Analysing {selectedEntry?.file_name || runName}</div>
        <div className="mt-1 text-sm text-muted-foreground" aria-live="polite">
          {progressText
            ? `${progressText.replace(/^Analysing /, '')} · You can leave this page.`
            : `${waiting} You can leave this page.`}
        </div>
        <div
          className="mt-5 h-1.5 w-80 max-w-full overflow-hidden rounded-full bg-secondary"
          role="progressbar"
          aria-label="Analysis progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct ?? undefined}
        >
          {pct !== null ? (
            <span className="block h-full bg-saramsa-brand transition-[width] duration-500" style={{ width: `${pct}%` }} />
          ) : (
            <span className="block h-full w-2/5 animate-[run-progress_1.6s_ease-in-out_infinite] bg-saramsa-brand" />
          )}
        </div>
        {selectedEntry?.task_id && canEdit && (
          <button
            type="button"
            onClick={() => void handleCancelTask(selectedEntry.id, selectedEntry.task_id!)}
            className="mt-5 text-sm text-muted-foreground transition hover:text-foreground"
          >
            Cancel
          </button>
        )}
      </div>
    );
  };

  const renderInsights = () => {
    if (isRunning) return renderRunning();
    if (failedOrCancelled) {
      const failed = selectedEntry!.status === HISTORY_STATUS.FAILED;
      return (
        <div className={`p-5 ${card}`}>
          <div className="text-sm font-medium text-foreground">
            {failed ? 'This analysis stopped before it finished.' : 'This analysis was cancelled.'}
          </div>
          {failed && shownData?.error && <div className="mt-1 text-sm text-muted-foreground">{shownData.error}</div>}
          {canEdit && (
            <button type="button" disabled={retrying} onClick={() => void handleRetry(selectedEntry!.id)} className={`mt-4 ${secondaryButton}`}>
              {retrying ? 'Retrying…' : 'Retry'}
            </button>
          )}
        </div>
      );
    }
    if (isLoadingRun || resultsPending || !shownData || !selectedRun || selectedRun.id !== shownData.id) {
      return (
        <div className="space-y-4" aria-busy="true">
          <p role="status" className="text-sm text-muted-foreground">Loading analysis…</p>
          <div className="h-[84px] animate-pulse rounded-2xl border border-border/60 bg-secondary/40" />
          <div className="h-64 animate-pulse rounded-2xl border border-border/60 bg-secondary/30" />
        </div>
      );
    }
    if (hasResults) {
      return (
        <InsightsTab
          projectId={projectId}
          run={selectedRun}
          analysisData={shownData}
          featureNames={featureNames}
          onOpenUserStory={openUserStory}
          onRediscover={canEdit ? handleRediscover : undefined}
          rediscoverDisabled={isProjectAnalyzing}
        />
      );
    }
    if (skippedAll > 0) {
      return (
        <div className={`p-5 text-sm ${card}`} data-empty-state="not-feedback">
          <div className="font-medium text-foreground">Nothing to analyse in this file.</div>
          <div className="mt-1 text-muted-foreground">
            All {skippedAll.toLocaleString('en-US')} {skippedAll === 1 ? 'line was' : 'lines were'} skipped as not
            customer feedback (bot messages, auto-replies, bare thanks and the like).
          </div>
          <button type="button" className="mt-3 underline" onClick={() => setReviewAllSkipped(shownData.id)}>Review skipped comments</button>
          {reviewAllSkipped === shownData.id && <ReviewComments projectId={projectId} runId={shownData.id} mode="skipped" onClose={() => setReviewAllSkipped(null)} />}
          {canEdit && <p className="mt-3 text-muted-foreground">
            <button type="button" disabled={isProjectAnalyzing} className="underline disabled:opacity-50" onClick={() => void handleRediscover()}>Re-analyze with newly discovered features</button>
            {' '}· Creates a new analysis and replaces the project's current features for future analyses; usage limits apply.
          </p>}
        </div>
      );
    }
    return <div className={`p-5 text-sm text-muted-foreground ${card}`}>No comment in this analysis could be analysed.</div>;
  };

  // The original Insights | User stories switcher.
  const switcherClass = (on: boolean) =>
    `rounded-lg px-4 py-1.5 text-sm font-medium transition-all duration-200 ${
      on ? 'bg-background/90 text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground'
    }`;

  const renderAnalysis = () => {
    const viewTab = tab === 'user-stories' ? 'user-stories' : 'insights';
    const finishedAt = shownData && !isRunning ? shownData.completedAt ?? shownData.createdAt : null;
    // A stopped run did not "analyse" anything: its header says how it ended.
    const endedVerb =
      selectedEntry?.status === HISTORY_STATUS.CANCELLED
        ? 'Cancelled'
        : selectedEntry?.status === HISTORY_STATUS.FAILED
          ? 'Failed'
          : 'Analysed';
    const endedAt = finishedAt ?? (endedVerb !== 'Analysed' ? selectedEntry?.analysis_date ?? null : null);
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b border-border/40 px-4 py-2.5 sm:px-8">
          <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3">
            {selectedEntry || shownData ? (
              <>
                <h1 className="truncate text-base font-semibold text-foreground">{runName}</h1>
                {endedAt && (
                  <span className="text-xs text-muted-foreground">
                    {endedVerb} {timeAgo(endedAt)}
                  </span>
                )}
              </>
            ) : (
              <span className="h-5 w-48 animate-pulse rounded bg-secondary/50" />
            )}
          </div>
          <div role="tablist" aria-label="Analysis" className="flex shrink-0 rounded-xl bg-secondary/60 p-1">
            <button
              type="button"
              role="tab"
              aria-selected={viewTab === 'insights'}
              className={switcherClass(viewTab === 'insights')}
              onClick={() => chooseTab('insights')}
            >
              Insights
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={viewTab === 'user-stories'}
              className={switcherClass(viewTab === 'user-stories')}
              onClick={() => chooseTab('user-stories')}
            >
              User stories
            </button>
          </div>
        </div>

        {(fetchError || storyGenerationNotice || shownData?.status === 'partial') && (
          <div className="shrink-0 space-y-3 px-4 pt-4 sm:px-8">
            {fetchError && (
              <div className="flex items-start gap-3 text-sm text-destructive" role="alert">
                <span className="flex-1">{fetchError}</span>
                <button
                  type="button"
                  onClick={() => {
                    setTopError(null);
                    dispatch(clearError());
                  }}
                  className="shrink-0 text-muted-foreground hover:text-foreground"
                >
                  Dismiss
                </button>
              </div>
            )}
            {storyGenerationNotice &&
              (storyGenerationNotice.kind === 'refused' ? (
                <QuotaNotice
                  what="User stories"
                  quotaKind={storyGenerationNotice.quotaKind}
                  onDismiss={() => dispatch(setStoryGenerationNoticeAction(null))}
                />
              ) : (
                <div className="flex items-start gap-3 text-sm text-muted-foreground" role="status">
                  <span className="flex-1">User stories were not generated: {storyGenerationNotice.message}</span>
                  <button
                    type="button"
                    onClick={() => dispatch(setStoryGenerationNoticeAction(null))}
                    className="shrink-0 text-muted-foreground hover:text-foreground"
                  >
                    Dismiss
                  </button>
                </div>
              ))}
            {shownData?.status === 'partial' && !isRunning && (
              <div className="flex flex-wrap items-center gap-x-3 text-sm text-muted-foreground" data-banner="partial">
                Some comments could not be analysed.
                {canEdit && (
                  <button type="button" disabled={retrying} onClick={() => void handleRetry(shownData.id)} className={linkButton}>
                    {retrying ? 'Retrying…' : 'Retry'}
                  </button>
                )}
              </div>
            )}
          </div>
        )}

        {viewTab === 'insights' ? (
          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-16 pt-5 sm:px-8">{renderInsights()}</div>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col">
            {project ? (
            <UserStoriesTab
              key={storiesTarget.key}
              projectId={projectId}
              project={project}
              analysisRunId={storiesRunId}
              canEdit={canEdit}
              featureNames={featureNames}
              initialScope={storiesTarget.scope}
              initialWorkItemId={storiesTarget.workItemId}
            />
            ) : (
              <div className="m-8 h-64 animate-pulse rounded-2xl border border-border/60 bg-secondary/30" aria-busy="true" />
            )}
          </div>
        )}
      </div>
    );
  };

  if (tab === 'settings') {
    const section = parseSettingsSection(searchParams.get('section')) ?? settingsSection;
    return (
      <div className="relative flex h-full flex-col overflow-hidden bg-background">
        <div className="flex h-12 shrink-0 items-center gap-3 border-b border-border/40 px-4 sm:px-6">
          <button
            type="button"
            onClick={() => chooseTab(noRuns ? 'new' : lastAnalysisTab)}
            className="text-sm text-muted-foreground transition hover:text-foreground"
          >
            ← Analyses
          </button>
          <span className="text-muted-foreground/50" aria-hidden="true">/</span>
          <h1 className="truncate text-sm font-semibold text-foreground">Project settings</h1>
        </div>
        <div className="min-h-0 flex-1">
          <ProjectSettings projectId={projectId} initialSection={section} onSectionChange={setSettingsSection} />
        </div>
      </div>
    );
  }

  return (
    <div className="relative flex h-full flex-col overflow-y-auto bg-background md:flex-row md:overflow-hidden">
      <AnalysisRunList
        projectName={project?.name}
        entries={analysisHistory}
        selectedId={showUpload ? null : selectedAnalysisId}
        isLoading={historyLoading || !historyReady}
        onSelect={handleRunSelect}
        onRename={handleRunRename}
        onDelete={canEdit ? handleRunDelete : undefined}
        onCancel={canEdit ? handleCancelTask : undefined}
        onRetry={canEdit ? (id) => void handleRetry(id) : undefined}
        onNew={canEdit ? openNewAnalysis : undefined}
        newActive={showUpload}
        onOpenSettings={() => openSettings()}
        collapsed={sidebarCollapsed}
        onToggleCollapsed={onStoriesTab ? toggleStoriesSidebar : undefined}
      />
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {showUpload ? (
          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-16 pt-6 sm:px-8">
            <NewAnalysisPanel
              slack={slackAccount ? slack : null}
              slackName={slackAccount?.config?.teamName || slackAccount?.displayName || null}
              integrationsLoading={integrationsLoading && integrationAccounts.length === 0}
              file={topFile}
              onFileChange={(f) => {
                setTopFile(f);
                const invalid = f ? validateUploadFile(f) : null;
                setTopError(invalid);
                setTopErrorIsQuota(false);
              }}
              error={topError}
              errorIsQuota={topErrorIsQuota}
              isAnalysing={isProjectAnalyzing}
              rediscoverFeatures={rediscoverFeatures}
              onRediscoverFeaturesChange={setRediscoverFeatures}
              onAnalyseFile={handleAnalyseFile}
              onOpenSources={() => openSettings('sources')}
            />
          </div>
        ) : (
          renderAnalysis()
        )}
      </div>
    </div>
  );
}
