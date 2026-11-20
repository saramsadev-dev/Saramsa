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
    summaries: () => '/project-summaries',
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
  },

  productFeatures: {
    taxonomy: (projectId: string) => `${project(projectId)}/feature-taxonomy`,
    versions: (projectId: string) => `${project(projectId)}/feature-taxonomy/versions`,
    discover: (projectId: string) => `${project(projectId)}/feature-taxonomy/discover`,
    discovery: (projectId: string, discoveryId: string) =>
      `${project(projectId)}/feature-taxonomy/discoveries/${enc(discoveryId)}`,
  },

  analysisRuns: {
    recent: () => '/analysis-runs/recent',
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

  userStories: {
    list: (projectId: string) => `${project(projectId)}/user-stories`,
    create: (projectId: string) => `${project(projectId)}/user-stories`,
    detail: (projectId: string, storyId: string) => `${project(projectId)}/user-stories/${enc(storyId)}`,
    bulkDelete: (projectId: string) => `${project(projectId)}/user-stories/bulk-delete`,
  },

  workItems: {
    list: (projectId: string) => `${project(projectId)}/work-items`,
    stats: (projectId: string) => `${project(projectId)}/work-items/stats`,
    detail: (projectId: string, workItemId: string) => `${project(projectId)}/work-items/${enc(workItemId)}`,
    approve: (projectId: string, workItemId: string) =>
      `${project(projectId)}/work-items/${enc(workItemId)}/approve`,
    dismiss: (projectId: string, workItemId: string) =>
      `${project(projectId)}/work-items/${enc(workItemId)}/dismiss`,
    snooze: (projectId: string, workItemId: string) =>
      `${project(projectId)}/work-items/${enc(workItemId)}/snooze`,
    reopen: (projectId: string, workItemId: string) =>
      `${project(projectId)}/work-items/${enc(workItemId)}/reopen`,
    push: (projectId: string, workItemId: string) => `${project(projectId)}/work-items/${enc(workItemId)}/push`,
    rewrite: (projectId: string, workItemId: string) =>
      `${project(projectId)}/work-items/${enc(workItemId)}/rewrite`,
    bulkPush: (projectId: string) => `${project(projectId)}/work-items/push`,
    bulkApprove: (projectId: string) => `${project(projectId)}/work-items/bulk-approve`,
    bulkDelete: (projectId: string) => `${project(projectId)}/work-items/bulk-delete`,
    merge: (projectId: string) => `${project(projectId)}/work-items/merge`,
    qualityCheck: (projectId: string) => `${project(projectId)}/work-items/quality-check`,
    qualityRules: (projectId: string) => `${project(projectId)}/work-item-quality-rules`,
  },
} as const;

export default endpoints;
