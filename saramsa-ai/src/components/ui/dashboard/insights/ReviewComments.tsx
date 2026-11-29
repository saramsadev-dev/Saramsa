'use client';

import { useEffect, useState } from 'react';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import type { Extraction, Page } from '@/types/api';
import { card } from './insightsUi';

type Mode = 'skipped' | 'unmapped';

/** Comments excluded from the results or not matched to a feature, fetched only on request. */
export function ReviewComments({ projectId, runId, mode, onClose }: {
  projectId: string; runId: string; mode: Mode; onClose: () => void;
}) {
  const [items, setItems] = useState<Extraction[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const limit = 20;
  useEffect(() => {
    let active = true;
    setLoading(true); setError(null);
    apiRequest('get', endpoints.analysisRuns.extractions(projectId, runId), {
      ...(mode === 'skipped' ? { isFeedback: false } : { isFeedback: true, feature: 'none' }),
      limit, offset,
    }).then((response) => {
      if (!active) return;
      const page = response.data as Page<Extraction>;
      setItems(page.items); setTotal(page.total);
    }).catch((err) => {
      if (active) setError(getApiErrorMessage(err));
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [projectId, runId, mode, offset]);
  return (
    <section className={`p-5 ${card}`} aria-label={mode === 'skipped' ? 'Skipped comments' : 'Unmapped comments'}>
      <div className="flex items-center justify-between gap-4">
        <h3 className="font-medium">{mode === 'skipped' ? 'Skipped as not feedback' : 'Not matched to a feature'}</h3>
        <button type="button" onClick={onClose} className="text-sm underline">Close</button>
      </div>
      <p className="mt-2 text-sm text-muted-foreground">
        {mode === 'skipped'
          ? 'These comments are excluded from this analysis. Review them for possible mistakes.'
          : 'These comments are included in overall sentiment, but not in a feature.'}
      </p>
      {loading && <p role="status" className="mt-3 text-sm">Loading comments…</p>}
      {error && <p role="alert" className="mt-3 text-sm text-destructive">{error}</p>}
      {!loading && !error && <ul className="mt-3 space-y-3">
        {items.map((item) => <li key={item.feedbackItemId} className="rounded-lg border border-border/60 p-3 text-sm whitespace-pre-wrap">{item.text || 'Comment unavailable'}</li>)}
      </ul>}
      {total !== null && total > limit && <div className="mt-4 flex items-center gap-4 text-sm">
        <button type="button" disabled={loading || offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))} className="underline disabled:opacity-50">Previous</button>
        <span>{offset + 1}–{Math.min(offset + limit, total)} of {total}</span>
        <button type="button" disabled={loading || offset + limit >= total} onClick={() => setOffset(offset + limit)} className="underline disabled:opacity-50">Next</button>
      </div>}
    </section>
  );
}
