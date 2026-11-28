'use client';

import { useMemo, useState } from 'react';
import type { AnalysisData } from '@/types/analysis';
import type { AnalysisRun } from '@/types/api';
import { FeatureSentimentList, sortFeaturesByComments } from './FeatureSentimentList';
import { KeywordClouds } from './KeywordClouds';
import { SentimentCharts } from './SentimentCharts';
import { SummaryCards, type InsightTotals } from './SummaryCards';
import { longDate } from './insightsUi';

export interface InsightsTabProps {
  projectId: string;
  /** The selected analysis run (wire shape; `results.totals` and the keyword lists come from here). */
  run: AnalysisRun;
  /** The same run in the UI shape the dashboard builds with `runToAnalysisData`. */
  analysisData: AnalysisData;
  /** Feature key → name, for features whose name is missing. */
  featureNames: Record<string, string>;
  /** Open the User stories tab with this work item selected. */
  onOpenUserStory: (workItemId: string) => void;
}

/** The run's totals; the UI-shape counts stand in while the run has no results. */
export function insightTotals(run: AnalysisRun, analysisData: AnalysisData): InsightTotals {
  const t = run.results?.totals;
  if (t) return { items: t.items, positive: t.positive, negative: t.negative, neutral: t.neutral, notFeedback: t.notFeedback ?? 0 };
  const c = analysisData.analysisData.counts;
  return { items: c.total, positive: c.positive, negative: c.negative, neutral: c.neutral, notFeedback: c.notFeedback ?? 0 };
}

/** Insights of one analysis: summary tiles, feature sentiments, charts and keyword clouds. */
export function InsightsTab({ projectId, run, analysisData, featureNames, onOpenUserStory }: InsightsTabProps) {
  const data = analysisData.analysisData;
  const features = useMemo(() => sortFeaturesByComments(data.features), [data.features]);
  const totals = insightTotals(run, analysisData);
  const positiveKeywords = run.results?.positiveKeywords ?? data.positive_keywords;
  const negativeKeywords = run.results?.negativeKeywords ?? data.negative_keywords;

  // The selection belongs to one run: switching analyses starts with none.
  const [selection, setSelection] = useState<{ runId: string; ids: string[] }>({ runId: run.id, ids: [] });
  const selected = selection.runId === run.id ? selection.ids : [];
  const toggleSelected = (id: string) =>
    setSelection({ runId: run.id, ids: selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id] });

  const date = longDate(run.completedAt ?? run.createdAt);

  return (
    <div className="space-y-6">
      <SummaryCards totals={totals} features={features} />
      <FeatureSentimentList
        // Expanded rows and fetched comments belong to one run too.
        key={run.id}
        projectId={projectId}
        runId={run.id}
        features={features}
        featureNames={featureNames}
        selected={selected}
        onToggleSelected={toggleSelected}
        onClearSelection={() => setSelection({ runId: run.id, ids: [] })}
        onOpenUserStory={onOpenUserStory}
      />
      <SentimentCharts features={features} featureNames={featureNames} selected={selected} totals={totals} />
      <KeywordClouds positive={positiveKeywords} negative={negativeKeywords} />
      {date && <p className="text-right text-xs text-muted-foreground/70">Analysis from {date}</p>}
    </div>
  );
}
