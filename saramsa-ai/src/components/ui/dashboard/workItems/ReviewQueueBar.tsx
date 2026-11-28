'use client';

import { useEffect, useState } from 'react';
import { getApiErrorMessage } from '@/lib/apiRequest';
import * as workItemsApi from '@/lib/workItemsApi';
import type { WorkItem, WorkItemPriority, WorkItemStats, WorkItemStatus } from '@/types/api';
import { actionBtn } from './WorkItemDetail';
import { ModalShell, primaryBtn } from './ModalShell';
import { PriorityBadge, priorityLabel } from './PriorityBadge';
import type { QueueFilters } from './useProjectWorkItems';

const STATUS_OPTIONS: { value: '' | WorkItemStatus; label: string }[] = [
  { value: '', label: 'Any status' },
  { value: 'pending', label: 'Pending' },
  { value: 'approved', label: 'Approved' },
  { value: 'snoozed', label: 'Snoozed' },
  { value: 'dismissed', label: 'Removed' },
];
const PRIORITIES: WorkItemPriority[] = ['critical', 'high', 'medium', 'low'];

const selectClass =
  'h-8 rounded-lg bg-white px-2 text-[13px] text-zinc-700 ring-1 ring-zinc-300 outline-none focus:ring-zinc-500 dark:bg-zinc-950 dark:text-zinc-300 dark:ring-zinc-700';

function Stat({ label, value, delta }: { label: string; value: number | null; delta?: number | null }) {
  return (
    <div className="min-w-[92px]">
      <div className="text-[11px] tracking-wide text-zinc-500 uppercase">{label}</div>
      <div className="mt-0.5 flex items-baseline gap-1.5">
        <span className="font-mono text-lg text-zinc-900 dark:text-zinc-100">{value ?? '–'}</span>
        {delta ? <span className="text-xs text-green-700 dark:text-green-400">+{delta} this week</span> : null}
      </div>
    </div>
  );
}

/**
 * The All analyses scope's review-queue strip: project-wide stats (`GET /work-items/stats`),
 * status / priority / feature filters, Approve all and Merge into….
 */
export function ReviewQueueBar({
  projectId,
  refreshKey,
  filters,
  onFiltersChange,
  features,
  canEdit,
  pendingCount,
  onApproveAll,
  mergeSources,
  mergeTargets,
  onMerge,
}: {
  projectId: string;
  /** Change it to reload the stats (after an action). */
  refreshKey: number;
  filters: QueueFilters;
  onFiltersChange: (f: QueueFilters) => void;
  features: { key: string; name: string }[];
  canEdit: boolean;
  /** Pending stories in the loaded list that Approve all would approve. */
  pendingCount: number;
  onApproveAll: () => Promise<void>;
  /** Ticked stories to merge. */
  mergeSources: WorkItem[];
  /** Stories they can be merged into (the open ones of the list). */
  mergeTargets: WorkItem[];
  onMerge: (targetId: string) => Promise<void>;
}) {
  const [stats, setStats] = useState<WorkItemStats | null>(null);
  const [approving, setApproving] = useState(false);

  useEffect(() => {
    let active = true;
    workItemsApi
      .getWorkItemStats(projectId)
      .then((s) => active && setStats(s))
      .catch(() => active && setStats(null));
    return () => {
      active = false;
    };
  }, [projectId, refreshKey]);

  return (
    <div className="border-b border-zinc-200 px-4 py-3 sm:px-6 dark:border-zinc-800" data-review-queue>
      <div className="flex flex-wrap items-end gap-x-8 gap-y-3">
        <Stat label="Pending" value={stats?.pending ?? null} />
        <Stat label="Approved" value={stats?.approved ?? null} delta={stats?.approvedThisWeek} />
        <Stat label="Removed" value={stats?.dismissed ?? null} delta={stats?.dismissedThisWeek} />
        <Stat label="Snoozed" value={stats?.snoozed ?? null} />
        <div className="flex-1" />
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by status"
            value={filters.status ?? ''}
            onChange={(e) => onFiltersChange({ ...filters, status: (e.target.value || undefined) as QueueFilters['status'] })}
            className={selectClass}
          >
            {STATUS_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by priority"
            value={filters.priority ?? ''}
            onChange={(e) => onFiltersChange({ ...filters, priority: (e.target.value || undefined) as QueueFilters['priority'] })}
            className={selectClass}
          >
            <option value="">Any priority</option>
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {priorityLabel(p)}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by feature"
            value={filters.featureKey ?? ''}
            onChange={(e) => onFiltersChange({ ...filters, featureKey: e.target.value || undefined })}
            className={`${selectClass} max-w-[180px]`}
          >
            <option value="">Any feature</option>
            {features.map((f) => (
              <option key={f.key} value={f.key}>
                {f.name}
              </option>
            ))}
          </select>
          {canEdit && (
            <button
              type="button"
              disabled={pendingCount === 0 || approving}
              onClick={async () => {
                setApproving(true);
                try {
                  await onApproveAll();
                } finally {
                  setApproving(false);
                }
              }}
              className={`${actionBtn} h-8`}
            >
              {approving ? 'Approving…' : `Approve all${pendingCount ? ` (${pendingCount})` : ''}`}
            </button>
          )}
          {canEdit && <MergeButton sources={mergeSources} targets={mergeTargets} onMerge={onMerge} />}
        </div>
      </div>
    </div>
  );
}

function MergeButton({
  sources,
  targets,
  onMerge,
}: {
  sources: WorkItem[];
  targets: WorkItem[];
  onMerge: (targetId: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        disabled={sources.length === 0}
        title={sources.length === 0 ? 'Tick the stories to merge first' : undefined}
        onClick={() => setOpen(true)}
        className={`${actionBtn} h-8`}
      >
        Merge into…
      </button>
      {open && <MergeDialog sources={sources} targets={targets} onMerge={onMerge} onClose={() => setOpen(false)} />}
    </>
  );
}

/** Pick the story the ticked ones are merged into; it keeps their evidence, they disappear. */
export function MergeDialog({
  sources,
  targets,
  onMerge,
  onClose,
}: {
  sources: WorkItem[];
  targets?: WorkItem[];
  onMerge: (targetId: string) => Promise<void>;
  onClose: () => void;
}) {
  // Ticked stories first: merging the rest into one of them is the usual case.
  const sourceIds = new Set(sources.map((s) => s.id));
  const candidates = [...sources, ...(targets ?? []).filter((t) => !sourceIds.has(t.id))];
  const [targetId, setTargetId] = useState<string>(candidates[0]?.id ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const merging = sources.filter((s) => s.id !== targetId);

  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      await onMerge(targetId);
      onClose();
    } catch (err) {
      setError(getApiErrorMessage(err, 'Could not merge.'));
      setBusy(false);
    }
  };

  return (
    <ModalShell label="Merge user stories" onClose={onClose} dismissable={!busy} width="max-w-[520px]">
      <div className="text-lg text-zinc-950 dark:text-zinc-50">Merge user stories</div>
      <p className="mt-1 text-sm text-zinc-500">
        Choose the story to keep. The other {merging.length === 1 ? 'one is' : `${merging.length} are`} merged into it: their
        comments are added to it and they disappear from the list.
      </p>
      <div role="radiogroup" aria-label="Merge into" className="mt-4 max-h-72 space-y-1 overflow-y-auto">
        {candidates.map((t) => (
          <label
            key={t.id}
            className={`flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-sm ${
              t.id === targetId ? 'bg-zinc-100 dark:bg-zinc-900' : 'hover:bg-zinc-50 dark:hover:bg-zinc-900/60'
            }`}
          >
            <input type="radio" name="merge-target" checked={t.id === targetId} onChange={() => setTargetId(t.id)} />
            <PriorityBadge priority={t.priority} />
            <span className="truncate text-zinc-800 dark:text-zinc-200">{t.title}</span>
          </label>
        ))}
      </div>
      {error && <p className="mt-3 text-sm text-red-600 dark:text-red-400">{error}</p>}
      <div className="mt-6 flex justify-end gap-2">
        <button type="button" disabled={busy} onClick={onClose} className={actionBtn}>
          Cancel
        </button>
        <button type="button" disabled={busy || !targetId || merging.length === 0} onClick={() => void confirm()} className={primaryBtn}>
          {busy ? 'Merging…' : `Merge ${merging.length} into this`}
        </button>
      </div>
    </ModalShell>
  );
}
