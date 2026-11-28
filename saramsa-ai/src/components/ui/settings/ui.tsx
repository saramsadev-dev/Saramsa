import type { ReactNode } from 'react';
import { cn } from '@/components/ui/utils';

export const btn =
  'inline-flex h-8 shrink-0 items-center justify-center whitespace-nowrap rounded-lg px-3 text-[13px] text-zinc-700 ring-1 ring-inset ring-zinc-300 transition hover:bg-zinc-100 disabled:cursor-not-allowed disabled:opacity-50 dark:text-zinc-200 dark:ring-zinc-700 dark:hover:bg-zinc-900';

export const btnPrimary =
  'inline-flex h-8 shrink-0 items-center justify-center whitespace-nowrap rounded-lg bg-orange-500 px-3.5 text-[13px] font-medium text-zinc-950 transition hover:bg-orange-400 disabled:cursor-not-allowed disabled:bg-zinc-200 disabled:text-zinc-500 dark:disabled:bg-zinc-800';

export const btnDanger =
  'inline-flex h-8 shrink-0 items-center justify-center whitespace-nowrap rounded-lg px-3 text-[13px] text-red-600 ring-1 ring-inset ring-red-200 transition hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-red-400 dark:ring-red-900 dark:hover:bg-red-950/40';

export const btnDangerSolid =
  'inline-flex h-8 shrink-0 items-center justify-center whitespace-nowrap rounded-lg bg-red-600 px-3 text-[13px] font-medium text-white transition hover:bg-red-500 disabled:cursor-not-allowed disabled:opacity-50';

export const input =
  'h-9 min-w-0 rounded-lg border border-zinc-200 bg-white px-3 text-sm text-zinc-800 placeholder-zinc-500 outline-none transition focus:border-zinc-300 focus:shadow-[0_0_0_3px_rgba(255,137,33,.15)] dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-200 dark:placeholder-zinc-500 dark:focus:border-zinc-700';

/** Floating confirm / menu surface, matching the project row's. */
export const popover =
  'z-50 rounded-xl bg-white p-4 text-left shadow-[0_12px_32px_-8px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 dark:bg-zinc-900 dark:shadow-[0_12px_32px_-8px_rgba(0,0,0,.7)] dark:ring-zinc-800';

export const subText = 'text-[13px] text-zinc-500';

export const okText = 'text-xs text-green-700 dark:text-green-400';

export const errorText = 'text-[13px] text-red-600 dark:text-red-400';

export function SectionTitle({ children }: { children: ReactNode }) {
  return <h2 className="text-[20px] font-medium text-zinc-900 dark:text-zinc-50">{children}</h2>;
}

/** One hairline-separated settings row; `label` gives it a fixed-width label column. */
export function Row({ label, children, className }: { label?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        'flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-zinc-300 py-3.5 dark:border-zinc-700',
        className,
      )}
    >
      {label !== undefined && <div className={cn(subText, 'w-full sm:w-40 sm:shrink-0')}>{label}</div>}
      {children}
    </div>
  );
}

export function capitalize(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}
