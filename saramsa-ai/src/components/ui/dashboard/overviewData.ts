import type { FeatureSentiment } from '@/types/analysis';

/** Features ordered by pain: most negative comments first, then most mentions. */
export function sortFeaturesByPain(features: FeatureSentiment[]): FeatureSentiment[] {
  return [...features].sort(
    (a, b) =>
      (b.sentiment_counts?.negative ?? 0) - (a.sentiment_counts?.negative ?? 0) ||
      b.comment_count - a.comment_count,
  );
}

/** Lowercase words of three or more letters, the units keyword extraction works on. */
const words = (text: string) => text.toLowerCase().match(/[a-z]{3,}/g) ?? [];

/**
 * How many comments mention each keyword: a comment counts when it contains
 * every word of the keyword, in any order (keyword phrases skip short and
 * filler words, so "too many promo notifications" matches "too many promo
 * push notifications").
 */
export function countKeywordMentions(keywords: string[], comments: string[]): Map<string, number> {
  const docs = comments.map((c) => new Set(words(c)));
  const counts = new Map<string, number>();
  for (const keyword of keywords) {
    const needed = words(keyword);
    counts.set(keyword, needed.length === 0 ? 0 : docs.filter((doc) => needed.every((w) => doc.has(w))).length);
  }
  return counts;
}

export type CloudWord = { text: string; count: number; tone: 'negative' | 'positive' };

/**
 * Word-cloud entries from the run's complaint and praise keywords, sized by how
 * many comments mention them. A keyword in both lists counts as a complaint.
 * Ordered so the biggest words sit in the middle and the smallest at the edges.
 */
export function buildCloudWords(negative: string[], positive: string[], comments: string[]): CloudWord[] {
  const neg = Array.from(new Set(negative.filter(Boolean)));
  const pos = Array.from(new Set(positive.filter((k) => k && !neg.includes(k))));
  const counts = countKeywordMentions([...neg, ...pos], comments);
  const words: CloudWord[] = [
    ...neg.map((text) => ({ text, count: counts.get(text) ?? 0, tone: 'negative' as const })),
    ...pos.map((text) => ({ text, count: counts.get(text) ?? 0, tone: 'positive' as const })),
  ].sort((a, b) => b.count - a.count || a.text.localeCompare(b.text));

  const ordered: CloudWord[] = [];
  words.forEach((word, i) => {
    if (i % 2 === 0) ordered.push(word);
    else ordered.unshift(word);
  });
  return ordered;
}

export type TrendPoint = { runId: string; date: string; negative: number };

/** Change in negative share, in points, from the previous run to the newest one. */
export function trendDelta(points: TrendPoint[]): number | null {
  if (points.length < 2) return null;
  return Math.round(points[points.length - 1].negative - points[points.length - 2].negative);
}
