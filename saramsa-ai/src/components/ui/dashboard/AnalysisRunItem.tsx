'use client';

import { useEffect, useRef, useState } from 'react';
import type { AnalysisHistoryEntry } from '@/store/features/analysis/analysisSlice';
import { FloatingPanel } from '../floating-panel';
import { plural } from '@/lib/plural';
import { runName } from '@/lib/runName';

interface AnalysisRunItemProps {
  entry: AnalysisHistoryEntry;
  isActive: boolean;
  onClick: () => void;
  onRename: (id: string, name: string) => void;
  onDelete?: (id: string) => Promise<void>;
  onCancel?: (id: string, taskId: string) => Promise<void>;
  /** Continue a failed or partial run (offered in the row menu). */
  onRetry?: (id: string) => void;
  index: number;
  totalCount?: number;
}

/** A run's display name (see ``runName``): old auto timestamp names become "Analysis #n". */
export function runDisplayName(entry: AnalysisHistoryEntry, index = 0, totalCount?: number): string {
  const number = entry.display_number ?? (totalCount != null ? totalCount - index : index + 1);
  return runName(entry.name, number);
}

const menuItem =
  'block w-full px-3 py-1.5 text-left transition hover:bg-zinc-100 dark:hover:bg-zinc-800/80';
const menuClass =
  'z-50 overflow-hidden rounded-lg bg-white py-1 text-sm shadow-[0_12px_32px_-8px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 dark:bg-zinc-900 dark:shadow-[0_12px_32px_-8px_rgba(0,0,0,.7)] dark:ring-zinc-800';

export function AnalysisRunItem({ entry, isActive, onClick, onRename, onDelete, onCancel, onRetry, index, totalCount }: AnalysisRunItemProps) {
  const isRunning = entry.status === 'analyzing';
  const isFailed = entry.status === 'failed';
  const isPartial = entry.status === 'partial';
  const isCancelled = entry.status === 'cancelled';
  const name = runDisplayName(entry, index, totalCount);

  const [menu, setMenu] = useState<'closed' | 'menu' | 'confirm'>('closed');
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState('');
  const [deleting, setDeleting] = useState(false);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (editing) inputRef.current?.select();
  }, [editing]);

  const date = (() => {
    const d = new Date(entry.analysis_date);
    return isNaN(d.getTime()) ? '' : d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  })();

  const save = () => {
    const trimmed = value.trim();
    if (trimmed && trimmed !== name) onRename(entry.id, trimmed);
    setEditing(false);
  };

  const status = isRunning
    ? { text: 'Analysing', cls: 'text-orange-600 dark:text-orange-400' }
    : isFailed
      ? { text: 'Failed', cls: 'text-red-600 dark:text-red-400' }
      : isPartial
        ? { text: 'Partial', cls: 'text-zinc-500' }
        : isCancelled
          ? { text: 'Cancelled', cls: 'text-zinc-500' }
          : null;

  const canCancel = isRunning && !!onCancel && !!entry.task_id;
  const feedbackCount = Math.max(0, entry.comments_count - (entry.skipped_count ?? 0));
  const hasMenu = !isRunning || canCancel;
  const canRetry = !!onRetry && (isFailed || isPartial) && !entry.id.startsWith('analyzing_');
  const progress = entry.progress;
  const progressPct =
    progress && progress.total > 0 ? Math.min(100, Math.round(((progress.classified + progress.failed) / progress.total) * 100)) : null;

  return (
    <div
      className={`group relative rounded-lg transition ${
        isActive ? 'bg-zinc-900/[0.06] dark:bg-zinc-900' : 'hover:bg-zinc-900/[0.03] dark:hover:bg-zinc-900/60'
      }`}
    >
      {editing ? (
        <div className="px-3 py-2">
          <input
            ref={inputRef}
            value={value}
            aria-label="Analysis name"
            onChange={(e) => setValue(e.target.value)}
            onBlur={save}
            onKeyDown={(e) => {
              if (e.key === 'Enter') save();
              if (e.key === 'Escape') setEditing(false);
            }}
            className="w-full rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm text-zinc-900 outline-none focus:shadow-[0_0_0_3px_rgba(255,137,33,.15)] dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-100"
          />
        </div>
      ) : (
        <button
          type="button"
          onClick={onClick}
          aria-current={isActive ? 'true' : undefined}
          className="flex w-full flex-col gap-[3px] px-3 py-2.5 pr-9 text-left text-[13px]"
        >
          <span className={`truncate ${isCancelled ? 'text-zinc-500' : 'text-zinc-900 dark:text-zinc-100'}`}>{name}</span>
          {/* Date and counts wrap onto a second line rather than truncating "(+1 skipped)". */}
          <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-xs text-zinc-500">
            {date && <span className="whitespace-nowrap">{date}</span>}
            {/* Feedback only, like the overview's Comments tile; skipped lines once known. */}
            <span className="whitespace-nowrap">
              <span className="font-mono">{feedbackCount.toLocaleString('en-US')}</span> {plural(feedbackCount, 'comment')}
              {!!entry.skipped_count && <span> (+{entry.skipped_count.toLocaleString('en-US')} skipped)</span>}
            </span>
            {status ? (
              <span className={`ml-auto shrink-0 ${status.cls}`}>{status.text}</span>
            ) : (
              isActive && <span className="ml-auto shrink-0 text-orange-600 dark:text-orange-400">Viewing</span>
            )}
          </span>
          {isRunning && (
            <span
              className="mt-1.5 block h-0.5 w-full overflow-hidden rounded-sm bg-zinc-200 dark:bg-zinc-800"
              role="progressbar"
              aria-label={`Progress of ${name}`}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={progressPct ?? undefined}
            >
              {progressPct !== null ? (
                <span className="block h-full bg-orange-500 transition-[width] duration-500" style={{ width: `${progressPct}%` }} />
              ) : (
                <span className="block h-full w-2/5 animate-[run-progress_1.6s_ease-in-out_infinite] bg-orange-500" />
              )}
            </span>
          )}
        </button>
      )}

      {hasMenu && !editing && (
        <button
          ref={buttonRef}
          type="button"
          aria-label={`Actions for ${name}`}
          aria-haspopup="menu"
          aria-expanded={menu === 'menu'}
          onClick={() => setMenu((m) => (m === 'closed' ? 'menu' : 'closed'))}
          className={`absolute right-1.5 top-2 grid h-6 w-6 place-items-center rounded-md text-zinc-500 transition hover:bg-zinc-200 hover:text-zinc-700 focus-visible:opacity-100 dark:text-zinc-500 dark:hover:bg-zinc-800 dark:hover:text-zinc-200 ${
            menu !== 'closed' ? 'opacity-100' : 'opacity-0 group-hover:opacity-100'
          }`}
        >
          <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
            <circle cx="3" cy="8" r="1.3" fill="currentColor" />
            <circle cx="8" cy="8" r="1.3" fill="currentColor" />
            <circle cx="13" cy="8" r="1.3" fill="currentColor" />
          </svg>
        </button>
      )}

      {menu === 'menu' && (
        <FloatingPanel anchorRef={buttonRef} onClose={() => setMenu('closed')} role="menu" aria-label={`Actions for ${name}`} className={`w-36 ${menuClass}`}>
          {canCancel ? (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setMenu('closed');
                void onCancel!(entry.id, entry.task_id!);
              }}
              className={`${menuItem} text-zinc-700 dark:text-zinc-300`}
            >
              Cancel
            </button>
          ) : (
            <>
              {canRetry && (
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenu('closed');
                    onRetry!(entry.id);
                  }}
                  className={`${menuItem} text-zinc-700 dark:text-zinc-300`}
                >
                  Retry
                </button>
              )}
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setMenu('closed');
                  setValue(name);
                  setEditing(true);
                }}
                className={`${menuItem} text-zinc-700 dark:text-zinc-300`}
              >
                Rename
              </button>
              {onDelete && (
                <button type="button" role="menuitem" onClick={() => setMenu('confirm')} className={`${menuItem} text-red-600 dark:text-red-400`}>
                  Delete
                </button>
              )}
            </>
          )}
        </FloatingPanel>
      )}

      {menu === 'confirm' && (
        <FloatingPanel
          anchorRef={buttonRef}
          onClose={() => !deleting && setMenu('closed')}
          role="alertdialog"
          aria-label={`Delete ${name}?`}
          className={`w-64 p-4 ${menuClass}`}
        >
          <div className="text-sm text-zinc-900 dark:text-zinc-100">Delete this analysis?</div>
          <div className="mt-3 flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setMenu('closed')}
              disabled={deleting}
              className="h-8 rounded-lg px-3 text-sm text-zinc-600 transition hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={deleting}
              onClick={async () => {
                setDeleting(true);
                try {
                  await onDelete?.(entry.id);
                } finally {
                  setDeleting(false);
                  setMenu('closed');
                }
              }}
              className="h-8 rounded-lg bg-red-600 px-3 text-sm text-white transition hover:bg-red-500 disabled:opacity-60"
            >
              {deleting ? 'Deleting…' : 'Delete'}
            </button>
          </div>
        </FloatingPanel>
      )}
    </div>
  );
}
