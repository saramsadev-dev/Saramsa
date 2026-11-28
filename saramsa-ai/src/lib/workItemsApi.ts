import { apiRequest } from './apiRequest';
import { endpoints } from './endpoints';
import type {
  BulkPushResult,
  DismissReason,
  ExternalProvider,
  FeatureTaxonomy,
  Page,
  QualityCheckResult,
  UserStory,
  UserStoryCreate,
  WorkItem,
  WorkItemPriority,
  WorkItemQualityRules,
  WorkItemStats,
  WorkItemStatus,
  WorkItemUpdate,
} from '@/types/api';

// ─── user stories (generation runs) ──────────────────────────────────────

/**
 * Start generating work items from a finished analysis run (202; runs as a job).
 * A run that already has a completed generation is refused (409) unless `regenerate` is true;
 * one still generating is always refused (409).
 */
export async function startGeneration(
  projectId: string,
  analysisRunId: string,
  options: { regenerate?: boolean } = {},
): Promise<UserStory> {
  const body: UserStoryCreate = { analysisRunId };
  if (options.regenerate) body.regenerate = true;
  const res = await apiRequest('post', endpoints.userStories.create(projectId), body);
  return res.data as UserStory;
}

export async function getUserStory(projectId: string, storyId: string): Promise<UserStory> {
  const res = await apiRequest('get', endpoints.userStories.detail(projectId, storyId));
  return res.data as UserStory;
}

export async function listUserStories(
  projectId: string,
  params: { analysisRunId?: string; limit?: number; offset?: number } = {},
): Promise<Page<UserStory>> {
  const res = await apiRequest('get', endpoints.userStories.list(projectId), params);
  return res.data as Page<UserStory>;
}

export async function renameUserStory(projectId: string, storyId: string, title: string): Promise<UserStory> {
  const res = await apiRequest('patch', endpoints.userStories.detail(projectId, storyId), { title });
  return res.data as UserStory;
}

export async function deleteUserStory(projectId: string, storyId: string): Promise<void> {
  await apiRequest('delete', endpoints.userStories.detail(projectId, storyId));
}

export async function bulkDeleteUserStories(
  projectId: string,
  ids: string[],
): Promise<{ deleted: string[]; notFound: string[] }> {
  const res = await apiRequest('post', endpoints.userStories.bulkDelete(projectId), { ids });
  return res.data;
}

/**
 * Poll a user story until generation finishes. Resolves with the completed
 * story; rejects with the story's error when it fails.
 */
export async function waitForUserStory(
  projectId: string,
  storyId: string,
  { intervalMs = 2000, timeoutMs = 10 * 60 * 1000, signal }: { intervalMs?: number; timeoutMs?: number; signal?: AbortSignal } = {},
): Promise<UserStory> {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    if (signal?.aborted) throw new DOMException('Generation polling aborted', 'AbortError');
    const story = await getUserStory(projectId, storyId);
    if (story.status === 'completed') return story;
    if (story.status === 'failed') throw new Error(story.error || 'Work item generation failed');
    if (Date.now() > deadline) throw new Error('Work item generation timed out');
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
}

// ─── work items ──────────────────────────────────────────────────────────

export type WorkItemFilters = {
  status?: WorkItemStatus;
  featureKey?: string;
  userStoryId?: string;
  /** Items of every generation made from this analysis run. */
  analysisRunId?: string;
  priority?: WorkItemPriority;
};

/** One page of work items (limit max 200). */
export async function listWorkItems(
  projectId: string,
  filters: WorkItemFilters & { limit?: number; offset?: number } = {},
): Promise<Page<WorkItem>> {
  const params = Object.fromEntries(Object.entries(filters).filter(([, v]) => v !== undefined && v !== ''));
  const res = await apiRequest('get', endpoints.workItems.list(projectId), params);
  return res.data as Page<WorkItem>;
}

/** Every work item matching the filters, paging 200 at a time. */
export async function listAllWorkItems(projectId: string, filters: WorkItemFilters = {}): Promise<WorkItem[]> {
  const limit = 200;
  const items: WorkItem[] = [];
  for (let offset = 0; ; offset += limit) {
    const page = await listWorkItems(projectId, { ...filters, limit, offset });
    items.push(...page.items);
    if (page.items.length < limit || items.length >= page.total) return items;
  }
}

export async function getWorkItemStats(projectId: string): Promise<WorkItemStats> {
  const res = await apiRequest('get', endpoints.workItems.stats(projectId));
  return res.data as WorkItemStats;
}

export async function updateWorkItem(projectId: string, workItemId: string, fields: WorkItemUpdate): Promise<WorkItem> {
  const res = await apiRequest('patch', endpoints.workItems.detail(projectId, workItemId), fields);
  return res.data as WorkItem;
}

export async function deleteWorkItem(projectId: string, workItemId: string): Promise<void> {
  await apiRequest('delete', endpoints.workItems.detail(projectId, workItemId));
}

export async function bulkDeleteWorkItems(
  projectId: string,
  ids: string[],
): Promise<{ deleted: string[]; notFound: string[] }> {
  const res = await apiRequest('post', endpoints.workItems.bulkDelete(projectId), { ids });
  return res.data;
}

export async function approveWorkItem(projectId: string, workItemId: string): Promise<WorkItem> {
  const res = await apiRequest('post', endpoints.workItems.approve(projectId, workItemId));
  return res.data as WorkItem;
}

export async function bulkApproveWorkItems(
  projectId: string,
  ids: string[],
): Promise<{ items: WorkItem[]; notFound: string[] }> {
  const res = await apiRequest('post', endpoints.workItems.bulkApprove(projectId), { ids });
  return res.data;
}

export async function dismissWorkItem(projectId: string, workItemId: string, reason: DismissReason): Promise<WorkItem> {
  const res = await apiRequest('post', endpoints.workItems.dismiss(projectId, workItemId), { reason });
  return res.data as WorkItem;
}

/** Back to pending from dismissed, snoozed or approved (not merged or pushed). */
export async function reopenWorkItem(projectId: string, workItemId: string): Promise<WorkItem> {
  const res = await apiRequest('post', endpoints.workItems.reopen(projectId, workItemId));
  return res.data as WorkItem;
}

export async function snoozeWorkItem(projectId: string, workItemId: string, days: number): Promise<WorkItem> {
  const res = await apiRequest('post', endpoints.workItems.snooze(projectId, workItemId), { days });
  return res.data as WorkItem;
}

export type WorkItemRewrite = Pick<WorkItem, 'title' | 'description' | 'acceptanceCriteria'>;

/** Ask the model for a rewrite of the item; returns a proposal and saves nothing. */
export async function rewriteWorkItem(projectId: string, workItemId: string, instruction: string): Promise<WorkItemRewrite> {
  const res = await apiRequest('post', endpoints.workItems.rewrite(projectId, workItemId), { instruction });
  return res.data as WorkItemRewrite;
}

/** Merge `sourceId` into `targetId`; returns the target. */
export async function mergeWorkItems(projectId: string, sourceId: string, targetId: string): Promise<WorkItem> {
  const res = await apiRequest('post', endpoints.workItems.merge(projectId), { sourceId, targetId });
  return res.data as WorkItem;
}

/**
 * Push one item to the project's linked tracker. 422 `tracker_not_linked`
 * when the project has no linked tracker; the error's message says so.
 */
export async function pushWorkItem(
  projectId: string,
  workItemId: string,
  provider?: ExternalProvider,
): Promise<WorkItem> {
  const res = await apiRequest('post', endpoints.workItems.push(projectId, workItemId), provider ? { provider } : {});
  return res.data as WorkItem;
}

export async function pushWorkItems(
  projectId: string,
  ids: string[],
  provider?: ExternalProvider,
): Promise<BulkPushResult> {
  const res = await apiRequest('post', endpoints.workItems.bulkPush(projectId), provider ? { ids, provider } : { ids });
  return res.data as BulkPushResult;
}

/** Approve, then push (approve no longer pushes on its own). */
export async function approveAndPushWorkItem(
  projectId: string,
  workItemId: string,
  provider?: ExternalProvider,
): Promise<WorkItem> {
  await approveWorkItem(projectId, workItemId);
  return pushWorkItem(projectId, workItemId, provider);
}

/** The project's active feature list, or null when it has none yet (404). */
export async function getFeatureTaxonomy(projectId: string): Promise<FeatureTaxonomy | null> {
  try {
    const res = await apiRequest('get', endpoints.productFeatures.taxonomy(projectId));
    return res.data as FeatureTaxonomy;
  } catch (err) {
    if ((err as { response?: { status?: number } } | null)?.response?.status === 404) return null;
    throw err;
  }
}

export async function checkWorkItemQuality(projectId: string, ids: string[]): Promise<QualityCheckResult> {
  const res = await apiRequest('post', endpoints.workItems.qualityCheck(projectId), { ids });
  return res.data as QualityCheckResult;
}

export async function getQualityRules(projectId: string): Promise<WorkItemQualityRules> {
  const res = await apiRequest('get', endpoints.workItems.qualityRules(projectId));
  return res.data as WorkItemQualityRules;
}

export async function saveQualityRules(projectId: string, rules: WorkItemQualityRules): Promise<WorkItemQualityRules> {
  const res = await apiRequest('put', endpoints.workItems.qualityRules(projectId), rules);
  return res.data as WorkItemQualityRules;
}
