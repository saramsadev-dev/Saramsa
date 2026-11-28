'use client';

import { useEffect, useState } from 'react';
import { getApiErrorMessage } from '@/lib/apiRequest';
import { listAllWorkItems, listUserStories } from '@/lib/workItemsApi';
import type { WorkItem } from '@/types/api';

export type StoryStatusLabel = 'Draft' | 'Sent' | 'Snoozed' | 'Removed';

/** How a user story reads in the Insights tab; merged stories are not shown. */
export function storyStatusLabel(item: WorkItem): StoryStatusLabel | null {
  if (item.status === 'merged') return null;
  if (item.status === 'dismissed') return 'Removed';
  if (item.pushStatus === 'pushed') return 'Sent';
  if (item.status === 'snoozed') return 'Snoozed';
  return 'Draft';
}

type State = { key: string; items: WorkItem[]; loading: boolean; error: string | null };

/**
 * The user stories generated from this analysis run for one feature.
 *
 * `GET /work-items?featureKey=` is project-wide (there is no analysisRunId
 * filter yet), so the items are narrowed to the generations of this run
 * (`GET /user-stories?analysisRunId=`). Fetched only while `enabled`.
 */
export function useFeatureUserStories(projectId: string, runId: string, featureKey: string, enabled: boolean) {
  const key = `${projectId}|${runId}|${featureKey}`;
  const [state, setState] = useState<State>({ key: '', items: [], loading: false, error: null });

  useEffect(() => {
    if (!enabled || !projectId || !runId || !featureKey) return;
    let cancelled = false;
    setState({ key, items: [], loading: true, error: null });
    Promise.all([listUserStories(projectId, { analysisRunId: runId, limit: 200 }), listAllWorkItems(projectId, { featureKey })])
      .then(([stories, items]) => {
        if (cancelled) return;
        const fromRun = new Set(stories.items.map((s) => s.id));
        const visible = items.filter((w) => fromRun.has(w.userStoryId) && storyStatusLabel(w) !== null);
        setState({ key, items: visible, loading: false, error: null });
      })
      .catch((err) => {
        if (!cancelled) setState({ key, items: [], loading: false, error: getApiErrorMessage(err) });
      });
    return () => {
      cancelled = true;
    };
  }, [key, enabled, projectId, runId, featureKey]);

  const current = state.key === key ? state : { key, items: [], loading: enabled, error: null };
  return { items: current.items, loading: current.loading, error: current.error };
}
