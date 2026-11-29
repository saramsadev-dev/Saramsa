import { runToAnalysisData } from '@/store/features/analysis/analysisSlice';
import type { AnalysisRun, RunFeatureResult, WorkItem } from '@/types/api';

/** Test data shaped like a real `/api/v1` run. */

const sample = (prefix: string, n: number) =>
  Array.from({ length: n }, (_, i) => ({ feedbackItemId: `${prefix}-${i}`, text: `${prefix} comment ${i + 1}` }));

function feature(
  key: string,
  name: string,
  counts: { positive: number; neutral: number; negative: number },
  extra: Partial<RunFeatureResult> = {},
): RunFeatureResult {
  const total = counts.positive + counts.neutral + counts.negative;
  const share = (n: number) => (total ? Math.round((n / total) * 1000) / 10 : 0);
  return {
    key,
    name,
    description: `${name} description`,
    commentCount: total,
    sentimentCounts: counts,
    sentiment: { positive: share(counts.positive), neutral: share(counts.neutral), negative: share(counts.negative) },
    keywords: [`${name.toLowerCase()} kw`],
    sampleComments: {
      positive: sample(`${key}-pos`, Math.min(counts.positive, 10)),
      negative: sample(`${key}-neg`, Math.min(counts.negative, 10)),
      neutral: sample(`${key}-neu`, Math.min(counts.neutral, 10)),
    },
    ...extra,
  };
}

export function makeRun(overrides: Partial<AnalysisRun> = {}): AnalysisRun {
  return {
    id: 'run-1',
    projectId: 'p1',
    datasetId: 'ds-1',
    taxonomyId: null,
    displayNumber: 1,
    name: 'Analysis 1',
    status: 'completed',
    error: null,
    rediscoverFeatures: false,
    progress: { itemsTotal: 531, itemsClassified: 531, itemsFailed: 0, batchesTotal: 6, batchesDone: 6, batchesFailed: 0 },
    requestedById: null,
    startedAt: '2026-11-01T11:00:00Z',
    completedAt: '2026-11-01T12:00:00Z',
    createdAt: '2026-11-01T11:00:00Z',
    updatedAt: '2026-11-01T12:00:00Z',
    results: {
      totals: {
        items: 519,
        classified: 519,
        failed: 0,
        mapped: 455,
        unmapped: 64,
        positive: 57,
        negative: 343,
        neutral: 119,
        notFeedback: 12,
      },
      overall: { positive: 11, negative: 66.1, neutral: 22.9 },
      features: [
        feature('delivery', 'Delivery & Couriers', { positive: 5, neutral: 4, negative: 110 }),
        feature('service', 'Customer Service', { positive: 30, neutral: 20, negative: 100 }),
        feature('returns', 'Returns & Refunds', { positive: 0, neutral: 6, negative: 130 }),
        feature('click', 'Click & Collect', { positive: 30, neutral: 5, negative: 5 }),
        feature('sizing', 'Sizing & Fit', { positive: 0, neutral: 10, negative: 0 }),
      ],
      positiveKeywords: ['friendly staff', 'fast', 'easy', 'helpful', 'quality', 'cheap', 'quick', 'polite', 'tidy', 'tenth'],
      negativeKeywords: ['late', 'missing items', 'refund delay'],
      keywordCounts: {
        positive: ['friendly staff', 'fast', 'easy', 'helpful', 'quality', 'cheap', 'quick', 'polite', 'tidy', 'tenth'].map((text, i) => ({ text, count: 10 - i })),
        negative: ['late', 'missing items', 'refund delay'].map((text, i) => ({ text, count: 3 - i })),
      },
      insights: [],
      dimensions: {},
      domain: null,
    },
    ...overrides,
  };
}

export const makeAnalysisData = (run: AnalysisRun) => runToAnalysisData(run);

export function makeWorkItem(overrides: Partial<WorkItem>): WorkItem {
  return {
    id: 'w',
    projectId: 'p1',
    userStoryId: 'us-1',
    title: 'Story',
    description: '',
    acceptanceCriteria: '',
    businessValue: '',
    effort: '',
    type: 'story',
    priority: 'high',
    severity: 'major',
    category: '',
    featureKey: 'service',
    tags: [],
    evidence: [],
    affectedSegments: { plans: {}, personas: {}, platforms: {}, avgRating: null },
    priorityBreakdown: null,
    status: 'pending',
    snoozedUntil: null,
    dismissReason: null,
    mergedIntoId: null,
    statusChangedAt: null,
    statusChangedById: null,
    pushStatus: 'not_pushed',
    pushError: null,
    pushedAt: null,
    external: null,
    createdAt: '2026-11-01T12:00:00Z',
    updatedAt: '2026-11-01T12:00:00Z',
    ...overrides,
  };
}
