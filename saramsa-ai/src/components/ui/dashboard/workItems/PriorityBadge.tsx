import type { WorkItemPriority } from '@/types/api';
import { priorityNumber } from './workItemBuckets';

/** Badge colours: 1 critical red, 2 high orange, 3 medium yellow, 4 low green. */
export const PRIORITY_BADGE: Record<WorkItemPriority, string> = {
  critical: 'bg-red-500 text-white dark:bg-red-500/90',
  high: 'bg-orange-500 text-white dark:bg-orange-500/90',
  medium: 'bg-yellow-400 text-yellow-950 dark:bg-yellow-400/90',
  low: 'bg-green-500 text-white dark:bg-green-500/90',
};

export const PRIORITY_WORD: Record<WorkItemPriority, string> = {
  critical: 'Critical',
  high: 'High',
  medium: 'Medium',
  low: 'Low',
};

/** "1 · Critical" — the label used in the priority dropdown. */
export const priorityLabel = (priority: WorkItemPriority) => `${priorityNumber(priority)} · ${PRIORITY_WORD[priority]}`;

/** The priority as a number 1–4 in a coloured dot; the word is in the tooltip. */
export function PriorityBadge({ priority, className = '' }: { priority: WorkItemPriority; className?: string }) {
  const n = priorityNumber(priority);
  const tip = `Priority ${n} · ${PRIORITY_WORD[priority] ?? priority} (1 is most urgent)`;
  return (
    <span
      title={tip}
      aria-label={tip}
      data-priority={priority}
      className={`inline-grid h-[18px] min-w-[18px] shrink-0 place-items-center rounded-full px-1 font-mono text-[10.5px] font-semibold leading-none ${
        PRIORITY_BADGE[priority] ?? PRIORITY_BADGE.medium
      } ${className}`}
    >
      {n}
    </span>
  );
}
