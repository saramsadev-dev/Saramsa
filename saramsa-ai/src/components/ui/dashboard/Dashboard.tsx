'use client';

import { useEffect, useState, useMemo, useRef } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import type { AppDispatch, RootState } from '@/store/store';
import {
  ingestFile,
  generateUserStories,
  fetchAnalysisHistory,
  fetchAnalysisById,
  setAnalysisData,
  setDeepAnalysis,
  setLoadedComments,
  clearAnalysisData,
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
  startAnalysisRun,
  loadDatasetComments,
  isRunActive,
  runHistoryStatus,
  runToHistoryEntry,
} from '../../../store/features/analysis/analysisSlice';
import type { AnalysisRunOutcome } from '../../../store/features/analysis/analysisSlice';
import type { AnalysisHistoryEntry } from '../../../store/features/analysis/analysisSlice';
import {
  HISTORY_STATUS,
  isAnalyzingPlaceholder,
  isFetchableAnalysisId,
  makeAnalyzingId,
  AnalysisLifecycleState,
} from '@/lib/analysisConstants';
import {
  selectAnalysisLifecycleState,
  selectIsProjectAnalyzing,
  selectIsViewingActiveAnalysis,
  selectAnalysisDisplayStatus,
  selectIsGeneratingWorkItems,
} from '../../../store/features/analysis/analysisSlice';
import { fetchProjects } from '../../../store/features/projects/projectsSlice';
import { fetchIntegrationAccounts } from '../../../store/features/integrations/integrationsSlice';
import { 
  clearCurrentProjectUserStories,
  setCurrentProjectUserStories,
  fetchUserStoriesByProject
} from '../../../store/features/userStories/userStoriesSlice';


import type { AnalysisData } from '@/types/analysis';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import type { AnalysisRunSummary, Page } from '@/types/api';
import { Check, Loader2, CheckCircle } from 'lucide-react';
import { toast } from 'sonner';
import { UploadPanel } from './UploadPanel';
import { SlackChannelPanel } from './SlackChannelPanel';

import { AnalysisRunList } from './AnalysisRunList';
import { InsightsPanel } from './InsightsPanel';
import { WorkItemsPanel } from './WorkItemsPanel';

// Local interface for the component
interface LocalFeatureSentiment {
  name: string;
  description: string;
  sentiment: {
    positive: number;
    negative: number;
    neutral: number;
  };
  keywords: string[];
  comment_count?: number;
  isEdited?: boolean;
}

interface DashboardProps {
  data?: AnalysisData;
  onProjectSelect?: (projectId: string) => void;
  initialProjectId?: string;
  initialSelectedAnalysisId?: string | null;
  skipBootstrapFetches?: boolean; // when true, parent handles projects/integrations fetching
}

const MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024; // 10MB

function validateSelectedFile(file: File): { isValid: boolean; error?: string } {
  const name = file.name.toLowerCase();
  const isSupported = name.endsWith('.csv')
    || name.endsWith('.xlsx')
    || name.endsWith('.json')
    || name.endsWith('.pdf')
    || name.endsWith('.txt')
    || name.endsWith('.docx');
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

export function DashboardComponent({ data, onProjectSelect, initialProjectId, initialSelectedAnalysisId, skipBootstrapFetches = false }: DashboardProps) {
  const dispatch = useDispatch<AppDispatch>();

  // Define state variables FIRST before using them in selectors
  const [activeView, setActiveView] = useState<'dashboard' | 'user-stories'>('dashboard');
  const [topFile, setTopFile] = useState<File | null>(null);
  const [topError, setTopError] = useState<string | null>(null);
  const [selectedFeatures, setSelectedFeatures] = useState<string[]>([]);
  const [editedKeywords, setEditedKeywords] = useState<{ [key: string]: string[] }>({});
  const [currentProjectId, setCurrentProjectId] = useState<string>("");
  const [personalProjectId] = useState<string>('');
  const [isSwitchingAnalysis, setIsSwitchingAnalysis] = useState<boolean>(false);

  const analysisState = useSelector((state: RootState) => state.analysis);
  const {
    analysisData,
    deepAnalysis,
    selectedAnalysisLoading: loading,
    selectedAnalysisError: error,
    loadedComments,
    // projectId - not used, gets overridden by localStorage version below
    historyLoading,
    selectedAnalysisId,
  } = analysisState;

  const fetchingAnalysisById = loading;

  const latestAnalysis = null;

  // Items stay visible until delete API succeeds.
  const analysisHistory = analysisState.analysisHistory;

  const currentLifecycleState = useSelector((state: RootState) =>
    selectAnalysisLifecycleState(state, selectedAnalysisId)
  );
  const isProjectAnalyzing = useSelector((state: RootState) =>
    selectIsProjectAnalyzing(state, currentProjectId)
  );
  const isViewingActiveAnalysis = useSelector((state: RootState) =>
    selectIsViewingActiveAnalysis(state)
  );
  const displayStatus = useSelector((state: RootState) =>
    selectAnalysisDisplayStatus(state, selectedAnalysisId)
  );
  const isGeneratingWorkItems = useSelector((state: RootState) =>
    selectIsGeneratingWorkItems(state)
  );

  const { projects, loading: projectsLoading } = useSelector((state: RootState) => state.projects);
  const { accounts: integrationAccounts, loading: integrationsLoading } = useSelector((state: RootState) => state.integrations);
  const { user } = useSelector((state: RootState) => state.auth);
  const {
    currentProjectUserStories,
    loading: userStoriesLoading,
  } = useSelector((state: RootState) => state.userStories);

  // Declare all refs at the top to prevent recreation on every render
  const didInitRef = useRef(false);
  const lastProcessedAnalysisIdRef = useRef<string | null>(null);
  const lastHistoryProjectRef = useRef<string | null>(null);
  const initialSelectionAppliedRef = useRef<string | null>(null);
  // Track pending setTimeout ids and the in-flight AbortController for the
  // analysis-switch fetch so we can cancel them on unmount or when the user
  // switches analyses faster than the network. Without this, react throws
  // "Can't perform state update on unmounted component" warnings and the
  // result of an abandoned fetch can overwrite the new selection's data.
  const pendingTimeoutsRef = useRef<number[]>([]);
  const analysisFetchAbortRef = useRef<AbortController | null>(null);
  // Helper: schedule a setTimeout and track its id so the unmount-cleanup
  // effect can clear it. Mirrors setTimeout's signature so call sites stay
  // small.
  const scheduleTimeout = (fn: () => void, ms: number): number => {
    const id = window.setTimeout(() => {
      pendingTimeoutsRef.current = pendingTimeoutsRef.current.filter(t => t !== id);
      fn();
    }, ms);
    pendingTimeoutsRef.current.push(id);
    return id;
  };
  // Unmount cleanup: clear any pending timeouts and abort any in-flight
  // analysis-by-id fetch. Runs once when the component unmounts.
  useEffect(() => {
    return () => {
      for (const id of pendingTimeoutsRef.current) window.clearTimeout(id);
      pendingTimeoutsRef.current = [];
      analysisFetchAbortRef.current?.abort();
      analysisFetchAbortRef.current = null;
    };
  }, []);

  // Hydration sweeper: reconcile in-flight task state against the live task
  // list on mount. Two reconciliations, both single-shot per mount:
  //
  // A) If Redux comes back with a stale `analyzing_*` placeholder (the user
  //    closed the tab before the task completed and the persistor restored
  //    it) AND the matching task is now terminal or missing → dispatch
  //    resolveAnalyzingTask so the loading skeletons release immediately.
  //
  // B) If Redux has NO placeholder (refresh wiped the non-persisted analysis
  //    slice — see store.ts whitelist: ['auth']) BUT the task list still has
  //    a non-terminal task for the current project → re-seed the optimistic
  //    history entry + placeholder + resumeInFlightTask so the "Analyzing..."
  //    tile reappears and the existing polling pipeline takes over. Without
  //    this, an in-progress upload silently vanishes from the UI on refresh
  //    and the user only sees completion after the next refresh.
  const hydrationSweptRef = useRef(false);
  useEffect(() => {
    if (hydrationSweptRef.current) return;
    // Wait until we know the current project; the re-seed in branch B is
    // project-scoped so seeding before currentProjectId resolves would attach
    // to the wrong project (or 'personal' fallback). Branch A doesn't need
    // the project but we run them together.
    if (!currentProjectId) return;
    hydrationSweptRef.current = true;

    // The run id behind an in-flight placeholder row (attached once the run exists).
    const placeholderRunId = isAnalyzingPlaceholder(selectedAnalysisId)
      ? analysisHistory.find(e => e.id === selectedAnalysisId)?.task_id ?? null
      : null;

    (async () => {
      try {
        const resp = await apiRequest('get', endpoints.analysisRuns.list(currentProjectId), { limit: 20 });
        const runs: AnalysisRunSummary[] = (resp.data as Page<AnalysisRunSummary>)?.items ?? [];

        // Branch A: existing-placeholder reconciliation.
        if (placeholderRunId) {
          const match = runs.find(r => r.id === placeholderRunId);
          if (!match || !isRunActive(match.status)) {
            dispatch(resolveAnalyzingTask({
              taskId: placeholderRunId,
              placeholderId: selectedAnalysisId as string,
              historyStatus: match ? runHistoryStatus(match.status) : HISTORY_STATUS.FAILED,
              insightId: match?.id ?? null,
            }));
          }
          // If still queued/running, branch B below re-attaches.
        }

        // Branch B: cold-mount resume of the newest queued/running run.
        const liveRun = runs
          .filter(r => isRunActive(r.status))
          .sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)))[0];

        if (liveRun && liveRun.id !== placeholderRunId) {
          const tempId = makeAnalyzingId(liveRun.id);
          dispatch(prependToHistory({ ...runToHistoryEntry(liveRun), id: tempId }));
          dispatch(setSelectedAnalysisId(tempId));
          // resumeInFlightTask polls to completion then refreshes history
          // (which replaces the placeholder row).
          dispatch(resumeInFlightTask({ taskId: liveRun.id, projectId: currentProjectId }));
        }
      } catch {
        // If the runs list is unreachable, leave state alone; the next poll
        // reconciles.
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId, selectedAnalysisId, dispatch]);

  useEffect(() => {
    if (!initialSelectedAnalysisId) return;
    if (initialSelectionAppliedRef.current === initialSelectedAnalysisId) return;
    dispatch(setSelectedAnalysisId(initialSelectedAnalysisId));
    lastProcessedAnalysisIdRef.current = null;
    initialSelectionAppliedRef.current = initialSelectedAnalysisId;
  }, [dispatch, initialSelectedAnalysisId]);
  const [wordCloudView, setWordCloudView] = useState<'split' | 'advanced'>('split');
  const [resultsTab, setResultsTab] = useState<'insights' | 'workitems'>('insights');

  // Memoize the localStorage-derived projectId and the projects-array lookup
  // for selectedProjectName. Without memoization, both run on every render —
  // the localStorage read is cheap but the projects.find() is a linear scan
  // that would run on every keystroke / hover / state change.
  //
  // Same-tab writes to localStorage 'project_id' originate from this file's
  // own effect, so re-reading when currentProjectId changes covers every
  // meaningful update. Cross-tab writes won't be observed (no 'storage' event
  // subscription) — this read is synchronous.
  const projectId = useMemo(
    () => (typeof window !== 'undefined' ? localStorage.getItem('project_id') : null),
    [currentProjectId]
  );
  const selectedProjectName = useMemo(
    () => projects?.find((p: any) => p.id === (currentProjectId || projectId))?.name,
    [projects, currentProjectId, projectId]
  );
  const slackAccount = useMemo(() => {
    return integrationAccounts.find((account) => account.provider === 'slack');
  }, [integrationAccounts]);
  const slackDisplayName = useMemo(() => {
    if (!slackAccount) return null;
    return slackAccount.config?.teamName || slackAccount.displayName || null;
  }, [slackAccount]);
  // Derived loading states - use state machine instead of scattered flags
  const isTaskListLoading = useMemo(
    () => historyLoading,  // Show loading whenever fetching, even if cached items exist
    [historyLoading]
  );
  const isTaskViewLoading = useMemo(
    () => fetchingAnalysisById || isSwitchingAnalysis || isViewingActiveAnalysis,
    [fetchingAnalysisById, isSwitchingAnalysis, isViewingActiveAnalysis]
  );

  const workItemsPanelLoading = useMemo(
    () => isTaskViewLoading || userStoriesLoading || isGeneratingWorkItems,
    [isTaskViewLoading, userStoriesLoading, isGeneratingWorkItems]
  );
  const selectedPlatform = useMemo((): 'azure' | 'jira' | null => {
    if (!projects || !projects.length) return null;
    const pid = currentProjectId || projectId || '';
    const proj = projects.find((p: any) => p.id === pid);
    const provider = proj?.externalLinks?.[0]?.provider;
    return provider === 'jira' ? 'jira' : provider === 'azure' ? 'azure' : null;
  }, [projects, currentProjectId, projectId]);

  const hasGeneratedWorkItems = useMemo(
    () =>
      Boolean(deepAnalysis?.work_items?.length) ||
      Boolean(currentProjectUserStories?.some((story: any) => story?.work_items?.length)),
    [deepAnalysis, currentProjectUserStories]
  );

  // Use analysis data directly (no cumulative view)
  const activeAnalysisData = analysisData;

  const hasAnalysisResults = useMemo(() => {
    if (!activeAnalysisData?.analysisData) return false;
    const counts = activeAnalysisData.analysisData.counts;
    const features = activeAnalysisData.analysisData.features;
    const positiveKeywords = activeAnalysisData.analysisData.positive_keywords;
    const negativeKeywords = activeAnalysisData.analysisData.negative_keywords;

    const totalComments = counts?.total ?? 0;
    const hasFeatureData = Array.isArray(features) && features.length > 0;
    const hasKeywordData =
      (Array.isArray(positiveKeywords) && positiveKeywords.length > 0) ||
      (Array.isArray(negativeKeywords) && negativeKeywords.length > 0);

    return totalComments > 0 || hasFeatureData || hasKeywordData;
  }, [activeAnalysisData?.analysisData]);

  const analysisProgressUi = useMemo(() => {
    // Only show progress bar when viewing an active analysis
    if (!isViewingActiveAnalysis) {
      return null;
    }

    // Map state machine state to progress UI
    switch (currentLifecycleState) {
      case AnalysisLifecycleState.QUEUED:
        return { label: 'Queued', width: 'w-1/4', tone: 'bg-orange-400/80', text: 'text-orange-600 dark:text-orange-400' };
      case AnalysisLifecycleState.INGESTING:
        return { label: 'Reading file', width: 'w-1/3', tone: 'bg-orange-400/80', text: 'text-orange-600 dark:text-orange-400' };
      case AnalysisLifecycleState.ANALYZING:
        return { label: 'Analyzing feedback', width: 'w-1/2', tone: 'bg-orange-500/80', text: 'text-orange-600 dark:text-orange-400' };
      case AnalysisLifecycleState.SYNTHESIZING:
        return { label: 'Generating insights', width: 'w-2/3', tone: 'bg-orange-500/80', text: 'text-orange-600 dark:text-orange-400' };
      case AnalysisLifecycleState.GENERATING_WORKITEMS:
        return { label: 'Creating work items', width: 'w-3/4', tone: 'bg-orange-600/80', text: 'text-orange-600 dark:text-orange-400' };
      case AnalysisLifecycleState.COMPLETED:
        return { label: 'Completed', width: 'w-full', tone: 'bg-saramsa-brand/80', text: 'text-saramsa-brand' };
      case AnalysisLifecycleState.FAILED:
        return { label: 'Failed', width: 'w-full', tone: 'bg-red-700/80', text: 'text-red-700 dark:text-red-400' };
      case AnalysisLifecycleState.CANCELLED:
        return { label: 'Cancelled', width: 'w-full', tone: 'bg-muted/80', text: 'text-muted-foreground' };
      default:
        return null;
    }
  }, [currentLifecycleState, isViewingActiveAnalysis]);

  const analysisProgressSteps = useMemo(() => {
    const base = [
      { label: 'Ingestion', status: 'idle' as 'idle' | 'running' | 'success' | 'error' },
      { label: 'Processing', status: 'idle' as 'idle' | 'running' | 'success' | 'error' },
      { label: 'Synthesis', status: 'idle' as 'idle' | 'running' | 'success' | 'error' },
      { label: 'User Stories', status: 'idle' as 'idle' | 'running' | 'success' | 'error' },
    ];

    if (!isViewingActiveAnalysis) return base;

    // Map state machine states to stepper status
    switch (currentLifecycleState) {
      case AnalysisLifecycleState.QUEUED:
      case AnalysisLifecycleState.INGESTING:
        base[0].status = 'running';
        break;
      case AnalysisLifecycleState.ANALYZING:
        base[0].status = 'success';
        base[1].status = 'running';
        break;
      case AnalysisLifecycleState.SYNTHESIZING:
        base[0].status = 'success';
        base[1].status = 'success';
        base[2].status = 'running';
        break;
      case AnalysisLifecycleState.GENERATING_WORKITEMS:
        base[0].status = 'success';
        base[1].status = 'success';
        base[2].status = 'success';
        base[3].status = 'running';
        break;
      case AnalysisLifecycleState.COMPLETED:
        base[0].status = 'success';
        base[1].status = 'success';
        base[2].status = 'success';
        base[3].status = hasGeneratedWorkItems ? 'success' : 'idle';
        break;
      case AnalysisLifecycleState.FAILED:
        base[0].status = 'success';
        base[1].status = 'error';
        break;
      case AnalysisLifecycleState.CANCELLED:
        base[0].status = 'idle';
        base[1].status = 'idle';
        break;
    }

    return base;
  }, [currentLifecycleState, hasGeneratedWorkItems, isViewingActiveAnalysis]);


  // Save the edited feature keywords as a new feature-taxonomy version, then
  // start a new analysis run on the same dataset so the results reflect them.
  const handleRegenerateAnalysis = async () => {
    const pid = currentProjectId || projectId || '';
    const datasetId = activeAnalysisData?.datasetId;
    const features = activeAnalysisData?.analysisData?.features ?? [];
    if (!pid || !datasetId || features.length === 0) {
      alert('Select a finished analysis first.');
      return;
    }

    try {
      await apiRequest('put', endpoints.productFeatures.taxonomy(pid), {
        features: features.map((feature) => ({
          key: feature.featureId,
          name: feature.name,
          description: feature.description,
          keywords: editedKeywords[feature.name] ?? feature.keywords,
        })),
      });
      setEditedKeywords({});
    } catch (error) {
      alert(getApiErrorMessage(error, 'Failed to save the feature keywords.'));
      return;
    }

    const tempId = makeAnalyzingId(String(Date.now()));
    dispatch(setAnalysisData(null));
    dispatch(setDeepAnalysis(null));
    dispatch(clearCurrentProjectUserStories());
    dispatch(prependToHistory({
      id: tempId,
      analysis_date: new Date().toISOString(),
      comments_count: activeAnalysisData?.analysisData?.counts?.total ?? 0,
      positive_pct: 0,
      status: 'analyzing',
    }));
    dispatch(setSelectedAnalysisId(tempId));
    try {
      const result = await dispatch(startAnalysisRun({ projectId: pid, datasetId, placeholderId: tempId })).unwrap();
      await applyAnalysisResult(result, tempId);
    } catch (e: any) {
      dispatch(removeFromHistory(tempId));
      dispatch(setSelectedAnalysisId(null));
      setTopError(typeof e === 'string' ? e : getApiErrorMessage(e, 'Analysis failed. Please try again.'));
    }
  };

  // Clear all stored data (comments and analysis)
  const handleClearData = () => {
    if (confirm('Are you sure you want to clear all stored data? This will remove comments and analysis results.')) {
      dispatch(setLoadedComments(null));
      dispatch(clearAnalysisData());
      setEditedKeywords({});
    }
  };

  // Transform features to include edited status
  const transformedFeatures = useMemo(() => {
    if (!activeAnalysisData?.analysisData?.features) return [];

    return activeAnalysisData.analysisData.features.map((feature: any) => ({
      name: feature.name || feature.feature,  // Backend uses "feature" field, fallback to "name"
      description: feature.description || '',
      sentiment: {
        positive: feature.positive || feature.sentiment?.positive || 0,
        negative: feature.negative || feature.sentiment?.negative || 0,
        neutral: feature.neutral || feature.sentiment?.neutral || 0,
      },
      keywords: feature.keywords || [],
      comment_count: feature.comment_count,
      isEdited: editedKeywords[feature.name || feature.feature] !== undefined,
      sample_comments: feature.sample_comments
    })) as LocalFeatureSentiment[];
  }, [activeAnalysisData?.analysisData?.features, editedKeywords]);
  const userStoryFromDeepAnalysis = useMemo(() => {
    if (!deepAnalysis?.work_items || deepAnalysis.work_items.length === 0) {
      return null;
    }

    const derivedId =
      deepAnalysis.id ||
      (deepAnalysis.projectId ? `consolidated_${deepAnalysis.projectId}` : currentProjectId ? `consolidated_${currentProjectId}` : undefined);

    if (!derivedId) {
      return null;
    }

    return {
      id: derivedId,
      type: deepAnalysis.type || 'user_story',
      userId: deepAnalysis.userId,
      projectId: deepAnalysis.projectId || currentProjectId,
      process_template: deepAnalysis.process_template || 'Agile',
      platform: deepAnalysis.platform,
      work_items: deepAnalysis.work_items,
      summary: deepAnalysis.summary,
      comments_count: deepAnalysis.comments_count || 0,
      generated_at: deepAnalysis.createdAt || deepAnalysis.generated_at || new Date().toISOString()
    };
  }, [deepAnalysis]);

  useEffect(() => {
    if (!userStoryFromDeepAnalysis) return;
    if (currentProjectUserStories && currentProjectUserStories.length > 0) return;

    dispatch(setCurrentProjectUserStories([userStoryFromDeepAnalysis]));
  }, [dispatch, userStoryFromDeepAnalysis, currentProjectUserStories]);
  


  // Fetch projects and integration accounts on mount (guard against double-invoke in dev)
  useEffect(() => {
    if (skipBootstrapFetches) return;
    if (didInitRef.current) return;
    didInitRef.current = true;

    // Clear history ref to force fresh fetch (clears stale data from cache)
    lastHistoryProjectRef.current = null;

    // Clear selected analysis to prevent showing stale data during history load
    dispatch(setSelectedAnalysisId(null));

    dispatch(fetchProjects());
    dispatch(fetchIntegrationAccounts());
  }, [dispatch, skipBootstrapFetches]);

  // Fetch analysis history when project changes
  useEffect(() => {
    const pid = currentProjectId || projectId || '';
    console.log('[Dashboard] Project ID:', pid);

    if (!pid || lastHistoryProjectRef.current === pid) return;
    lastHistoryProjectRef.current = pid;

    // Set project ID in Redux state (needed for delete/rename operations)
    console.log('[Dashboard] Setting project ID in Redux:', pid);
    dispatch(setProjectId(pid));

    dispatch(fetchAnalysisHistory({ projectId: pid }));
  }, [currentProjectId, projectId, dispatch]);

  // Load full analysis when a historical run is selected
  // Whenever the selected analysis changes, drop work-item state carried over
  // from the previous analysis. currentProjectUserStories is project-scoped
  // (not analysis-keyed) and WorkItemsPanel renders it as a fallback, so without
  // this a prior run's work items render under a different selected analysis.
  // Safe: a freshly-completed analysis generates its items ~100s AFTER its id
  // becomes selected, so this only ever clears genuinely stale data.
  const prevSelectedAnalysisRef = useRef<string | null>(null);
  useEffect(() => {
    const prev = prevSelectedAnalysisRef.current;
    if (prev && prev !== selectedAnalysisId) {
      dispatch(clearCurrentProjectUserStories());
      dispatch(setDeepAnalysis(null));
    }
    prevSelectedAnalysisRef.current = selectedAnalysisId ?? null;
  }, [selectedAnalysisId, dispatch]);

  useEffect(() => {
    if (!selectedAnalysisId) {
      setIsSwitchingAnalysis(false);
      return;
    }
    // Skip fetch for non-fetchable ids: in-flight `analyzing_` placeholders and
    // synthetic `analysis_<ts>` fallbacks have no backend row, so a fetch can only 404.
    if (!isFetchableAnalysisId(selectedAnalysisId)) {
      setIsSwitchingAnalysis(false);
      return;
    }
    // If the currently loaded analysis already matches, skip fetch
    if (analysisData && (analysisData as any).id === selectedAnalysisId) {
      setIsSwitchingAnalysis(false);
      return;
    }

    // Set switching state and clear previous analysis data immediately to prevent flash of stale content
    setIsSwitchingAnalysis(true);

    // Clear all previous analysis data synchronously to prevent showing stale work items or analysis results
    dispatch(setAnalysisData(null));
    dispatch(clearCurrentProjectUserStories());
    dispatch(setDeepAnalysis(null));

    // Abort any previous in-flight fetch so a slow earlier selection can't
    // overwrite the new one. Critical when users click history entries fast.
    analysisFetchAbortRef.current?.abort();
    const controller = new AbortController();
    analysisFetchAbortRef.current = controller;

    (async () => {
      try {
        const result = await dispatch(fetchAnalysisById({
          analysisId: selectedAnalysisId,
          projectId: currentProjectId || projectId || undefined,
        })).unwrap();
        // If the user switched again before this resolved, drop the result.
        if (controller.signal.aborted) return;
        if (result) {
          dispatch(setAnalysisData(result));
        }
      } catch (error) {
        if (controller.signal.aborted) return;
        console.error('Failed to load analysis:', error);
        // Clear data on error
        dispatch(setAnalysisData(null));
        dispatch(setDeepAnalysis(null));
      } finally {
        if (!controller.signal.aborted) {
          setIsSwitchingAnalysis(false);
        }
      }
    })();
    // Cleanup: if this effect re-runs (user picks a new analysis) abort
    // the previous fetch's resolve path. The unmount-cleanup effect at the
    // top does the same for component teardown.
    return () => {
      controller.abort();
    };
  }, [selectedAnalysisId, dispatch]);

  // Handle project selection
  const handleProjectSelect = (projectId: string) => {
    // If external handler is provided (from route-based component), use it
    if (onProjectSelect) {
      onProjectSelect(projectId);
      return;
    }

    // Clear data synchronously BEFORE updating project ID to prevent flash of stale data.
    // Reset all refs first to prevent stale processing.
    lastProcessedAnalysisIdRef.current = null;
    lastHistoryProjectRef.current = null;

    // Dispatch all clear actions synchronously
    dispatch(clearAnalysisData());
    dispatch(setLoadedComments(null));
    dispatch(clearCurrentProjectUserStories());
    dispatch(setSelectedAnalysisId(null));
    dispatch(setDeepAnalysis(null));

    // Update the project ID after data is cleared. The fetchAnalysisHistory
    // effect (keyed on currentProjectId) loads the new project's data.
    setCurrentProjectId(projectId);
    if (typeof window !== 'undefined') {
      localStorage.setItem('project_id', projectId);
    }
  };

  // Note: Work items are now generated dynamically and stored in deepAnalysis state
  // No need to load from backend as they're created on-demand

  // Handle deep analysis data when it's included in analysis response
  useEffect(() => {
    if (analysisData && analysisData.deepAnalysis && !deepAnalysis) {
      dispatch(setDeepAnalysis(analysisData.deepAnalysis));
    }
  }, [analysisData, deepAnalysis, dispatch]);

  // Load the comment texts of the displayed run's dataset.
  useEffect(() => {
    const pid = currentProjectId || projectId || '';
    const datasetId = analysisData?.datasetId;
    if (loadedComments || !pid || !datasetId) return;
    let cancelled = false;
    loadDatasetComments(pid, datasetId)
      .then((comments) => {
        if (!cancelled) dispatch(setLoadedComments(comments));
      })
      .catch((error) => {
        console.error('Error loading comments:', getApiErrorMessage(error));
      });
    return () => {
      cancelled = true;
    };
  }, [loadedComments, projectId, currentProjectId, personalProjectId, analysisData, dispatch]);



  // Set currentProjectId from initialProjectId prop or localStorage when component mounts
  useEffect(() => {
    if (initialProjectId && !currentProjectId) {
      setCurrentProjectId(initialProjectId);
    } else if (projectId && !currentProjectId && !initialProjectId) {
      setCurrentProjectId(projectId);
    }
  }, [projectId, currentProjectId, initialProjectId]);




  const handleCloudConnect = () => {
    if (typeof window !== 'undefined') {
      window.location.href = '/settings?tab=integrations';
    }
  };

  // Analyze loaded comments using the backend analyze endpoint
  async function handleTopAnalyze() {
    if (!topFile) {
      setTopError('Please select a file first');
      return;
    }
    const validation = validateSelectedFile(topFile);
    if (!validation.isValid) {
      setTopError(validation.error ?? null);
      return;
    }

    // Clear old data BEFORE creating new placeholder to prevent flash of stale content.
    // Always clear (not only when a real analysis was selected) — otherwise starting
    // a run from the new-analysis state leaves the previous results showing under the
    // in-flight progress. NOTE: Don't use clearAnalysisData() - it wipes the history!
    dispatch(setAnalysisData(null));  // Clear only current analysis data
    dispatch(setDeepAnalysis(null));
    dispatch(clearCurrentProjectUserStories());

    const tempId = makeAnalyzingId(String(Date.now()));
    const fileToSubmit = topFile;
    const fileName = fileToSubmit.name;
    const effectiveProjectId = currentProjectId || projectId || undefined;
    if (!effectiveProjectId) {
      setTopError('Select a project first.');
      return;
    }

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
        file_name: fileName,
      }));
      dispatch(setSelectedAnalysisId(tempId));

      const result = await dispatch(ingestFile({
        file: fileToSubmit,
        projectId: effectiveProjectId,
        placeholderId: tempId,
      })).unwrap();

      await applyAnalysisResult(result, tempId);
    } catch (e: any) {
      dispatch(removeFromHistory(tempId));
      // Reset selection: tempId is now an orphaned placeholder. Without this the
      // upload box stays hidden (gated on !selectedAnalysisId) and the user is
      // stranded with only the error banner.
      dispatch(setSelectedAnalysisId(null));
      setTopError(typeof e === 'string' ? e : getApiErrorMessage(e, 'File ingestion failed. Please try again.'));
    }
  }

  // Replaces the optimistic "analyzing..." history entry (`tempId`) with
  // the resolved analysis state.
  async function applyAnalysisResult(result: AnalysisRunOutcome, tempId: string) {
    const { run, analysisData: payload } = result;

    dispatch(replaceInHistory({ oldId: tempId, entry: runToHistoryEntry(run) }));

    if (typeof window !== 'undefined') {
      window.dispatchEvent(new Event('usage-updated'));
    }

    // Swap the selection from the placeholder to the run so the
    // "Analyzing feedback..." banner clears as soon as the run finishes.
    if (isAnalyzingPlaceholder(selectedAnalysisId) || selectedAnalysisId === tempId || selectedAnalysisId === run.id) {
      dispatch(setSelectedAnalysisId(run.id));
      dispatch(setAnalysisData(payload));
    }

    if (result.cancelled) return;

    // Generate work items for every finished analysis, so it still happens
    // when the user has navigated away from this analysis.
    generateWorkItemsFromAnalysis(payload).catch(e => {
      console.error('Background work item generation failed:', e);
    });
  }

  // Generate work items from analysis data
  async function generateWorkItemsFromAnalysis(analysisData: any) {
    try {
      // Use platform derived from selected project (default to Azure for personal workspaces)
      const currentPlatform = selectedPlatform ?? 'azure';
      
      // Ensure we have comments available
      let commentsToUse = loadedComments;
      const effectiveProjectId = currentProjectId || projectId || '';
      if ((!commentsToUse || commentsToUse.length === 0) && effectiveProjectId && analysisData?.datasetId) {
        try {
          commentsToUse = await loadDatasetComments(effectiveProjectId, analysisData.datasetId);
          dispatch(setLoadedComments(commentsToUse));
        } catch (error) {
          console.error('Error loading comments:', getApiErrorMessage(error));
        }
      }
      
      if (!commentsToUse || commentsToUse.length === 0) {
        console.error('❌ No comments available for work item generation');
        return;
      }
      if (currentPlatform === 'jira') {
        // For Jira, follow the same flow as Azure: general analysis -> work items generation
        
        if (commentsToUse && commentsToUse.length > 0) {
          // Step 1: Get Jira project metadata for better work item generation
          let jiraProjectMetadata = null;
          const selectedJiraProjectId = typeof window !== 'undefined' ? localStorage.getItem('jira_selected_project') : null;
          
          if (selectedJiraProjectId) {
            try {
              jiraProjectMetadata = null;
            } catch (e) {
              console.warn('⚠️ Failed to fetch Jira project metadata, proceeding without it:', e);
            }
          }
          
          // Step 2: Generate work items using the analysis data and Jira metadata
          const workItemsResult: any = await dispatch(generateUserStories({
            analysisData,
            comments: commentsToUse, // Use the loaded comments
            platform: 'jira',
            processTemplate: 'Agile', // Default for Jira
            projectId: effectiveProjectId || undefined,
            projectMetadata: jiraProjectMetadata
          })).unwrap();

          // Trigger usage badge refresh after work items generation
          if (typeof window !== 'undefined') {
            window.dispatchEvent(new Event('usage-updated'));
          }

          // Fetch the persisted user stories from the backend after successful generation
          if (effectiveProjectId && user?.id) {
            const formattedProjectId = effectiveProjectId.startsWith('project_') ? effectiveProjectId.replace('project_', '') : effectiveProjectId;
            
            // Add a small delay to ensure the backend has saved the data
            scheduleTimeout(() => {
              dispatch(fetchUserStoriesByProject({
                projectId: formattedProjectId,
                userId: user.id
              }));
            }, 1000);
          }
          
          // Set the generated work items in the store
          if (workItemsResult?.work_items) {
            
            // Structure the data properly for the UserStories component
            // The UserStoryList expects an array of user stories, so we need to wrap the response
            const structuredData = {
              ...(workItemsResult || {}),
              work_items: workItemsResult.work_items,
              work_items_by_feature: workItemsResult.work_items_by_feature,
              summary: workItemsResult.summary
            };
            
            dispatch(setDeepAnalysis(structuredData));
            
            // Also update the userStories state with the proper format
            // The UserStoryList component expects userStories to be an array
            const userStoryFormat = [{
              id: workItemsResult.id,
              type: workItemsResult.type || 'user_story',
              userId: workItemsResult.userId,
              projectId: workItemsResult.projectId,
              platform: workItemsResult.platform,
              work_items: workItemsResult.work_items,
              summary: workItemsResult.summary,
              generated_at: workItemsResult.generated_at,
              success: workItemsResult.success
            }];
            
            // Store in the userStories slice as well for proper display
            // This ensures the UserStoryList component gets the data in the expected format
            
            dispatch(setDeepAnalysis(structuredData));
          } else {
            console.warn('⚠️ No work items in result');
          }
        } else {
        }
      } else {
        // For Azure DevOps, use the existing logic
        const processTemplate = (typeof window !== 'undefined') ? 
          localStorage.getItem('azure_process_template') || 'Agile' : 'Agile';
        
        
        // Check if we have comments and analysis data available
        if (commentsToUse && commentsToUse.length > 0 && analysisData) {
          
          // Use existing analysis data instead of calling analyzeComments again
          
          // Generate work items from the existing analysis data
          const workItemsResult: any = await dispatch(generateUserStories({
            analysisData: analysisData,
            comments: commentsToUse,
            platform: (currentPlatform as 'azure' | 'jira') ?? 'azure',
            processTemplate,
            projectId: effectiveProjectId || undefined
          })).unwrap();

          // Trigger usage badge refresh after work items generation
          if (typeof window !== 'undefined') {
            window.dispatchEvent(new Event('usage-updated'));
          }

          if (workItemsResult?.work_items && workItemsResult.work_items.length > 0) {
            // Structure the data properly for the UserStories component
            const structuredData = {
              ...(workItemsResult || {}),
              work_items: workItemsResult.work_items,
              work_items_by_feature: workItemsResult.work_items_by_feature,
              summary: workItemsResult.summary
            };
            
            dispatch(setDeepAnalysis(structuredData));
            
            // Fetch the persisted user stories from the backend after successful generation
            if (effectiveProjectId && user?.id) {
              const formattedProjectId = effectiveProjectId.startsWith('project_') ? effectiveProjectId.replace('project_', '') : effectiveProjectId;
              
              // Add a small delay to ensure the backend has saved the data
              scheduleTimeout(() => {
                dispatch(fetchUserStoriesByProject({
                  projectId: formattedProjectId,
                  userId: user.id
                }));
              }, 1000);
            }
          } else {
            console.warn('No work items generated from analysis');
          }
        } else {
          
          // Fallback to old method using analysis data
          const workItemsResult: any = await dispatch(generateUserStories({
            analysisData,
            comments: commentsToUse,
            platform: (currentPlatform as 'azure' | 'jira') ?? 'azure',
            processTemplate,
            projectId: effectiveProjectId || undefined
          })).unwrap();

          // Trigger usage badge refresh after work items generation
          if (typeof window !== 'undefined') {
            window.dispatchEvent(new Event('usage-updated'));
          }

          // Set the generated work items in the store
          if (workItemsResult?.work_items) {
            // Structure the data properly for the UserStories component
            const structuredData = {
              ...(workItemsResult || {}),
              work_items: workItemsResult.work_items,
              work_items_by_feature: workItemsResult.work_items_by_feature,
              summary: workItemsResult.summary
            };
            dispatch(setDeepAnalysis(structuredData));
            
            // Fetch the persisted user stories from the backend after fallback generation
            if (effectiveProjectId && user?.id) {
              const formattedProjectId = effectiveProjectId.startsWith('project_') ? effectiveProjectId.replace('project_', '') : effectiveProjectId;
              
              // Add a small delay to ensure the backend has saved the data
              scheduleTimeout(() => {
                dispatch(fetchUserStoriesByProject({
                  projectId: formattedProjectId,
                  userId: user.id
                }));
              }, 1000);
            }
          }
        }
      }
      
    } catch (e: any) {
      console.error('❌ Error generating work items:', e);
      
      // Show error to user for better debugging
      const errorMessage = typeof e === 'string' ? e : e?.message || 'Unknown error occurred';
      console.error('❌ Work item generation failed:', errorMessage);
      
      // You can uncomment this to show errors to users:
      // alert(`Work item generation failed: ${errorMessage}`);
    } finally {
      // Fetch the persisted user stories from the backend after generation
      const effectiveProjectId = currentProjectId || personalProjectId;
      if (effectiveProjectId && user?.id) {
        const formattedProjectId = effectiveProjectId.startsWith('project_') ? effectiveProjectId.replace('project_', '') : effectiveProjectId;
        
        // Add a small delay to ensure the backend has saved the data
        scheduleTimeout(() => {
          dispatch(fetchUserStoriesByProject({
            projectId: formattedProjectId,
            userId: user.id
          }));
        }, 1000);
      }
    }
  }

  // Prepare chart data
  const sentimentData = [
    { name: 'Positive', value: activeAnalysisData?.analysisData?.overall?.positive ?? 0 },
    { name: 'Negative', value: activeAnalysisData?.analysisData?.overall?.negative ?? 0 },
    { name: 'Neutral', value: activeAnalysisData?.analysisData?.overall?.neutral ?? 0 }
  ];

  const featureSentimentData = (activeAnalysisData?.analysisData?.features || []).map((feature: any) => ({
    name: feature.name || feature.feature,
    positive: feature.sentiment.positive,
    negative: feature.sentiment.negative,
    neutral: feature.sentiment.neutral,
    description: feature.description || '',
    keywords: feature.keywords || [],
    comment_count: feature.comment_count
  }));


  // Top-3 feature-level sentiment names, used as the Positive/Negative
  // Comments card descriptions below. Replaces a duplicated generic
  // "Comments with positive/negative sentiment" line (removed, then left the
  // two cards shorter than "Total Comments" since only that one still had a
  // description) with the actual top features driving each sentiment.
  const topPositiveFeatureNames = [...featureSentimentData]
    .sort((a: any, b: any) => (b.positive ?? 0) - (a.positive ?? 0))
    .map((f: any) => f.name)
    .filter(Boolean)
    .slice(0, 3);
  const topNegativeFeatureNames = [...featureSentimentData]
    .sort((a: any, b: any) => (b.negative ?? 0) - (a.negative ?? 0))
    .map((f: any) => f.name)
    .filter(Boolean)
    .slice(0, 3);

  const metrics = [
    {
      title: "Total Comments",
      value: String(activeAnalysisData?.analysisData?.counts?.total ?? 0),
      color: "blue" as const,
      description: "Comments analyzed in current file"
    },
    {
      title: "Positive Comments",
      value: String(activeAnalysisData?.analysisData?.counts?.positive ?? 0),
      color: "green" as const,
      description: topPositiveFeatureNames.length
        ? `Top: ${topPositiveFeatureNames.join(', ')}`
        : undefined,
    },
    {
      title: "Negative Comments",
      value: String(activeAnalysisData?.analysisData?.counts?.negative ?? 0),
      color: "red" as const,
      description: topNegativeFeatureNames.length
        ? `Top: ${topNegativeFeatureNames.join(', ')}`
        : undefined,
    }
  ];

  const selectedEntry = analysisHistory.find(e => e.id === selectedAnalysisId);

  const handleRunSelect = (id: string) => {
    // Clear current data to prevent stale data showing
    if (selectedAnalysisId !== id) {
      setIsSwitchingAnalysis(true);
      // Reset processing ref to allow fresh load
      lastProcessedAnalysisIdRef.current = null;
    }
    dispatch(setSelectedAnalysisId(id));
  };

  // Deselect the current run to return to the upload / "new analysis" state.
  // setSelectedAnalysisId(null) clears the analysis-slice display fields
  // (analysisData/deepAnalysis/loadedComments); the user stories live in a
  // separate slice, so clear those explicitly.
  const handleNewAnalysis = () => {
    dispatch(setSelectedAnalysisId(null));
    dispatch(clearCurrentProjectUserStories());
    setTopFile(null);
    setTopError(null);
  };

  const handleRunRename = async (id: string, name: string) => {
    try {
      await dispatch(renameAnalysisRun({ analysisId: id, newName: name })).unwrap();
    } catch (err: any) {
      console.error('Failed to rename analysis run:', err);
      alert(typeof err === 'string' ? err : 'Failed to rename analysis run.');
    }
  };

  const handleRunDelete = async (id: string) => {
    try {
      await dispatch(deleteAnalysisRun(id)).unwrap();
    } catch (err: any) {
      console.error('Failed to delete analysis:', err);
      alert(typeof err === 'string' ? err : 'Failed to delete analysis.');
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
    try {
      await dispatch(retriggerAnalysis({ analysisId: id, projectId: currentProjectId })).unwrap();
    } catch (err: any) {
      console.error('Failed to retrigger analysis:', err);
      alert(typeof err === 'string' ? err : 'Failed to re-run analysis.');
    }
  };

  // Show loader while:
  // - projects are still loading (initial load only)
  // Note: We don't show full-screen loader for analysis loading anymore
  // Analysis loading is handled within the dashboard section
  if (projectsLoading && projects.length === 0) {
    return (
      <div className="h-full overflow-hidden bg-secondary/40 dark:bg-background">
        {/* Main Content */}
        <main className="p-6">
          <div className="max-w-7xl mx-auto space-y-6">
            {/* Navigation */}
            <div className="flex items-center justify-between">
              {/* Navigation Tabs - Inlined */}
              <div className="flex bg-secondary/60 rounded-xl p-1">
                <button
                  onClick={() => setActiveView('dashboard')}
                  className={`px-4 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${
                    activeView === 'dashboard' 
                      ? 'bg-background/90 text-foreground shadow-sm' 
                      : 'text-muted-foreground hover:text-foreground'
                  }`}
                >
                  Dashboard
                </button>
                <button
                  onClick={() => setActiveView('user-stories')}
                  className={`px-4 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${
                    activeView === 'user-stories' 
                      ? 'bg-background/90 text-foreground shadow-sm' 
                      : 'text-muted-foreground hover:text-foreground'
                  }`}
                >
                  User Stories
                </button>
              </div>
            </div>

            {activeView === 'dashboard' ? (
              <>
                {/* Upload Panel */}
                <UploadPanel
                  dbProjectId={currentProjectId}
                  topFile={topFile}
                  topError={error || topError}
                  loadedComments={loadedComments}
                  topUploading={isProjectAnalyzing}
                  integrationsLoading={integrationsLoading}
                  slackConnected={!!slackAccount}
                  slackDisplayName={slackDisplayName}
                  onFileSelect={setTopFile}
                  onAnalyze={handleTopAnalyze}
                  onCloudConnect={handleCloudConnect}
                  isAnalyzing={isProjectAnalyzing}
                />
                {slackAccount && currentProjectId && (
                  <SlackChannelPanel
                    projectId={currentProjectId}
                    slackAccountId={slackAccount.id}
                    slackDisplayName={slackDisplayName}
                  />
                )}
              </>
            ) : activeView === 'user-stories' ? (
              /* User Stories View Loading */
              <div className="bg-card/80 rounded-2xl border border-border/60 p-6">
                <div className="animate-pulse">
                  <div className="h-6 bg-muted rounded w-1/4 mb-4"></div>
                  <div className="space-y-3">
                    {[1, 2, 3].map((i) => (
                      <div key={i} className="h-16 bg-muted rounded"></div>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              /* Jira Integration View Loading */
              <div className="bg-card/80 rounded-2xl border border-border/60 p-6">
                <div className="animate-pulse">
                  <div className="h-6 bg-muted rounded w-1/4 mb-4"></div>
                  <div className="space-y-3">
                    {[1, 2, 3].map((i) => (
                      <div key={i} className="h-16 bg-muted rounded"></div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>
        </main>
      </div>
    );
  }

  return (
    <div className="h-full flex flex-col overflow-hidden bg-secondary/40 dark:bg-background">
      {/* Tabs + Panels in one seamless column */}
      <div className="w-full flex flex-col flex-1 min-h-0">
        {/* Two-Panel Layout */}
        <div className="flex gap-6 items-stretch flex-1 min-h-0">
          {/* Left Panel - Tasks */}
          <AnalysisRunList
            entries={analysisHistory}
            selectedId={selectedAnalysisId}
            isLoading={isTaskListLoading}
            onSelect={handleRunSelect}
            onRename={handleRunRename}
            onDelete={handleRunDelete}
            onCancel={handleCancelTask}
            onRetry={handleRetry}
            onNew={handleNewAnalysis}
            projectName={selectedProjectName}
          />

          {/* Right Panel - Upload + Task Details */}
          <main className="flex-1 min-w-0 space-y-6 overflow-y-auto pr-2 scrollbar-thin">
            {/* Upload + Slack panels belong ONLY to the "new analysis" state
                (nothing selected). They are hidden while a run is in flight and
                while viewing an existing analysis, so the results below never sit
                under the upload box. Start a new run via "New analysis" in the list. */}
            {!selectedAnalysisId && (
              <div className="w-full">
                <UploadPanel
                  dbProjectId={currentProjectId}
                  topFile={topFile}
                  topError={error || topError}
                  loadedComments={loadedComments}
                  topUploading={isProjectAnalyzing}
                  integrationsLoading={integrationsLoading}
                  slackConnected={!!slackAccount}
                  slackDisplayName={slackDisplayName}
                  onFileSelect={setTopFile}
                  onAnalyze={handleTopAnalyze}
                  onCloudConnect={handleCloudConnect}
                  isAnalyzing={isProjectAnalyzing}
                />
                {slackAccount && currentProjectId && (
                  <SlackChannelPanel
                    projectId={currentProjectId}
                    slackAccountId={slackAccount.id}
                    slackDisplayName={slackDisplayName}
                  />
                )}
              </div>
            )}

            <>
              {/* Dismissible error banner above results */}
              {(error || topError) && (
                <div className="flex items-center justify-between gap-4 p-4 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-xl">
                  <p className="text-sm text-red-700 dark:text-red-300 flex-1">
                    {error || topError}
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      setTopError(null);
                      dispatch(clearError());
                    }}
                    className="shrink-0 p-2 text-red-600 dark:text-red-400 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg transition-colors"
                    aria-label="Dismiss error"
                  >
                    <span className="text-lg leading-none">×</span>
                  </button>
                </div>
              )}

              {/* Results (progress + tabs + panels) render only when a run is
                  selected or in flight. In the new-analysis state nothing is
                  selected, so this stays hidden and only the upload box shows. */}
              {selectedAnalysisId && (
              <div id="analysis-results-section" className="space-y-6">
              {analysisProgressUi && (
                <div className="rounded-xl border border-border/60 bg-card/80 p-3 transition-all duration-300">
                  <div className="mb-2 flex items-center justify-between text-xs">
                    <span className="font-medium text-foreground">Analysis Progress</span>
                    <span className={`${analysisProgressUi.text} transition-colors duration-300`}>
                      {analysisProgressUi.label}
                    </span>
                  </div>
                  <div className="mt-3 grid grid-cols-4 items-start gap-2">
                    {analysisProgressSteps.map((step, idx) => (
                      <div key={step.label} className="relative flex flex-col items-center text-center">
                        {idx < analysisProgressSteps.length - 1 && (
                          <div
                            className={`absolute left-[calc(50%+12px)] top-[10px] h-[2px] w-[calc(100%-24px)] transition-colors duration-300 ${
                              step.status === 'success'
                                ? 'bg-orange-500/60'
                                : 'bg-border/70'
                            }`}
                          />
                        )}
                        <div
                          className={`z-10 h-5 w-5 rounded-full border transition-all duration-300 ${
                            step.status === 'success'
                              ? 'border-orange-500/60 bg-orange-500/80'
                              : step.status === 'running'
                              ? 'border-orange-400/60 bg-orange-400/80'
                              : step.status === 'error'
                              ? 'border-red-700/60 bg-red-700/80'
                              : 'border-border/70 bg-background'
                          } flex items-center justify-center`}
                        >
                          {step.status === 'success' && <Check className="h-3 w-3 text-white" />}
                          {step.status === 'running' && <Loader2 className="h-3 w-3 animate-spin text-white" />}
                        </div>
                        <span
                          className={`mt-1 text-[10px] font-medium transition-colors duration-300 ${
                            step.status === 'success'
                              ? 'text-orange-600 dark:text-orange-400'
                              : step.status === 'running'
                              ? 'text-orange-500 dark:text-orange-400'
                              : step.status === 'error'
                              ? 'text-red-700 dark:text-red-400'
                              : 'text-muted-foreground'
                          }`}
                        >
                          {step.label}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="flex w-full min-w-0 justify-end py-1">
                <div
                  role="tablist"
                  aria-label="Analysis results"
                  className="flex w-fit shrink-0 rounded-xl bg-secondary/60 p-1"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={resultsTab === 'insights'}
                    id="tab-insights"
                    aria-controls="panel-insights"
                    onClick={() => setResultsTab('insights')}
                    className={`rounded-lg px-4 py-2 text-sm font-medium transition-all duration-200 ${
                      resultsTab === 'insights'
                        ? 'bg-background/90 text-foreground shadow-sm'
                        : 'text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    Insights
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={resultsTab === 'workitems'}
                    id="tab-workitems"
                    aria-controls="panel-workitems"
                    onClick={() => setResultsTab('workitems')}
                    className={`rounded-lg px-4 py-2 text-sm font-medium transition-all duration-200 ${
                      resultsTab === 'workitems'
                        ? 'bg-background/90 text-foreground shadow-sm'
                        : 'text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    User stories
                  </button>
                </div>
              </div>

              {resultsTab === 'insights' && (
                <InsightsPanel
                  isSwitchingAnalysis={isSwitchingAnalysis}
                  isTaskViewLoading={isTaskViewLoading}
                  analysisProgressUi={analysisProgressUi}
                  hasAnalysisResults={hasAnalysisResults}
                  isAnalyzing={isViewingActiveAnalysis}
                  selectedAnalysisId={selectedAnalysisId}
                  metrics={metrics}
                  transformedFeatures={transformedFeatures}
                  selectedFeatures={selectedFeatures}
                  setSelectedFeatures={setSelectedFeatures}
                  handleRegenerateAnalysis={handleRegenerateAnalysis}
                  editedKeywords={editedKeywords}
                  loadedComments={loadedComments}
                  currentProjectId={currentProjectId}
                  latestAnalysis={latestAnalysis}
                  featureSentimentData={featureSentimentData}
                  sentimentData={sentimentData}
                  wordCloudView={wordCloudView}
                  activeAnalysisData={activeAnalysisData}
                />
              )}
              {resultsTab === 'workitems' && (
                <WorkItemsPanel
                  workItemsPanelLoading={workItemsPanelLoading}
                  isGeneratingUserStories={isGeneratingWorkItems}
                  userStoriesLoading={userStoriesLoading}
                  isTaskViewLoading={isTaskViewLoading}
                  loading={loading}
                  selectedPlatform={selectedPlatform}
                  currentProjectId={currentProjectId}
                  personalProjectId={personalProjectId}
                  projectId={projectId}
                  user={user}
                  loadedComments={loadedComments}
                  deepAnalysis={deepAnalysis}
                  currentProjectUserStories={currentProjectUserStories}
                  analysisData={analysisData}
                  dispatch={dispatch}
                />
              )}
              </div>
              )}
            </>

          </main>
        </div>
      </div>
    </div>
  );
}



