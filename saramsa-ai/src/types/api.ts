/**
 * Wire types of the `/api/v1` backend (camelCase JSON).
 * See backend/docs/api-migration.md for the full contract.
 */

export type Page<T> = {
  items: T[];
  total: number;
  limit: number;
  offset: number;
};

export type ApiErrorBody = {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown> | null;
  };
};

// ─── identity ────────────────────────────────────────────────────────────

export type ApiUser = {
  id: string;
  email: string;
  firstName: string;
  lastName: string;
  companyName: string;
  companyUrl: string;
  avatarUrl: string;
  isPlatformAdmin: boolean;
  createdAt: string;
};

export type AuthTokensResponse = {
  accessToken: string;
  refreshToken: string;
  tokenType: 'bearer';
  user: ApiUser;
};

export type AccessTokenResponse = {
  accessToken: string;
  tokenType: 'bearer';
  user: ApiUser;
};

// ─── workspaces ──────────────────────────────────────────────────────────

export type WorkspaceRole = 'owner' | 'admin' | 'member' | 'viewer';
export type AssignableWorkspaceRole = Exclude<WorkspaceRole, 'owner'>;

export type Workspace = {
  id: string;
  name: string;
  description: string;
  role: WorkspaceRole;
  isDefault: boolean;
  createdAt: string;
};

export type WorkspaceMember = {
  userId: string;
  email: string;
  firstName: string;
  lastName: string;
  role: WorkspaceRole;
  joinedAt: string;
};

export type WorkspaceInvite = {
  id: string;
  email: string;
  role: WorkspaceRole;
  status: 'pending' | 'expired' | 'accepted' | 'revoked';
  expiresAt: string;
  invitedById: string | null;
  createdAt: string;
};

export type WorkspaceInviteCreated = WorkspaceInvite & {
  inviteUrl: string;
  emailSent: boolean;
};

export type InvitePreview = {
  email: string;
  role: WorkspaceRole;
  workspace: { id: string; name: string };
  expiresAt: string;
};

// ─── projects ────────────────────────────────────────────────────────────

export type ExternalProvider = 'azure' | 'jira' | 'asana' | 'linear';
export type ProjectRole = 'owner' | 'admin' | 'editor' | 'viewer';

export type ProjectExternalLink = {
  provider: ExternalProvider;
  externalId: string;
  externalKey?: string | null;
  url?: string;
  integrationAccountId?: string | null;
};

export type ApiProject = {
  id: string;
  workspaceId: string;
  name: string;
  description: string;
  status: 'active' | 'archived';
  externalLinks: ProjectExternalLink[];
  role: ProjectRole;
  lastViewedAt: string | null;
  /** Whether the caller may delete the project (workspace owner/admin, or its creator). */
  canDelete: boolean;
  createdAt: string;
  updatedAt: string;
};

/** `GET /project-summaries`: the numbers behind one row of the projects list. */
export type ProjectSummary = {
  projectId: string;
  /** When the newest completed/partial analysis run finished; null without one. */
  lastAnalysedAt: string | null;
  /** Comment counts of that run by overall sentiment; null without one. */
  sentiment: { positive: number; neutral: number; negative: number; mixed?: number; none?: number } | null;
  /** Comments that run classified. */
  commentCount: number;
  /** Work items not dismissed or merged. */
  workItemCount: number;
};

export type ProjectMember = {
  userId: string;
  email: string;
  firstName: string;
  lastName: string;
  role: ProjectRole;
  addedAt: string;
};

// ─── prompts ─────────────────────────────────────────────────────────────

export type PromptOverride = {
  key: string;
  workspaceId: string | null;
  content: string;
  updatedById: string | null;
  updatedAt: string;
};

export type PromptEntry = {
  key: string;
  defaultContent: string;
  platformOverride: PromptOverride | null;
  workspaceOverride: PromptOverride | null;
};

// ─── billing ─────────────────────────────────────────────────────────────

export type QuotaUsage = { used: number; limit: number };

export type UsageSummary = {
  period: string;
  analysis: QuotaUsage;
  workItemGeneration: QuotaUsage;
  llmTokens: QuotaUsage;
};

export type Subscription = {
  hasSubscription: boolean;
  status: string;
  isActive: boolean;
  priceId: string | null;
  currentPeriodEnd: string | null;
  cancelAtPeriodEnd: boolean;
};

// ─── integrations ────────────────────────────────────────────────────────

export type IntegrationProvider = ExternalProvider | 'slack';

export type IntegrationAccount = {
  id: string;
  workspaceId: string;
  provider: IntegrationProvider;
  displayName: string;
  config: {
    organization?: string;
    domain?: string;
    email?: string;
    userName?: string;
    workspaceGid?: string;
    workspaceName?: string;
    urlKey?: string;
    teamId?: string;
    teamName?: string;
  };
  createdById: string | null;
  createdAt: string;
  updatedAt: string;
};

export type ConnectionTestResult = { ok: boolean; message: string };

export type ExternalProject = {
  id: string;
  name: string;
  key: string | null;
  url: string;
  description: string;
};

export type SlackChannel = {
  id: string;
  name: string;
  isPrivate: boolean;
  memberCount: number;
};

// ─── feedback ────────────────────────────────────────────────────────────

export type FeedbackSource = {
  id: string;
  projectId: string;
  provider: 'slack';
  integrationAccountId: string;
  channelId: string;
  channelName: string;
  datasetId: string;
  lastSyncedAt: string | null;
  lastSyncError: string | null;
  createdById: string | null;
  createdAt: string;
};

export type FeedbackDataset = {
  id: string;
  projectId: string;
  name: string;
  kind: 'upload' | 'manual' | 'source';
  sourceId: string | null;
  itemCount: number;
  upload: {
    filename: string;
    contentType: string;
    format: string;
    sizeBytes: number;
    textColumns: string[];
    contextColumns: string[];
    categoryColumn: string | null;
    warnings: string[];
  } | null;
  createdById: string | null;
  createdAt: string;
  updatedAt: string;
};

export type FeedbackItem = {
  id: string;
  datasetId: string;
  text: string;
  author: string | null;
  postedAt: string | null;
  attributes: Record<string, unknown>;
  externalId: string | null;
  piiMasked: boolean;
  createdAt: string;
};

// ─── product features ────────────────────────────────────────────────────

export type TaxonomyFeature = {
  key: string;
  name: string;
  description: string;
  keywords: string[];
};

export type FeatureTaxonomy = {
  id: string;
  projectId: string;
  version: number;
  isActive: boolean;
  source: 'discovered' | 'seeded' | 'extended' | 'edited';
  method: 'sample' | 'cluster' | 'direct' | null;
  domain: string | null;
  features: TaxonomyFeature[];
  datasetId: string | null;
  lastRegeneratedAt: string | null;
  analysesSinceRegeneration: number;
  cooldownActive: boolean;
  createdById: string | null;
  createdAt: string;
};

// ─── analysis ────────────────────────────────────────────────────────────

export type AnalysisRunStatus = 'queued' | 'running' | 'completed' | 'partial' | 'failed' | 'cancelled';

export type SentimentCounts = { positive: number; negative: number; neutral: number; mixed?: number; none?: number };
export type SentimentShares = { positive: number; negative: number; neutral: number; mixed?: number; none?: number };

export type RunSampleComment = { feedbackItemId: string; text: string };

export type RunFeatureResult = {
  key: string;
  name: string;
  description: string;
  commentCount: number;
  sentimentCounts: SentimentCounts;
  sentiment: SentimentShares;
  keywords: string[];
  sampleComments: {
    positive: RunSampleComment[];
    negative: RunSampleComment[];
    neutral: RunSampleComment[];
    mixed?: RunSampleComment[];
    none?: RunSampleComment[];
  };
};

export type RecurringPattern = {
  label: string;
  featureKey: string;
  sentiment: 'positive' | 'negative';
  evidence: Record<string, string>;
};

export type RunResults = {
  recurringPatterns?: RecurringPattern[] | null;
  gapReview?: {
    mapped?: number | null;
    reviewed: number;
    total: number;
    topics: Array<{ name: string; evidence: Record<string, string> }>;
    tentativeTotal?: number;
    tentativeReviewed?: number;
    tentativeCorrected?: number;
    corrections?: Array<{ name: string; evidence: Record<string, string> }>;
  } | null;
  totals: {
    items: number;
    classified: number;
    failed: number;
    mapped: number;
    unmapped: number;
    positive: number;
    negative: number;
    neutral: number;
    mixed?: number;
    none?: number;
    /** Comments judged not customer feedback (bot lines, auto-replies...); counted in none of the above, items included. */
    notFeedback: number;
  };
  overall: SentimentShares;
  features: RunFeatureResult[];
  positiveKeywords: string[];
  negativeKeywords: string[];
  keywordCounts?: { positive: Array<{ text: string; count: number }>; negative: Array<{ text: string; count: number }> } | null;
  insights: string[];
  dimensions: Record<string, Record<string, number>>;
  domain: string | null;
};

export type RunProgress = {
  itemsTotal: number;
  itemsClassified: number;
  itemsFailed: number;
  batchesTotal: number;
  batchesDone: number;
  batchesFailed: number;
};

/**
 * The user-story generation a finished run asked for (`generateUserStories`). `queued`: the
 * story `userStoryId` exists (poll `GET /user-stories/{id}`); `refused`: a quota was used up
 * (`code` `quota_exceeded`, `quotaKind` which one); `failed`: it could not be queued.
 */
export type UserStoryGeneration = {
  status: 'queued' | 'refused' | 'failed';
  userStoryId: string | null;
  code: string | null;
  message: string | null;
  quotaKind: string | null;
};

export type AnalysisRunSummary = {
  id: string;
  projectId: string;
  /** The first dataset (null once deleted); `datasetIds` lists every dataset of a combined run. The
   *  API always sends `datasetIds`, `generateUserStories` and `userStoryGeneration`; they are optional
   *  here so runs built by older code and fixtures still type-check. */
  datasetId: string | null;
  datasetIds?: string[];
  taxonomyId: string | null;
  displayNumber: number;
  name: string;
  status: AnalysisRunStatus;
  error: string | null;
  rediscoverFeatures: boolean;
  /** The backend queues a user-story generation when the run completes or partially completes. */
  generateUserStories?: boolean;
  userStoryGeneration?: UserStoryGeneration | null;
  progress: RunProgress;
  requestedById: string | null;
  startedAt: string | null;
  completedAt: string | null;
  createdAt: string;
  updatedAt: string;
};

export type AnalysisRun = AnalysisRunSummary & { results: RunResults | null };

export type Extraction = {
  feedbackItemId: string;
  text: string | null;
  attributes: Record<string, unknown>;
  sentiment: 'positive' | 'negative' | 'neutral' | 'mixed' | 'none';
  features: Array<{ key: string; name: string; sentiment: string; confidence: string | null }>;
  rationale: string | null;
  /** False when the classifier judged the text not customer feedback; left out of the run's results. */
  isFeedback: boolean;
  batchIndex: number;
};

// ─── breakdown & trends ──────────────────────────────────────────────────

export type InsightBreakdown = {
  runId: string;
  groupBy: string;
  segments: Array<{
    value: string;
    commentCount: number;
    sentimentCounts: SentimentCounts;
    features: Array<{ key: string; name: string; commentCount: number; sentimentCounts: SentimentCounts }>;
  }>;
  withoutValue: number;
};

export type TrendRunPoint = {
  runId: string;
  displayNumber: number;
  name: string;
  completedAt: string;
  taxonomyId: string | null;
  items: number;
  classified: number;
  mapped: number;
  unmappedShare: number;
  sentiment: SentimentShares;
};

export type TrendsCompare = {
  base: TrendRunPoint;
  current: TrendRunPoint;
  change: { items: number; positive: number; negative: number; neutral: number };
  features: Array<{
    key: string;
    name: string;
    status: 'present' | 'new' | 'gone';
    base: { commentCount: number; sentiment: SentimentShares } | null;
    current: { commentCount: number; sentiment: SentimentShares } | null;
    change: { commentCount: number; positive: number; negative: number; neutral: number } | null;
  }>;
};

// ─── work items ──────────────────────────────────────────────────────────

export type UserStoryStatus = 'queued' | 'running' | 'completed' | 'failed';

/** Body of `POST /projects/{id}/user-stories`. */
export type UserStoryCreate = {
  analysisRunId: string;
  title?: string;
  /**
   * Generate again although the run already has a completed generation; without it that is
   * 409 `user_stories_already_generated`. A generation still queued/running is always 409
   * `user_stories_generation_in_progress`, regenerate or not.
   */
  regenerate?: boolean;
};

export type UserStory = {
  id: string;
  projectId: string;
  analysisRunId: string | null;
  title: string;
  status: UserStoryStatus;
  error: string | null;
  requestedById: string | null;
  workItemCount: number;
  report: Record<string, unknown>;
  createdAt: string;
  completedAt: string | null;
};

export type WorkItemType = 'bug' | 'story' | 'feature' | 'task';
export type WorkItemPriority = 'critical' | 'high' | 'medium' | 'low';
export type WorkItemStatus = 'pending' | 'approved' | 'dismissed' | 'snoozed' | 'merged';
export type WorkItemPushStatus = 'not_pushed' | 'pushed' | 'failed';
export type DismissReason = 'not_relevant' | 'already_known' | 'will_not_fix' | 'duplicate';

export type WorkItem = {
  id: string;
  projectId: string;
  userStoryId: string;
  title: string;
  description: string;
  acceptanceCriteria: string;
  businessValue: string;
  effort: string;
  type: WorkItemType;
  priority: WorkItemPriority;
  severity: 'critical' | 'major' | 'moderate' | 'minor';
  category: string;
  featureKey: string | null;
  tags: string[];
  /** Distinct comments; near-identical copies are folded in and counted in `duplicates`. */
  evidence: Array<{
    feedbackItemId: string;
    quote: string;
    attributes: Record<string, string>;
    /** Who wrote it, when the source said. */
    author?: string | null;
    duplicates?: number;
    /** The feedback items those copies came from (absent on evidence saved before it existed). */
    duplicateIds?: string[];
  }>;
  affectedSegments: {
    plans: Record<string, number>;
    personas: Record<string, number>;
    platforms: Record<string, number>;
    avgRating: number | null;
  };
  priorityBreakdown: {
    explanation: string;
    score: number;
    /** Distinct customer comments citing the item (newer responses only). */
    customerCount?: number;
    /** customerCount / totalComments, 0–1 (newer responses only). */
    reach?: number;
    /** Comments in the analysis the item was generated from (newer responses only). */
    totalComments?: number;
    [key: string]: unknown;
  } | null;
  /**
   * Distinct customer comments citing the item: evidence quotes plus their folded-in copies.
   * Absent on older responses; use `customerCountOf` for a fallback.
   */
  customerCount?: number;
  /** Sortable impact, higher is more (0 when unknown). Absent on older responses; see `impactScoreOf`. */
  impactScore?: number;
  /** 1-based rank of the item within its generation by impact; null when unknown. */
  impactRank?: number | null;
  status: WorkItemStatus;
  snoozedUntil: string | null;
  dismissReason: DismissReason | null;
  mergedIntoId: string | null;
  statusChangedAt: string | null;
  statusChangedById: string | null;
  pushStatus: WorkItemPushStatus;
  pushError: string | null;
  pushedAt: string | null;
  external: { provider: string; id: string; key: string | null; url: string | null } | null;
  createdAt: string;
  updatedAt: string;
};

/** Fields `PATCH .../work-items/{id}` accepts; anything else is a 422. */
export type WorkItemUpdate = Partial<
  Pick<
    WorkItem,
    'title' | 'description' | 'acceptanceCriteria' | 'businessValue' | 'effort' | 'type' | 'priority' | 'featureKey' | 'tags'
  >
>;

export type WorkItemStats = {
  pending: number;
  snoozed: number;
  approved: number;
  dismissed: number;
  approvedThisWeek: number;
  dismissedThisWeek: number;
};

export type WorkItemQualityRules = {
  requireAcceptanceCriteria: boolean;
  minAcceptanceCriteriaLength: number;
  requirePriority: boolean;
  requireTags: boolean;
  minDescriptionLength: number;
  allowPushWithWarnings: boolean;
};

export type QualityCheckResult = {
  totalItems: number;
  itemsWithIssues: number;
  issues: Array<{ id: string; title: string; issues: Array<{ code: string; message: string }> }>;
  allowPushWithWarnings: boolean;
};

export type BulkPushResult = { items: WorkItem[]; pushed: number; failed: number; skipped: number };
