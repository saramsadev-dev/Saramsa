'use client';

import { AnalysisRunItem } from './AnalysisRunItem';
import type { AnalysisHistoryEntry } from '@/store/features/analysis/analysisSlice';

interface AnalysisRunListProps {
  /** Shown in the header, next to the Project settings gear. */
  projectName?: string | null;
  entries: AnalysisHistoryEntry[];
  selectedId: string | null;
  isLoading: boolean;
  onSelect: (id: string) => void;
  onRename: (id: string, name: string) => void;
  onDelete?: (id: string) => Promise<void>;
  onCancel?: (id: string, taskId: string) => Promise<void>;
  onRetry?: (id: string) => void;
  /** "+ New analysis": opens the Feedback Upload panel; omitted for viewers. */
  onNew?: () => void;
  /** True while the Feedback Upload panel is shown. */
  newActive?: boolean;
  onOpenSettings: () => void;
}

function GearIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}

/**
 * The project sidebar: project name with the Project settings gear, "+ New analysis", then the
 * project's analyses (newest first).
 */
export function AnalysisRunList({
  projectName,
  entries,
  selectedId,
  isLoading,
  onSelect,
  onRename,
  onDelete,
  onCancel,
  onRetry,
  onNew,
  newActive = false,
  onOpenSettings,
}: AnalysisRunListProps) {
  return (
    <aside
      aria-label="Analyses"
      className="flex w-full shrink-0 flex-col border-b border-zinc-200 bg-zinc-50 md:h-full md:w-[280px] md:border-b-0 md:border-r dark:border-zinc-800 dark:bg-card"
    >
      <div className="shrink-0 border-b border-zinc-200 px-4 pb-3 pt-4 dark:border-zinc-800">
        <div className="flex items-center gap-2">
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-medium text-zinc-900 dark:text-zinc-100" title={projectName ?? undefined}>
              {projectName || 'Project'}
            </div>
            <div className="mt-0.5 text-xs text-zinc-500">Analyses</div>
          </div>
          <button
            type="button"
            onClick={onOpenSettings}
            aria-label="Project settings"
            title="Project settings"
            className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-zinc-500 transition hover:bg-zinc-200/70 hover:text-zinc-800 dark:hover:bg-zinc-800 dark:hover:text-zinc-200"
          >
            <GearIcon />
          </button>
        </div>
        {onNew && (
          <button
            type="button"
            onClick={onNew}
            aria-current={newActive ? 'page' : undefined}
            className={`mt-3 flex h-9 w-full items-center justify-center gap-1.5 rounded-lg text-sm font-medium transition ${
              newActive
                ? 'bg-orange-500 text-zinc-950 hover:bg-orange-400'
                : 'bg-white text-zinc-800 ring-1 ring-zinc-200 hover:bg-zinc-100 dark:bg-zinc-900 dark:text-zinc-100 dark:ring-zinc-800 dark:hover:bg-zinc-800'
            }`}
          >
            <span aria-hidden="true" className="text-base leading-none">+</span>
            New analysis
          </button>
        )}
      </div>
      <div className="max-h-[220px] min-h-0 flex-1 overflow-y-auto px-2 py-2 md:max-h-none">
        {isLoading && entries.length === 0 ? (
          <div className="space-y-1.5 px-1">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-[52px] animate-pulse rounded-lg bg-zinc-100 dark:bg-zinc-900" />
            ))}
          </div>
        ) : entries.length === 0 ? (
          <div className="px-3 py-2 text-sm text-zinc-500">No analyses yet. Upload feedback to get started.</div>
        ) : (
          entries.map((entry, i) => (
            <AnalysisRunItem
              key={entry.id}
              entry={entry}
              isActive={selectedId === entry.id}
              onClick={() => onSelect(entry.id)}
              onRename={onRename}
              onDelete={onDelete}
              onCancel={onCancel}
              onRetry={onRetry}
              index={i}
              totalCount={entries.length}
            />
          ))
        )}
      </div>
    </aside>
  );
}
