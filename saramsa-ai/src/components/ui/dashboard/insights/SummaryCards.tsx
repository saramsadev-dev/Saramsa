'use client';

import type { FeatureSentiment } from '@/types/analysis';
import { fmt, mono, shareOf, TONE_TEXT } from './insightsUi';

export type InsightTotals = {
  /** Feedback comments of the run (lines skipped as not feedback excluded). */
  items: number;
  positive: number;
  negative: number;
  neutral: number;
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
}

/** Total / Positive / Negative comment tiles with the features driving each sentiment. */
export function SummaryCards({ totals, features }: SummaryCardsProps) {
  const classified = totals.positive + totals.negative + totals.neutral || totals.items;
  const topPositive = topFeatures(features, 'positive');
  const topNegative = topFeatures(features, 'negative');

  const tiles = [
    {
      label: 'Total comments',
      value: totals.items,
      tone: 'text-zinc-900 dark:text-zinc-50',
      lines: [
        'Comments analysed in this run',
        // Bot lines, auto-replies and bare thanks are left out of every number on the page.
        totals.notFeedback > 0 ? `${fmt(totals.notFeedback)} skipped as not feedback` : null,
      ],
    },
    {
      label: 'Positive comments',
      value: totals.positive,
      tone: TONE_TEXT.positive,
      lines: [
        `${shareOf(totals.positive, classified)}% of comments`,
        topPositive.length ? `Top: ${topPositive.join(', ')}` : null,
      ],
    },
    {
      label: 'Negative comments',
      value: totals.negative,
      tone: TONE_TEXT.negative,
      lines: [
        `${shareOf(totals.negative, classified)}% of comments`,
        topNegative.length ? `Top: ${topNegative.join(', ')}` : null,
      ],
    },
  ];

  return (
    <div className="grid grid-cols-1 gap-px overflow-hidden rounded-xl bg-zinc-200 ring-1 ring-zinc-200 sm:grid-cols-3 dark:bg-zinc-800 dark:ring-zinc-800">
      {tiles.map((t) => (
        <section key={t.label} aria-label={t.label} className="bg-white p-4 dark:bg-zinc-950">
          <h3 className="text-xs font-normal text-zinc-500">{t.label}</h3>
          <div className={`${mono} mt-1 text-2xl ${t.tone}`} data-testid="summary-value">
            {fmt(t.value)}
          </div>
          {t.lines.filter(Boolean).map((line) => (
            <p key={line} className="mt-1 text-xs leading-relaxed text-zinc-500">
              {line}
            </p>
          ))}
        </section>
      ))}
    </div>
  );
}
