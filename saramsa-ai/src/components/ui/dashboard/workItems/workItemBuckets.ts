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
