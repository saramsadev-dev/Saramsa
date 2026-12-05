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
 * Impact order (the API's order too): priority (critical → low), then customers, then impact score
 * (both highest first); stable otherwise, so ties keep the API's order. Priority already weighs
 * severity; within one priority, the issue more customers report comes first.
 */
export function sortByImpact(items: WorkItem[]): WorkItem[] {
  return items
    .map((item, index) => ({ item, index, score: impactScoreOf(item), customers: customerCountOf(item) }))
    .sort(
      (a, b) =>
        (PRIORITY_RANK[a.item.priority] ?? 4) - (PRIORITY_RANK[b.item.priority] ?? 4) ||
        b.customers - a.customers ||
        b.score - a.score ||
        a.index - b.index,
    )
    .map((x) => x.item);
}

/** The area of drafts about no known feature. */
export const NO_AREA = '__none__';

/** A problem area: the drafts about one product feature (the run's features, as on Insights). */
export interface Area {
  key: string;
  name: string;
  /** `main` then `singles`, each in impact order: the order rows show and ↑/↓ follow. */
  items: WorkItem[];
  /** Drafts more than one customer reports, or of high or critical priority: shown when the area is open. */
  main: WorkItem[];
  /** One customer each, medium or low: folded behind "N single mentions". */
  singles: WorkItem[];
  /** Distinct customers across the area's drafts (one customer citing two drafts counts once). */
  customers: number;
}

/** The feedback ids behind an item, and how many more customers it counts without an id. */
function customerIds(item: WorkItem): { ids: Set<string>; uncounted: number } {
  const ids = new Set<string>();
  let uncounted = 0;
  for (const e of item.evidence ?? []) {
    if (e.feedbackItemId) ids.add(e.feedbackItemId);
    else uncounted += 1;
    if (e.duplicateIds) e.duplicateIds.forEach((id) => id && ids.add(id));
    else uncounted += e.duplicates ?? 0;
  }
  // The API's count may know customers the quotes don't show.
  return { ids, uncounted: uncounted + Math.max(0, customerCountOf(item) - ids.size - uncounted) };
}

const isSingle = (item: WorkItem) =>
  customerCountOf(item) <= 1 && item.priority !== 'critical' && item.priority !== 'high';

/**
 * Drafts grouped by problem area, the area most customers report first (then the one with the most
 * urgent draft, then by name); drafts about no feature last. `items` must be in impact order.
 */
export function groupByArea(items: WorkItem[], nameOf: (key: string) => string): Area[] {
  const byKey = new Map<string, WorkItem[]>();
  for (const item of items) {
    const key = item.featureKey || NO_AREA;
    byKey.set(key, [...(byKey.get(key) ?? []), item]);
  }
  const areas = Array.from(byKey, ([key, members]): Area => {
    const ids = new Set<string>();
    let uncounted = 0;
    for (const item of members) {
      const c = customerIds(item);
      c.ids.forEach((id) => ids.add(id));
      uncounted += c.uncounted;
    }
    const main = members.filter((i) => !isSingle(i));
    const singles = members.filter(isSingle);
    return {
      key,
      name: key === NO_AREA ? 'Not about a specific feature' : nameOf(key),
      items: [...main, ...singles],
      main,
      singles,
      customers: ids.size + uncounted,
    };
  });
  const best = (a: Area) => Math.min(...a.items.map((i) => PRIORITY_RANK[i.priority] ?? 4));
  return areas.sort(
    (a, b) =>
      Number(a.key === NO_AREA) - Number(b.key === NO_AREA) ||
      b.customers - a.customers ||
      best(a) - best(b) ||
      a.name.localeCompare(b.name),
  );
}

/** Areas open when the list first shows (the rest show only their heading). */
export const AREAS_OPEN = 5;

/** "customer_support" → "Customer support", for a feature key with no name. */
export const humanizeKey = (key: string) => {
  const words = key.replace(/[_-]+/g, ' ').trim();
  return words ? words[0].toUpperCase() + words.slice(1) : key;
};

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
