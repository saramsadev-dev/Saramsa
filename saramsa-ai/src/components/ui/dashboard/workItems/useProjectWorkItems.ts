'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { getApiErrorMessage } from '@/lib/apiRequest';
import * as workItemsApi from '@/lib/workItemsApi';
import type { WorkItem } from '@/types/api';

export type StoryScope = 'analysis' | 'all';

/** Filters of the All analyses scope (the review queue). Empty strings mean "any". */
export type QueueFilters = {
  status?: workItemsApi.WorkItemFilters['status'];
  priority?: workItemsApi.WorkItemFilters['priority'];
  featureKey?: string;
};

export const PAGE_SIZE = 200;

/**
 * The user stories (work items) the tab shows:
 * - `analysis`: every item generated from `analysisRunId` (all its generations);
 * - `all`: the whole project, filtered, one page of 200 at a time (`loadMore`).
 * Reloads when a generation finishes (`isGenerating` goes false).
 */
export function useStoryList({
  projectId,
  scope,
  analysisRunId,
  filters,
  isGenerating,
}: {
  projectId: string;
  scope: StoryScope;
  analysisRunId: string | null;
  filters?: QueueFilters;
  isGenerating: boolean;
}) {
  const [items, setItems] = useState<WorkItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestRef = useRef(0);
  const status = filters?.status;
  const priority = filters?.priority;
  const featureKey = filters?.featureKey;

  const reload = useCallback(async () => {
    const request = ++requestRef.current;
    setError(null);
    try {
      if (scope === 'analysis') {
        const all = analysisRunId ? await workItemsApi.listAllWorkItems(projectId, { analysisRunId }) : [];
        if (request !== requestRef.current) return;
        setItems(all);
        setTotal(all.length);
      } else {
        const page = await workItemsApi.listWorkItems(projectId, { status, priority, featureKey, limit: PAGE_SIZE, offset: 0 });
        if (request !== requestRef.current) return;
        setItems(page.items);
        setTotal(page.total);
      }
    } catch (err) {
      if (request === requestRef.current) setError(getApiErrorMessage(err, 'Could not load the user stories.'));
    } finally {
      if (request === requestRef.current) setLoading(false);
    }
  }, [projectId, scope, analysisRunId, status, priority, featureKey]);

  useEffect(() => {
    setLoading(true);
    setItems([]);
    void reload();
  }, [reload]);

  const wasGenerating = useRef(isGenerating);
  useEffect(() => {
    if (wasGenerating.current && !isGenerating) void reload();
    wasGenerating.current = isGenerating;
  }, [isGenerating, reload]);

  const loadMore = useCallback(async () => {
    if (scope !== 'all' || loadingMore) return;
    const request = requestRef.current;
    setLoadingMore(true);
    try {
      const page = await workItemsApi.listWorkItems(projectId, {
        status,
        priority,
        featureKey,
        limit: PAGE_SIZE,
        offset: items.length,
      });
      if (request !== requestRef.current) return;
      setItems((prev) => {
        const seen = new Set(prev.map((i) => i.id));
        return [...prev, ...page.items.filter((i) => !seen.has(i.id))];
      });
      setTotal(page.total);
    } catch (err) {
      if (request === requestRef.current) setError(getApiErrorMessage(err, 'Could not load more user stories.'));
    } finally {
      setLoadingMore(false);
    }
  }, [scope, loadingMore, projectId, status, priority, featureKey, items.length]);

  /** Replace items with the server's copies. */
  const merge = useCallback((updated: WorkItem[]) => {
    if (updated.length === 0) return;
    const byId = new Map(updated.map((i) => [i.id, i]));
    setItems((prev) => prev.map((i) => byId.get(i.id) ?? i));
  }, []);

  /** Drop items that no longer exist (deleted) or are hidden (merged). */
  const drop = useCallback((ids: string[]) => {
    if (ids.length === 0) return;
    const gone = new Set(ids);
    setItems((prev) => prev.filter((i) => !gone.has(i.id)));
    setTotal((t) => Math.max(0, t - ids.length));
  }, []);

  return { items, total, hasMore: scope === 'all' && items.length < total, loading, loadingMore, error, reload, loadMore, merge, drop };
}

const NO_ITEMS: WorkItem[] = [];
const noop = () => {};
const noopAsync = async () => {};

/**
 * @deprecated The User stories tab loads its own stories (`useStoryList`); this stays only so the
 * Dashboard's old `WorkItemsReview` mount compiles until it mounts `UserStoriesTab`. Loads nothing.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export function useProjectWorkItems(_projectId: string, _isGenerating: boolean) {
  return { items: NO_ITEMS, loading: false, error: null as string | null, reload: noopAsync, merge: noop as (items: WorkItem[]) => void };
}
