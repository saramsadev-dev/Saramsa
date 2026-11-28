import type { WorkItemType } from '@/types/api';

const TYPE_CLASS: Record<WorkItemType, string> = {
  bug: 'text-red-700 ring-red-200 dark:text-red-300 dark:ring-red-900/70',
  story: 'text-sky-700 ring-sky-200 dark:text-sky-300 dark:ring-sky-900/70',
  feature: 'text-violet-700 ring-violet-200 dark:text-violet-300 dark:ring-violet-900/70',
  task: 'text-zinc-600 ring-zinc-300 dark:text-zinc-300 dark:ring-zinc-700',
};

/** The work item type (bug / story / feature / task) as a small outlined tag. */
export function TypeBadge({ type, className = '' }: { type: WorkItemType; className?: string }) {
  return (
    <span
      title={`Type: ${type}`}
      data-type={type}
      className={`inline-flex h-[18px] shrink-0 items-center rounded px-1.5 text-[10.5px] font-medium leading-none ring-1 ring-inset ${
        TYPE_CLASS[type] ?? TYPE_CLASS.task
      } ${className}`}
    >
      {type}
    </span>
  );
}
