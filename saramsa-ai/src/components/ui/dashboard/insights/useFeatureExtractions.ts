'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import type { Extraction, Page } from '@/types/api';
import type { Tone } from './insightsUi';

export const EXTRACTIONS_PAGE_SIZE = 20;

type State = {
  key: string;
  items: Extraction[];
  /** Null until the first page arrived. */
  total: number | null;
  loading: boolean;
  error: string | null;
};

const empty = (key: string): State => ({ key, items: [], total: null, loading: false, error: null });

/**
 * The comments of one feature with one sentiment, paged from
 * `GET …/analysis-runs/{runId}/extractions?feature=&sentiment=&limit=&offset=`.
 * Nothing is fetched until `loadMore` is first called; each call appends the next page.
 */
export function useFeatureExtractions(
  projectId: string,
  runId: string,
  feature: string,
  sentiment: Tone,
  pageSize = EXTRACTIONS_PAGE_SIZE,
) {
  const key = `${projectId}|${runId}|${feature}|${sentiment}`;
  const [state, setState] = useState<State>(() => empty(key));
  const current = state.key === key ? state : empty(key);
  const keyRef = useRef(key);
  keyRef.current = key;
  const loadingRef = useRef(false);

  useEffect(() => {
    loadingRef.current = false;
  }, [key]);

  const offset = current.items.length;
  const loadMore = useCallback(async () => {
    if (loadingRef.current) return;
    loadingRef.current = true;
    setState((s) => ({ ...(s.key === key ? s : empty(key)), loading: true, error: null }));
    try {
      const res = await apiRequest('get', endpoints.analysisRuns.extractions(projectId, runId), {
        feature,
        sentiment,
        isFeedback: true,
        limit: pageSize,
        offset,
      });
      const page = res.data as Page<Extraction>;
      if (keyRef.current !== key) return;
      setState((s) => {
        const base = s.key === key ? s : empty(key);
        return { ...base, items: [...base.items, ...page.items], total: page.total, loading: false };
      });
    } catch (err) {
      if (keyRef.current !== key) return;
      setState((s) => ({ ...(s.key === key ? s : empty(key)), loading: false, error: getApiErrorMessage(err) }));
    } finally {
      if (keyRef.current === key) loadingRef.current = false;
    }
  }, [key, projectId, runId, feature, sentiment, pageSize, offset]);

  const hasMore = current.total === null || current.items.length < current.total;
  return { ...current, loaded: current.total !== null, hasMore, loadMore };
}
