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

/**
 * How many distinct customer comments cite the item. The API sends `customerCount`; older responses
 * don't, so count the distinct feedback ids behind the quotes and their folded-in copies (evidence
 * saved before `duplicateIds` existed only has a `duplicates` count, which is added as is).
 */
export function customerCountOf(item: WorkItem): number {
  if (typeof item.customerCount === 'number' && Number.isFinite(item.customerCount)) return item.customerCount;
  const ids = new Set<string>();
  let uncounted = 0;
  for (const e of item.evidence ?? []) {
    if (e.feedbackItemId) ids.add(e.feedbackItemId);
    else uncounted += 1;
    if (e.duplicateIds) e.duplicateIds.forEach((id) => id && ids.add(id));
    else uncounted += e.duplicates ?? 0;
  }
  return ids.size + uncounted;
}

/** "12 customers" / "1 customer". */
export const customersLabel = (count: number) => `${count} ${count === 1 ? 'customer' : 'customers'}`;

/** The item's sortable impact (higher is more); the priority score on older responses, else 0. */
export function impactScoreOf(item: WorkItem): number {
  const score = typeof item.impactScore === 'number' ? item.impactScore : item.priorityBreakdown?.score;
  return typeof score === 'number' && Number.isFinite(score) ? score : 0;
}

/**
 * Impact order: priority (critical → low), then impact score, then customers (both highest first);
 * stable otherwise, so ties keep the API's order.
 */
export function sortByImpact(items: WorkItem[]): WorkItem[] {
  return items
    .map((item, index) => ({ item, index, score: impactScoreOf(item), customers: customerCountOf(item) }))
    .sort(
      (a, b) =>
        (PRIORITY_RANK[a.item.priority] ?? 4) - (PRIORITY_RANK[b.item.priority] ?? 4) ||
        b.score - a.score ||
        b.customers - a.customers ||
        a.index - b.index,
    )
    .map((x) => x.item);
}

/** Each list shows its highest-impact rows first; the rest are collapsed behind "Show N more". */
export const TOP_ROWS_SHOWN = 25;

export function splitBuckets(items: WorkItem[]): Record<Bucket, WorkItem[]> {
  const out: Record<Bucket, WorkItem[]> = { todo: [], sent: [], snoozed: [], removed: [] };
  for (const item of sortByImpact(items)) {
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
