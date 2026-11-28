import type { FeatureSentiment } from '@/types/analysis';

/** Features ordered by pain: most negative comments first, then most mentions. */
export function sortFeaturesByPain(features: FeatureSentiment[]): FeatureSentiment[] {
  return [...features].sort(
    (a, b) =>
      (b.sentiment_counts?.negative ?? 0) - (a.sentiment_counts?.negative ?? 0) ||
      b.comment_count - a.comment_count,
  );
}
