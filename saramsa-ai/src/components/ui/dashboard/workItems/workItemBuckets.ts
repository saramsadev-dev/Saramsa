import type { DismissReason, WorkItem, WorkItemPriority } from '@/types/api';

export type Bucket = 'todo' | 'sent' | 'snoozed' | 'removed';

/**
 * Which list an item belongs to; null for merged items, which are not shown.
 * The API reports an item whose snooze has run out as `pending`, so `snoozed` is a live snooze.
 */
export function bucketOf(item: WorkItem): Bucket | null {
  if (item.status === 'merged') return null;
  if (item.pushStatus === 'pushed') return 'sent';
  if (item.status === 'dismissed') return 'removed';
  if (item.status === 'snoozed') return 'snoozed';
  return 'todo';
}

const PRIORITY_RANK: Record<WorkItemPriority, number> = { critical: 0, high: 1, medium: 2, low: 3 };

/** 1 (critical) … 4 (low): the Jira / Azure DevOps convention, 1 is most urgent. */
export const priorityNumber = (priority: WorkItemPriority) => (PRIORITY_RANK[priority] ?? 2) + 1;

/** How many comments back an item, near-identical copies included. */
export const commentCount = (item: WorkItem) =>
  (item.evidence ?? []).reduce((n, e) => n + 1 + (e.duplicates ?? 0), 0);

/** Priority first (critical → low), then the most-commented first; stable otherwise. */
export function sortByPriority(items: WorkItem[]): WorkItem[] {
  return items
    .map((item, index) => ({ item, index }))
    .sort(
      (a, b) =>
        (PRIORITY_RANK[a.item.priority] ?? 4) - (PRIORITY_RANK[b.item.priority] ?? 4) ||
        commentCount(b.item) - commentCount(a.item) ||
        a.index - b.index,
    )
    .map((x) => x.item);
}

export function splitBuckets(items: WorkItem[]): Record<Bucket, WorkItem[]> {
  const out: Record<Bucket, WorkItem[]> = { todo: [], sent: [], snoozed: [], removed: [] };
  for (const item of sortByPriority(items)) {
    const bucket = bucketOf(item);
    if (bucket) out[bucket].push(item);
  }
  return out;
}

export const REMOVE_REASONS: { reason: DismissReason; label: string }[] = [
  { reason: 'duplicate', label: 'Duplicate' },
  { reason: 'already_known', label: 'Already known' },
  { reason: 'will_not_fix', label: "Won't fix" },
  { reason: 'not_relevant', label: 'Not relevant' },
];

/**
 * The count and words above an item's quotes. People only when every quote has a known author,
 * and then each person once (one customer may have written several of the comments); most imports
 * don't say who wrote a comment, so a count of comments is all we know.
 */
export function evidenceLabel(evidence: WorkItem['evidence']): { count: number; label: string } {
  const authors = evidence.map((e) => e.author?.trim().toLowerCase() ?? '');
  if (authors.length > 0 && authors.every(Boolean)) {
    const count = new Set(authors).size;
    return { count, label: count === 1 ? 'customer says this' : 'customers say this' };
  }
  const count = evidence.length;
  return { count, label: count === 1 ? 'comment says this' : 'comments say this' };
}

export const reasonLabel = (reason: DismissReason | null) =>
  REMOVE_REASONS.find((r) => r.reason === reason)?.label ?? 'Removed';

/** Acceptance criteria are one string on the API; the editor shows one line per criterion. */
export function splitCriteria(text: string): string[] {
  return (text ?? '')
    .split(/\r?\n/)
    .map((line) => line.replace(/^\s*(?:[-*•–]|\d+[.)])\s+/, '').trim())
    .filter(Boolean);
}

export const joinCriteria = (lines: string[]) =>
  lines
    .map((l) => l.trim())
    .filter(Boolean)
    .join('\n');
