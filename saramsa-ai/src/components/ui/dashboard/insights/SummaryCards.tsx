'use client';

import type { FeatureSentiment } from '@/types/analysis';
import { card, fmt, shareOf, TONE_TEXT } from './insightsUi';

export type InsightTotals = {
  /** Feedback comments of the run (lines skipped as not feedback excluded). */
  items: number;
  positive: number;
  negative: number;
  neutral: number;
  mixed?: number;
  none?: number;
  notFeedback: number;
};

/** Names of the (up to) `limit` features with the most comments of a sentiment; features with none are left out. */
export function topFeatures(features: FeatureSentiment[], tone: 'positive' | 'negative', limit = 3): string[] {
  return features
    .filter((f) => (f.sentiment_counts?.[tone] ?? 0) > 0)
    .sort((a, b) => b.sentiment_counts[tone] - a.sentiment_counts[tone] || b.comment_count - a.comment_count)
    .slice(0, limit)
    .map((f) => f.name);
}

interface SummaryCardsProps {
  totals: InsightTotals;
  features: FeatureSentiment[];
  onReviewSkipped?: () => void;
}

/** Total / Positive / Negative comment tiles with the features driving each sentiment. */
export function SummaryCards({ totals, features, onReviewSkipped }: SummaryCardsProps) {
  const classified = totals.positive + totals.negative + totals.neutral + (totals.mixed ?? 0) + (totals.none ?? 0) || totals.items;
  const topPositive = topFeatures(features, 'positive');
  const topNegative = topFeatures(features, 'negative');

  const tiles = [
    {
      label: 'Total Comments',
      value: totals.items,
      tone: 'text-foreground',
      lines: [
        'Comments analysed in this run',
        // Bot lines, auto-replies and bare thanks are left out of every number on the page.
        null,
      ],
    },
    {
      label: 'Positive Comments',
      value: totals.positive,
      tone: TONE_TEXT.positive,
      lines: [
        `${shareOf(totals.positive, classified)}% of comments`,
        topPositive.length ? `Top: ${topPositive.join(', ')}` : null,
      ],
    },
    {
      label: 'Negative Comments',
      value: totals.negative,
      tone: TONE_TEXT.negative,
      lines: [
        `${shareOf(totals.negative, classified)}% of comments`,
        topNegative.length ? `Top: ${topNegative.join(', ')}` : null,
      ],
    },
  ];

  return (
    <div className="grid grid-cols-1 gap-6 md:grid-cols-3">
      {tiles.map((t) => (
        <section key={t.label} aria-label={t.label} className={`h-full p-6 shadow-sm ${card}`}>
          <h3 className="text-sm font-medium text-muted-foreground">{t.label}</h3>
          <div className={`mt-3 text-3xl font-bold tabular-nums ${t.tone}`} data-testid="summary-value">
            {fmt(t.value)}
          </div>
          <div className="mt-3 space-y-1">
            {t.lines.filter(Boolean).map((line) => (
              <p key={line} className="text-xs leading-relaxed text-muted-foreground">
                {line}
              </p>
            ))}
            {t.label === 'Total Comments' && totals.notFeedback > 0 && (
              <button type="button" onClick={onReviewSkipped} className="text-left text-xs text-muted-foreground underline underline-offset-2 hover:text-foreground">
                {fmt(totals.notFeedback)} skipped as not feedback
              </button>
            )}
          </div>
        </section>
      ))}
    </div>
  );
}
