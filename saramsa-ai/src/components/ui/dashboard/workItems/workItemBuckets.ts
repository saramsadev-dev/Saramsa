import type { DismissReason, WorkItem } from '@/types/api';

export type Bucket = 'todo' | 'sent' | 'removed';

/** Which list an item belongs to; null for merged items, which are not shown. */
export function bucketOf(item: WorkItem): Bucket | null {
  if (item.status === 'merged') return null;
  if (item.pushStatus === 'pushed') return 'sent';
  if (item.status === 'dismissed') return 'removed';
  return 'todo';
}

export function splitBuckets(items: WorkItem[]): Record<Bucket, WorkItem[]> {
  const out: Record<Bucket, WorkItem[]> = { todo: [], sent: [], removed: [] };
  for (const item of items) {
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

const openedKey = (projectId: string) => `saramsa:wi-opened:${projectId}`;

/** Ids of the project's work items this browser has opened. */
export function loadOpened(projectId: string): Set<string> {
  try {
    const raw = window.localStorage.getItem(openedKey(projectId));
    const ids = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(ids) ? ids.filter((x) => typeof x === 'string') : []);
  } catch {
    return new Set();
  }
}

export function saveOpened(projectId: string, ids: Set<string>) {
  try {
    window.localStorage.setItem(openedKey(projectId), JSON.stringify(Array.from(ids)));
  } catch {
    // Storage blocked: "Not opened" just resets next visit.
  }
}
