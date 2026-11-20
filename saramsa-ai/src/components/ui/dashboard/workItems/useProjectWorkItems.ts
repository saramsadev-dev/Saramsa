'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { getApiErrorMessage } from '@/lib/apiRequest';
import * as workItemsApi from '@/lib/workItemsApi';
import type { WorkItem } from '@/types/api';

/** Every work item of the project (merged ones excluded by the API), reloaded after a generation. */
export function useProjectWorkItems(projectId: string, isGenerating: boolean) {
  const [items, setItems] = useState<WorkItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const requestRef = useRef(0);

  const reload = useCallback(async () => {
    const request = ++requestRef.current;
    setError(null);
    try {
      const all = await workItemsApi.listAllWorkItems(projectId);
      if (request === requestRef.current) setItems(all);
    } catch (err) {
      if (request === requestRef.current) setError(getApiErrorMessage(err, 'Could not load the work items.'));
    } finally {
      if (request === requestRef.current) setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    setLoading(true);
    void reload();
  }, [reload]);

  const wasGenerating = useRef(isGenerating);
  useEffect(() => {
    if (wasGenerating.current && !isGenerating) void reload();
    wasGenerating.current = isGenerating;
  }, [isGenerating, reload]);

  /** Replace items with the server's copies. */
  const merge = useCallback((updated: WorkItem[]) => {
    if (updated.length === 0) return;
    const byId = new Map(updated.map((i) => [i.id, i]));
    setItems((prev) => prev.map((i) => byId.get(i.id) ?? i));
  }, []);

  return { items, loading, error, reload, merge };
}
