'use client';

import { useCallback, useRef, useState } from 'react';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { cn } from '@/components/ui/utils';
import { getApiErrorMessage } from '@/lib/apiRequest';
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
  const total = sentiment.positive + sentiment.neutral + sentiment.negative + (sentiment.mixed ?? 0) + (sentiment.none ?? 0);
  const share = (n: number) => (total ? (n / total) * 100 : 0);
  const label = `Sentiment: ${Math.round(share(sentiment.positive))}% positive, ${Math.round(
    share(sentiment.neutral),
  )}% neutral, ${Math.round(share(sentiment.negative))}% negative, ${Math.round(share(sentiment.mixed ?? 0))}% mixed, ${Math.round(share(sentiment.none ?? 0))}% no opinion`;
  return (
    <div
      className={cn('flex h-1.5 overflow-hidden rounded-full bg-secondary', className)}
      role="img"
      aria-label={label}
      title={label}
    >
      {/* The Saramsa sentiment colours: positive brand orange, negative brand red, neutral grey. */}
      <span className="h-full bg-saramsa-brand" style={{ width: `${share(sentiment.positive)}%` }} />
      <span className="h-full bg-muted-foreground/30" style={{ width: `${share(sentiment.neutral)}%` }} />
      <span className="h-full bg-saramsa-gradient-to" style={{ width: `${share(sentiment.negative)}%` }} />
      <span className="h-full bg-violet-500" style={{ width: `${share(sentiment.mixed ?? 0)}%` }} />
      <span className="h-full bg-slate-500" style={{ width: `${share(sentiment.none ?? 0)}%` }} />
    </div>
  );
}

const negativeShare = (s: NonNullable<ProjectSummary['sentiment']>) => {
  const total = s.positive + s.neutral + s.negative + (s.mixed ?? 0) + (s.none ?? 0);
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
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const close = useCallback(() => setMenu('closed'), []);
  const canManage = project.role === 'owner' || project.role === 'admin';
  const link = project.externalLinks.find((l) => isTracker(l.provider));
  const tracker = link && isTracker(link.provider) ? TRACKERS[link.provider] : null;

  const confirmDelete = async () => {
    setDeleting(true);
    setDeleteError(null);
    try {
      await onDelete();
    } catch (err) {
      setDeleteError(getApiErrorMessage(err, 'Could not delete. Try again.'));
      setDeleting(false);
    }
  };

  return (
    <div
      data-row
      onClick={onOpen}
      className={cn(
        ROW_GRID,
        'relative cursor-pointer px-4 py-3 transition-colors hover:bg-secondary/40 sm:px-5 md:py-3.5 short:md:py-2.5',
        !first && 'border-t border-border/60',
      )}
    >
      <div className="min-w-0">
        <button
          type="button"
          className="block max-w-full truncate rounded-sm text-left text-sm font-medium text-foreground outline-none focus-visible:underline focus-visible:ring-2 focus-visible:ring-saramsa-brand focus-visible:ring-offset-2 focus-visible:ring-offset-background"
        >
          {project.name}
        </button>
        {project.description?.trim() && (
          <div className="mt-0.5 truncate text-xs text-zinc-500" title={project.description}>
            {project.description}
          </div>
        )}
        <div className="mt-0.5 text-xs text-zinc-500">
          <span className="font-mono">{summary ? summary.workItemCount : '–'}</span>{' '}
          {summary && summary.workItemCount === 1 ? 'user story' : 'user stories'}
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
          <span className="text-zinc-500">—</span>
        )}
      </div>

      <div className="min-w-0">
        {summary?.sentiment ? (
          <div className="flex items-center gap-3">
            <SentimentBar sentiment={summary.sentiment} className="w-full md:w-36" />
            <span className="hidden font-mono text-xs text-saramsa-gradient-to md:inline">
              {negativeShare(summary.sentiment)}%
            </span>
          </div>
        ) : summary ? (
          <span className="text-xs text-zinc-500">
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

      <div className="flex justify-end" onClick={(e) => e.stopPropagation()}>
        {(canManage || project.canDelete) && (
          <button
            ref={buttonRef}
            type="button"
            aria-label={`Actions for ${project.name}`}
            aria-haspopup="menu"
            aria-expanded={menu === 'menu'}
            onClick={() => setMenu((m) => (m === 'closed' ? 'menu' : 'closed'))}
            className="grid h-7 w-7 place-items-center rounded-md text-zinc-500 transition hover:bg-zinc-100 hover:text-zinc-700 dark:hover:bg-zinc-800 dark:hover:text-zinc-300"
          >
            <Dots />
          </button>
        )}

        {menu === 'menu' && (
          <FloatingPanel
            anchorRef={buttonRef}
            onClose={close}
            role="menu"
            aria-label={`Actions for ${project.name}`}
            className="z-50 w-36 overflow-hidden rounded-lg bg-white py-1 text-sm shadow-[0_12px_32px_-8px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 dark:bg-zinc-900 dark:shadow-[0_12px_32px_-8px_rgba(0,0,0,.7)] dark:ring-zinc-800"
          >
            {canManage && (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setMenu('closed');
                  onEdit();
                }}
                className="block w-full px-3 py-1.5 text-left text-zinc-700 outline-none transition hover:bg-zinc-100 focus-visible:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800/80 dark:focus-visible:bg-zinc-800/80"
              >
                Edit
              </button>
            )}
            {project.canDelete && (
              <button
                type="button"
                role="menuitem"
                onClick={() => setMenu('confirm')}
                className="block w-full px-3 py-1.5 text-left text-red-600 outline-none transition hover:bg-zinc-100 focus-visible:bg-zinc-100 dark:text-red-400 dark:hover:bg-zinc-800/80 dark:focus-visible:bg-zinc-800/80"
              >
                Delete
              </button>
            )}
          </FloatingPanel>
        )}

        {menu === 'confirm' && (
          <FloatingPanel
            anchorRef={buttonRef}
            onClose={close}
            role="alertdialog"
            aria-label={`Delete ${project.name}?`}
            className="z-50 w-72 rounded-xl bg-white p-4 text-left shadow-[0_12px_32px_-8px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 dark:bg-zinc-900 dark:shadow-[0_12px_32px_-8px_rgba(0,0,0,.7)] dark:ring-zinc-800"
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
          </FloatingPanel>
        )}
      </div>
    </div>
  );
}
