/**
 * UI shape of an analysis run, built from the `/api/v1` run by
 * `runToAnalysisData` (store/features/analysis/analysisSlice.ts).
 * Sentiment values are percentages (0-100).
 */

export type SentimentBreakdown = {
  positive: number;
  negative: number;
  neutral: number;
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
};

export type FeatureSentiment = {
  /** The feature's taxonomy key. */
  featureId: string;
  name: string;
  description: string;
  sentiment: SentimentBreakdown;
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
  createdAt: string;
  completedAt?: string | null;
  /** Narrated findings of the run. */
  insights?: string[];
  /** `{attribute: {value: count}}` over the run's classified comments. */
  dimensions?: Record<string, Record<string, number>>;
  analysisData: {
    overall: SentimentBreakdown;
    counts: { total: number; positive: number; negative: number; neutral: number };
    features: FeatureSentiment[];
    positive_keywords: string[];
    negative_keywords: string[];
  };
  deepAnalysis?: {
    work_items?: any[];
    work_items_by_feature?: any;
    summary?: any;
    process_template?: string;
    generated_at?: string;
    comments_count?: number;
  };
  /** Work items attached to this analysis (filled by the work-items flow, not by the run). */
  work_items?: any[];
};
