'use client';

import { useEffect, useRef, useState } from 'react';
import { cn } from '@/components/ui/utils';
import type { ApiProject, ProjectSummary } from '@/types/api';
import { TRACKERS, isTracker } from './trackers';

/** Shared by the column header and every row so they stay aligned. */
export const ROW_GRID =
  'grid grid-cols-[minmax(0,1fr)_88px_32px] items-center gap-3 md:grid-cols-[minmax(0,1fr)_120px_220px_110px_110px_40px] md:gap-4';

const numberFormat = new Intl.NumberFormat('en-US');

export function formatRelative(iso: string, now = Date.now()): string {
  const then = new Date(iso);
  const minutes = Math.floor((now - then.getTime()) / 60_000);
  if (minutes < 1) return 'Just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.floor(hours / 24);
  if (days === 1) return 'Yesterday';
  if (days < 7) return `${days} days ago`;
  const sameYear = then.getFullYear() === new Date(now).getFullYear();
  return then.toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(sameYear ? {} : { year: 'numeric' }) });
}

function SentimentBar({ sentiment, className }: { sentiment: NonNullable<ProjectSummary['sentiment']>; className?: string }) {
  const total = sentiment.positive + sentiment.neutral + sentiment.negative;
  const share = (n: number) => (total ? (n / total) * 100 : 0);
  return (
    <div
      className={cn('flex h-1.5 overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800', className)}
      aria-hidden="true"
    >
      <span className="h-full bg-[#22c55e]" style={{ width: `${share(sentiment.positive)}%` }} />
      <span className="h-full bg-zinc-300 dark:bg-zinc-600" style={{ width: `${share(sentiment.neutral)}%` }} />
      <span className="h-full bg-[#ef4444]" style={{ width: `${share(sentiment.negative)}%` }} />
    </div>
  );
}

const negativeShare = (s: NonNullable<ProjectSummary['sentiment']>) => {
  const total = s.positive + s.neutral + s.negative;
  return total ? Math.round((s.negative / total) * 100) : 0;
};

function Dots() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <circle cx="3" cy="8" r="1.3" fill="currentColor" />
      <circle cx="8" cy="8" r="1.3" fill="currentColor" />
      <circle cx="13" cy="8" r="1.3" fill="currentColor" />
    </svg>
  );
}

interface ProjectRowProps {
  project: ApiProject;
  summary: ProjectSummary | undefined;
  first: boolean;
  onOpen: () => void;
  onEdit: () => void;
  onDelete: () => Promise<void>;
}

export function ProjectRow({ project, summary, first, onOpen, onEdit, onDelete }: ProjectRowProps) {
  const [menu, setMenu] = useState<'closed' | 'menu' | 'confirm'>('closed');
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const actionsRef = useRef<HTMLDivElement | null>(null);
  const canManage = project.role === 'owner' || project.role === 'admin';
  const link = project.externalLinks.find((l) => isTracker(l.provider));
  const tracker = link && isTracker(link.provider) ? TRACKERS[link.provider] : null;

  useEffect(() => {
    if (menu === 'closed') return;
    const onPointer = (event: MouseEvent) => {
      if (!actionsRef.current?.contains(event.target as Node)) setMenu('closed');
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMenu('closed');
    };
    document.addEventListener('mousedown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onPointer);
      document.removeEventListener('keydown', onKey);
    };
  }, [menu]);

  const confirmDelete = async () => {
    setDeleting(true);
    setDeleteError(null);
    try {
      await onDelete();
    } catch {
      setDeleteError('Could not delete. Try again.');
      setDeleting(false);
    }
  };

  return (
    <div
      data-row
      onClick={onOpen}
      className={cn(
        ROW_GRID,
        'relative cursor-pointer px-4 py-3 transition-colors hover:bg-zinc-50 sm:px-5 md:py-3.5 short:md:py-2.5 dark:hover:bg-zinc-900/60',
        !first && 'border-t border-zinc-200/80 dark:border-zinc-800/70',
      )}
    >
      <div className="min-w-0">
        <button
          type="button"
          className="block max-w-full truncate text-left text-sm font-medium text-zinc-900 outline-none focus-visible:underline dark:text-zinc-100"
        >
          {project.name}
        </button>
        <div className="mt-0.5 text-xs text-zinc-500">
          <span className="font-mono">{summary ? summary.workItemCount : '–'}</span> work items
        </div>
      </div>

      <div className="hidden min-w-0 items-center gap-2 text-sm text-zinc-600 md:flex dark:text-zinc-400">
        {tracker && link ? (
          <>
            {/* eslint-disable-next-line @next/next/no-img-element -- static brand SVG */}
            <img src={tracker.logo} alt={tracker.name} className={cn('h-[15px] w-[15px] shrink-0', tracker.logoClass)} />
            <span className="truncate font-mono text-xs">{link.externalKey || tracker.name}</span>
          </>
        ) : (
          <span className="text-zinc-400 dark:text-zinc-600">—</span>
        )}
      </div>

      <div className="min-w-0">
        {summary?.sentiment ? (
          <div className="flex items-center gap-3">
            <SentimentBar sentiment={summary.sentiment} className="w-full md:w-36" />
            <span className="hidden font-mono text-xs text-red-600 md:inline dark:text-red-400">
              {negativeShare(summary.sentiment)}%
            </span>
          </div>
        ) : summary ? (
          <span className="text-xs text-zinc-400 dark:text-zinc-600">
            <span className="md:hidden">—</span>
            <span className="hidden md:inline">No analysis yet</span>
          </span>
        ) : (
          <div className="h-1.5 w-full rounded-full bg-zinc-100 md:w-36 dark:bg-zinc-800/60" />
        )}
      </div>

      <div className="hidden text-right font-mono text-sm text-zinc-700 md:block dark:text-zinc-300">
        {summary ? numberFormat.format(summary.commentCount) : '–'}
      </div>

      <div className="hidden text-right text-xs text-zinc-500 md:block">
        {summary?.lastAnalysedAt ? formatRelative(summary.lastAnalysedAt) : '—'}
      </div>

      <div ref={actionsRef} className="relative flex justify-end" onClick={(e) => e.stopPropagation()}>
        {canManage && (
          <button
            type="button"
            aria-label={`Actions for ${project.name}`}
            aria-haspopup="menu"
            aria-expanded={menu === 'menu'}
            onClick={() => setMenu((m) => (m === 'closed' ? 'menu' : 'closed'))}
            className="grid h-7 w-7 place-items-center rounded-md text-zinc-400 transition hover:bg-zinc-100 hover:text-zinc-700 dark:text-zinc-600 dark:hover:bg-zinc-800 dark:hover:text-zinc-300"
          >
            <Dots />
          </button>
        )}

        {menu === 'menu' && (
          <div
            role="menu"
            aria-label={`Actions for ${project.name}`}
            className="absolute right-0 top-8 z-20 w-36 overflow-hidden rounded-lg bg-white py-1 text-sm shadow-[0_12px_32px_-8px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 dark:bg-[#141416] dark:shadow-[0_12px_32px_-8px_rgba(0,0,0,.7)] dark:ring-zinc-800"
          >
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setMenu('closed');
                onEdit();
              }}
              className="block w-full px-3 py-1.5 text-left text-zinc-700 transition hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800/80"
            >
              Edit
            </button>
            <button
              type="button"
              role="menuitem"
              onClick={() => setMenu('confirm')}
              className="block w-full px-3 py-1.5 text-left text-red-600 transition hover:bg-zinc-100 dark:text-red-400 dark:hover:bg-zinc-800/80"
            >
              Delete
            </button>
          </div>
        )}

        {menu === 'confirm' && (
          <div
            role="alertdialog"
            aria-label={`Delete ${project.name}?`}
            className="absolute right-0 top-8 z-20 w-72 rounded-xl bg-white p-4 text-left shadow-[0_12px_32px_-8px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 dark:bg-[#141416] dark:shadow-[0_12px_32px_-8px_rgba(0,0,0,.7)] dark:ring-zinc-800"
          >
            <p className="text-sm font-medium text-zinc-900 dark:text-zinc-100">Delete {project.name}?</p>
            <p className="mt-1 text-xs text-zinc-500">Its feedback, analyses and work items are deleted too.</p>
            {deleteError && (
              <p role="alert" className="mt-2 text-xs text-red-600 dark:text-red-400">
                {deleteError}
              </p>
            )}
            <div className="mt-3 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setMenu('closed')}
                className="h-8 rounded-lg px-3 text-sm text-zinc-500 transition hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deleting}
                onClick={confirmDelete}
                className="h-8 rounded-lg bg-red-600 px-3 text-sm font-medium text-white transition hover:bg-red-500 disabled:cursor-wait disabled:opacity-60"
              >
                {deleting ? 'Deleting…' : 'Delete'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
