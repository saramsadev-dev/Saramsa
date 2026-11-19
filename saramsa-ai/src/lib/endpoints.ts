/**
 * Every backend API path, relative to the `/api/v1` base that apiRequest
 * prepends (see `API_BASE` in apiRequest.ts). Paths have no trailing slash.
 *
 * Query strings are passed as `apiRequest` params (GET) rather than baked
 * into these paths, except where a helper below builds one explicitly.
 */

const enc = encodeURIComponent;

const project = (projectId: string) => `/projects/${enc(projectId)}`;

export const endpoints = {
  auth: {
    login: () => '/auth/login',
    refresh: () => '/auth/refresh',
    logout: () => '/auth/logout',
    passwordResetRequest: () => '/auth/password-reset/request',
    passwordResetConfirm: () => '/auth/password-reset/confirm',
  },

  me: () => '/me',

  workspaces: {
    list: () => '/workspaces',
    create: () => '/workspaces',
    detail: (workspaceId: string) => `/workspaces/${enc(workspaceId)}`,
    setDefault: (workspaceId: string) => `/workspaces/${enc(workspaceId)}/default`,
    transferOwnership: (workspaceId: string) => `/workspaces/${enc(workspaceId)}/transfer-ownership`,
    members: (workspaceId: string) => `/workspaces/${enc(workspaceId)}/members`,
    member: (workspaceId: string, userId: string) =>
      `/workspaces/${enc(workspaceId)}/members/${enc(userId)}`,
    invites: (workspaceId: string) => `/workspaces/${enc(workspaceId)}/invites`,
    invite: (workspaceId: string, inviteId: string) =>
      `/workspaces/${enc(workspaceId)}/invites/${enc(inviteId)}`,
  },

  invites: {
    detail: (token: string) => `/invites/${enc(token)}`,
    accept: (token: string) => `/invites/${enc(token)}/accept`,
    register: (token: string) => `/invites/${enc(token)}/register`,
  },

  projects: {
    list: () => '/projects',
    create: () => '/projects',
    detail: (projectId: string) => project(projectId),
    lastViewed: (projectId: string) => `${project(projectId)}/last-viewed`,
    members: (projectId: string) => `${project(projectId)}/members`,
    member: (projectId: string, userId: string) => `${project(projectId)}/members/${enc(userId)}`,
  },

  prompts: {
    list: () => '/admin/prompts',
    detail: (key: string) => `/admin/prompts/${enc(key)}`,
  },

  billing: {
    usage: () => '/billing/usage',
    subscription: () => '/billing/subscription',
    checkoutSessions: () => '/billing/checkout-sessions',
    portalSessions: () => '/billing/portal-sessions',
    cancelSubscription: () => '/billing/subscription/cancel',
    resumeSubscription: () => '/billing/subscription/resume',
  },

  integrations: {
    list: () => '/integrations',
    create: () => '/integrations',
    detail: (accountId: string) => `/integrations/${enc(accountId)}`,
    test: (accountId: string) => `/integrations/${enc(accountId)}/test`,
    projects: (accountId: string) => `/integrations/${enc(accountId)}/projects`,
    slackChannels: (accountId: string) => `/integrations/${enc(accountId)}/slack-channels`,
    asanaWorkspaces: () => '/integrations/asana-workspaces',
    slackOauthStart: () => '/integrations/slack/oauth/start',
  },

  feedback: {
    uploads: (projectId: string) => `${project(projectId)}/feedback-uploads`,
    datasets: (projectId: string) => `${project(projectId)}/feedback-datasets`,
    dataset: (projectId: string, datasetId: string) =>
      `${project(projectId)}/feedback-datasets/${enc(datasetId)}`,
    items: (projectId: string) => `${project(projectId)}/feedback-items`,
    sources: (projectId: string) => `${project(projectId)}/feedback-sources`,
    source: (projectId: string, sourceId: string) =>
      `${project(projectId)}/feedback-sources/${enc(sourceId)}`,
    syncSource: (projectId: string, sourceId: string) =>
      `${project(projectId)}/feedback-sources/${enc(sourceId)}/sync`,
    importSchedule: (projectId: string) => `${project(projectId)}/import-schedule`,
    importRunNow: (projectId: string) => `${project(projectId)}/import-schedule/run-now`,
  },

  productFeatures: {
    taxonomy: (projectId: string) => `${project(projectId)}/feature-taxonomy`,
    versions: (projectId: string) => `${project(projectId)}/feature-taxonomy/versions`,
    discover: (projectId: string) => `${project(projectId)}/feature-taxonomy/discover`,
    discovery: (projectId: string, discoveryId: string) =>
      `${project(projectId)}/feature-taxonomy/discoveries/${enc(discoveryId)}`,
  },

  analysisRuns: {
    list: (projectId: string) => `${project(projectId)}/analysis-runs`,
    create: (projectId: string) => `${project(projectId)}/analysis-runs`,
    latest: (projectId: string) => `${project(projectId)}/analysis-runs/latest`,
    detail: (projectId: string, runId: string) => `${project(projectId)}/analysis-runs/${enc(runId)}`,
    cancel: (projectId: string, runId: string) =>
      `${project(projectId)}/analysis-runs/${enc(runId)}/cancel`,
    retry: (projectId: string, runId: string) =>
      `${project(projectId)}/analysis-runs/${enc(runId)}/retry`,
    extractions: (projectId: string, runId: string) =>
      `${project(projectId)}/analysis-runs/${enc(runId)}/extractions`,
  },

  insights: {
    list: (projectId: string) => `${project(projectId)}/insights`,
    breakdown: (projectId: string) => `${project(projectId)}/insights/breakdown`,
    detail: (projectId: string, insightKey: string) => `${project(projectId)}/insights/${enc(insightKey)}`,
    review: (projectId: string, insightKey: string) =>
      `${project(projectId)}/insights/${enc(insightKey)}/review`,
    rules: (projectId: string) => `${project(projectId)}/insight-rules`,
    applyRules: (projectId: string) => `${project(projectId)}/insight-rules/apply`,
  },

  trends: {
    list: (projectId: string) => `${project(projectId)}/trends`,
    compare: (projectId: string) => `${project(projectId)}/trends/compare`,
    feature: (projectId: string, featureKey: string) =>
      `${project(projectId)}/trends/features/${enc(featureKey)}`,
  },

  digests: {
    subscription: () => '/digests/subscription',
    preview: () => '/digests/preview',
    sendNow: () => '/digests/send-now',
  },

  /**
   * TODO(work_items v1): legacy (pre-v1) paths, still served from the old
   * `/api` root. They are absolute (`/api/...`) so buildApiUrl sends them to
   * the server root instead of `/api/v1`. A follow-up migrates them to the
   * `/api/v1/projects/{projectId}/work-items|user-stories|...` routes.
   */
  legacyWorkItems: {
    // TODO(work_items v1)
    generate: () => '/api/insights/user-story-creation/',
    // TODO(work_items v1)
    submit: () => '/api/insights/user-story-submission/',
    // TODO(work_items v1)
    updateWorkItem: (workItemId: string) => `/api/insights/work-items/${enc(workItemId)}/update/`,
    // TODO(work_items v1)
    qualityRules: () => '/api/work-items/quality-rules/',
    // TODO(work_items v1)
    userStories: () => '/api/insights/user-stories/',
    // TODO(work_items v1)
    userStory: (userStoryId: string) => `/api/insights/user-stories/${enc(userStoryId)}/`,
    // TODO(work_items v1)
    deleteUserStory: (userStoryId: string) => `/api/insights/user-stories/${enc(userStoryId)}/delete/`,
    // TODO(work_items v1)
    deleteUserStoryItems: () => '/api/insights/user-stories/delete-items/',
    // TODO(work_items v1)
    removeUserStoryWorkItems: () => '/api/insights/user-stories/remove-work-items/',
    // TODO(work_items v1)
    review: () => '/api/work-items/review/',
    // TODO(work_items v1)
    reviewStats: () => '/api/work-items/review/stats/',
    // TODO(work_items v1)
    reviewApprove: () => '/api/work-items/review/approve/',
    // TODO(work_items v1)
    reviewDismiss: () => '/api/work-items/review/dismiss/',
    // TODO(work_items v1)
    reviewSnooze: () => '/api/work-items/review/snooze/',
    // TODO(work_items v1)
    reviewBatchApprove: () => '/api/work-items/review/batch-approve/',
    // TODO(work_items v1)
    reviewMerge: () => '/api/work-items/review/merge/',
    // TODO(work_items v1)
    reviewUpdate: () => '/api/work-items/review/update/',
  },
} as const;

export default endpoints;
