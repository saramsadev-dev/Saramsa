'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import type { AppDispatch, RootState } from '@/store/store';
import {
  createFeedbackSource,
  deleteFeedbackSource,
  fetchFeedbackSources,
  fetchSlackChannels,
  syncFeedbackSource,
} from '@/store/features/integrations/integrationsSlice';
import { fetchAnalysisHistory, setSelectedAnalysisId, watchRun } from '@/store/features/analysis/analysisSlice';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import { notifyAnalysisStarted } from '@/lib/analysisActivity';
import { isQuotaExceeded } from '@/lib/quota';
import type { AnalysisRun, FeedbackSource } from '@/types/api';

const SYNC_POLL_INTERVAL_MS = 2000;
const SYNC_TIMEOUT_MS = 5 * 60 * 1000;

/**
 * The project's Slack feedback channels, and "sync then analyse": each linked channel's
 * messages are synced into its dataset, then ONE analysis run starts over every synced dataset
 * (`datasetIds`). The backend generates the run's user stories when it finishes.
 */
export function useSlackFeedback(projectId: string, slackAccountId: string | null, onStarted: (runId: string) => void) {
  const dispatch = useDispatch<AppDispatch>();
  const { slackChannels, feedbackSources, fetchingChannels, fetchingSources, creatingSource } = useSelector(
    (state: RootState) => state.integrations,
  );
  const [selected, setSelected] = useState<Map<string, string>>(new Map());
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  /** An analysis couldn't start because the monthly AI token budget is used up. */
  const [quotaExceeded, setQuotaExceeded] = useState(false);

  const sources = useMemo(
    () => feedbackSources.filter((s) => s.provider === 'slack' && s.integrationAccountId === slackAccountId),
    [feedbackSources, slackAccountId],
  );

  useEffect(() => {
    if (slackAccountId) dispatch(fetchSlackChannels({ accountId: slackAccountId }));
  }, [dispatch, slackAccountId]);

  useEffect(() => {
    if (projectId && slackAccountId) dispatch(fetchFeedbackSources({ projectId }));
  }, [dispatch, projectId, slackAccountId]);

  // The channel picker starts from the linked channels.
  const sourceSignature = sources.map((s) => s.channelId).join(',');
  const resetSelection = () => setSelected(new Map(sources.map((s) => [s.channelId, s.channelName])));
  useEffect(() => {
    resetSelection();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceSignature]);

  const isMountedRef = useRef(true);
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const toggle = (id: string, name: string) =>
    setSelected((prev) => {
      const next = new Map(prev);
      if (next.has(id)) next.delete(id);
      else next.set(id, name);
      return next;
    });

  /** Wait until a queued sync finished: `lastSyncedAt` or `lastSyncError` changed. */
  const waitForSync = async (before: FeedbackSource): Promise<FeedbackSource | null> => {
    const startedAt = Date.now();
    while (Date.now() - startedAt < SYNC_TIMEOUT_MS) {
      if (!isMountedRef.current) return null;
      await new Promise((resolve) => setTimeout(resolve, SYNC_POLL_INTERVAL_MS));
      const res = await apiRequest('get', endpoints.feedback.source(projectId, before.id));
      const current = res.data as FeedbackSource;
      if (
        current.lastSyncedAt !== before.lastSyncedAt ||
        (current.lastSyncError && current.lastSyncError !== before.lastSyncError)
      ) {
        return current;
      }
    }
    return null;
  };

  const syncAndAnalyse = async (targets: FeedbackSource[]) => {
    if (targets.length === 0) return;
    setQuotaExceeded(false);
    setStatus(targets.length === 1 ? 'Syncing Slack messages…' : `Syncing ${targets.length} Slack channels…`);
    const synced: FeedbackSource[] = [];
    const errors: string[] = [];
    for (const source of targets) {
      const result = await dispatch(syncFeedbackSource({ projectId, sourceId: source.id }));
      if (!syncFeedbackSource.fulfilled.match(result)) {
        errors.push(`#${source.channelName}: ${result.payload || 'failed to start sync'}`);
        continue;
      }
      const after = await waitForSync(source);
      if (!isMountedRef.current) return;
      if (!after) errors.push(`#${source.channelName}: sync timed out`);
      else if (after.lastSyncError && after.lastSyncedAt === source.lastSyncedAt)
        errors.push(`#${source.channelName}: ${after.lastSyncError}`);
      else synced.push(after);
    }
    dispatch(fetchFeedbackSources({ projectId }));
    if (synced.length === 0) {
      setStatus(errors.join('; ') || 'Slack sync failed.');
      return;
    }

    setStatus('Starting analysis…');
    let run: AnalysisRun;
    try {
      // One combined analysis of every synced channel; the backend generates its user stories.
      const res = await apiRequest('post', endpoints.analysisRuns.create(projectId), {
        datasetIds: synced.map((s) => s.datasetId),
      });
      run = res.data as AnalysisRun;
      notifyAnalysisStarted();
    } catch (error) {
      if (isQuotaExceeded(error)) setQuotaExceeded(true);
      setStatus(getApiErrorMessage(error, 'The analysis failed to start.'));
      return;
    }
    if (!isMountedRef.current) return;
    await dispatch(fetchAnalysisHistory({ projectId }));
    setStatus(errors.length > 0 ? `Some channels were left out: ${errors.join('; ')}` : null);
    dispatch(setSelectedAnalysisId(run.id));
    void dispatch(watchRun({ projectId, runId: run.id }));
    onStarted(run.id);
  };

  /** Link the picked channels (unlinking the rest), then sync and analyse them. */
  const analyse = async () => {
    setBusy(true);
    try {
      const ids = new Set(selected.keys());
      for (const source of sources) {
        if (!ids.has(source.channelId)) await dispatch(deleteFeedbackSource({ projectId, sourceId: source.id }));
      }
      const kept = sources.filter((s) => ids.has(s.channelId));
      const linked = new Set(kept.map((s) => s.channelId));
      const created: FeedbackSource[] = [];
      for (const [channelId, channelName] of Array.from(selected.entries())) {
        if (linked.has(channelId) || !slackAccountId) continue;
        const result = await dispatch(
          createFeedbackSource({ projectId, integrationAccountId: slackAccountId, channelId, channelName }),
        );
        if (createFeedbackSource.fulfilled.match(result)) created.push(result.payload);
        else setStatus(result.payload || `Failed to link #${channelName}.`);
      }
      await syncAndAnalyse([...kept, ...created]);
    } catch (error) {
      setStatus(getApiErrorMessage(error, 'Slack sync failed.'));
    } finally {
      if (isMountedRef.current) setBusy(false);
    }
  };

  return {
    channels: slackChannels,
    sources,
    selected,
    toggle,
    resetSelection,
    loading: fetchingChannels || fetchingSources,
    busy: busy || creatingSource,
    status,
    quotaExceeded,
    analyse,
  };
}

export type SlackFeedback = ReturnType<typeof useSlackFeedback>;
