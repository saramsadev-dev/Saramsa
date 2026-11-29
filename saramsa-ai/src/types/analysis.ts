/**
 * UI shape of an analysis run, built from the `/api/v1` run by
 * `runToAnalysisData` (store/features/analysis/analysisSlice.ts).
 * Sentiment values are percentages (0-100).
 */

export type SentimentBreakdown = {
  positive: number;
  negative: number;
  neutral: number;
  mixed?: number;
  none?: number;
};

// An example comment, optionally with the model's short rationale.
export type EvidenceComment = {
  text: string;
  rationale?: string;
};

export type SampleComment = string | EvidenceComment;

export type SampleComments = {
  positive?: SampleComment[];
  negative?: SampleComment[];
  neutral?: SampleComment[];
  mixed?: SampleComment[];
  none?: SampleComment[];
};

export type FeatureSentiment = {
  /** The feature's taxonomy key. */
  featureId: string;
  name: string;
  description: string;
  sentiment: SentimentBreakdown;
  /** Comment counts behind `sentiment`. */
  sentiment_counts: SentimentBreakdown;
  keywords: string[];
  comment_count: number;
  sample_comments?: SampleComments;
};

export type AnalysisData = {
  /** The analysis run id. */
  id: string;
  projectId: string;
  /** The feedback dataset the run analysed. */
  datasetId: string | null;
  name?: string;
  status?: string;
  /** Why the run failed or stopped early. */
  error?: string | null;
  createdAt: string;
  completedAt?: string | null;
  /** Narrated findings of the run. */
  insights?: string[];
  /** `{attribute: {value: count}}` over the run's classified comments. */
  dimensions?: Record<string, Record<string, number>>;
  analysisData: {
    overall: SentimentBreakdown;
    /** `total`: feedback comments; `notFeedback`: lines skipped as not feedback (bot lines, auto-replies...), counted nowhere else. */
    counts: { total: number; positive: number; negative: number; neutral: number; mixed?: number; none?: number; notFeedback: number };
    features: FeatureSentiment[];
    positive_keywords: string[];
    negative_keywords: string[];
  };
};
