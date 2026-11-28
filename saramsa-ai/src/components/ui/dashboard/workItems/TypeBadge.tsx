import type { WorkItemType } from '@/types/api';

/**
 * The work item type (bug / story / feature / task) as a small neutral outline pill, as in the
 * original Saramsa UI: one look for every type, so the sentiment and priority colours stand out.
 */
export function TypeBadge({ type, className = '' }: { type: WorkItemType; className?: string }) {
  return (
    <span
      title={`Type: ${type}`}
      data-type={type}
      className={`inline-flex h-[18px] shrink-0 items-center rounded-full border border-border/70 bg-background/60 px-2 text-[10px] font-semibold leading-none text-muted-foreground ${className}`}
    >
      {type}
    </span>
  );
}
