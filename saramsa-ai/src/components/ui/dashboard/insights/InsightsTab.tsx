'use client';

import { useMemo, useState } from 'react';
import type { AnalysisData } from '@/types/analysis';
import type { AnalysisRun } from '@/types/api';
import { FeatureSentimentList, sortFeaturesByComments } from './FeatureSentimentList';
import { KeywordClouds } from './KeywordClouds';
import { SentimentCharts } from './SentimentCharts';
import { SummaryCards, type InsightTotals } from './SummaryCards';
import { ReviewComments } from './ReviewComments';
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
  if (t) return { items: t.items, positive: t.positive, negative: t.negative, neutral: t.neutral, mixed: t.mixed ?? 0, none: t.none ?? 0, notFeedback: t.notFeedback ?? 0 };
  const c = analysisData.analysisData.counts;
  return { items: c.total, positive: c.positive, negative: c.negative, neutral: c.neutral, mixed: c.mixed ?? 0, none: c.none ?? 0, notFeedback: c.notFeedback ?? 0 };
}

function TopicEvidence({ topics }: { topics: Array<{ name: string; evidence: Record<string, string> }> }) {
  return <>{topics.map((topic, index) => (
    <div key={index} className="mt-3">
      <strong>{topic.name}</strong>
      {Object.entries(topic.evidence).map(([id, quote]) => (
        <blockquote key={id} className="ml-3 border-l pl-3">{quote}</blockquote>
      ))}
    </div>
  ))}</>;
}

/** Insights of one analysis: summary tiles, feature sentiments, charts and keyword clouds. */
export function InsightsTab({ projectId, run, analysisData, featureNames, onOpenUserStory }: InsightsTabProps) {
  const data = analysisData.analysisData;
  const features = useMemo(() => sortFeaturesByComments(data.features), [data.features]);
  const totals = insightTotals(run, analysisData);
  const [review, setReview] = useState<{ runId: string; mode: 'skipped' | 'unmapped' } | null>(null);
  const activeReview = review?.runId === run.id ? review.mode : null;
  const gapReview = run.results?.gapReview;
  const unmapped = run.results?.totals.unmapped ?? 0;

  // The selection belongs to one run: switching analyses starts with none.
  const [selection, setSelection] = useState<{ runId: string; ids: string[] }>({ runId: run.id, ids: [] });
  const selected = selection.runId === run.id ? selection.ids : [];
  const toggleSelected = (id: string) =>
    setSelection({ runId: run.id, ids: selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id] });

  const date = longDate(run.completedAt ?? run.createdAt);

  return (
    <div className="space-y-6">
      <SummaryCards totals={totals} features={features} onReviewSkipped={() => setReview({ runId: run.id, mode: 'skipped' })} />
      {unmapped > 0 && (
        <div className="space-y-2 text-sm text-muted-foreground">
          <button type="button" className="underline underline-offset-2 hover:text-foreground" onClick={() => setReview({ runId: run.id, mode: 'unmapped' })}>
            {unmapped.toLocaleString('en-US')} comments not matched to a feature
          </button>
          {' '}· These comments still count in overall sentiment.
        </div>
      )}
      {gapReview && (gapReview.total > 0 || (gapReview.tentativeTotal ?? 0) > 0) && (
        <details className="rounded-lg border p-4">
          <summary className="cursor-pointer">
            {gapReview.mapped == null
              ? 'Suggested topics from unmatched feedback'
              : 'Automatic feature mapping'}
          </summary>
          {gapReview.total > 0 && <p className="my-2 text-sm text-muted-foreground">
            {gapReview.mapped == null
              ? `${gapReview.reviewed} of ${gapReview.total} unmatched comments reviewed.`
              : `${gapReview.mapped} of ${gapReview.total} previously unmatched comments mapped to features.`}
          </p>}
          <TopicEvidence topics={gapReview.topics} />
          {(gapReview.tentativeTotal ?? 0) > 0 && (
            <div className="mt-4">
              <p className="text-sm text-muted-foreground">
                {gapReview.tentativeReviewed ?? 0} of {gapReview.tentativeTotal} tentative assignments reviewed.
                {' '}{gapReview.tentativeCorrected ?? 0} corrected.
              </p>
              <TopicEvidence topics={gapReview.corrections ?? []} />
            </div>
          )}
        </details>
      )}
      {activeReview && <ReviewComments key={`${run.id}-${activeReview}`} projectId={projectId} runId={run.id} mode={activeReview} onClose={() => setReview(null)} />}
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
      <KeywordClouds features={features} patterns={run.results?.recurringPatterns} />
      {date && <p className="text-right text-xs text-muted-foreground/70">Analysis from {date}</p>}
    </div>
  );
}
