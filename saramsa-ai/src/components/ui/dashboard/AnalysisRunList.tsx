'use client';

import { AnalysisRunItem, runDisplayName } from './AnalysisRunItem';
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
  /** Shown as a ~56px rail (the User stories tab can fold the sidebar away). */
  collapsed?: boolean;
  /** Offers the Collapse / Expand control when given. */
  onToggleCollapsed?: () => void;
}

function RailIcon({ expand }: { expand: boolean }) {
  return (
    <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
      <rect x="2" y="2.5" width="12" height="11" rx="2" />
      <path d="M6 2.5v11" />
      <path d={expand ? 'm9 6.5 1.5 1.5L9 9.5' : 'm11 6.5-1.5 1.5L11 9.5'} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

const railButton =
  'grid h-8 w-8 shrink-0 place-items-center rounded-lg text-muted-foreground transition hover:bg-secondary/60 hover:text-foreground';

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
  collapsed = false,
  onToggleCollapsed,
}: AnalysisRunListProps) {
  if (collapsed) {
    return (
      <aside
        aria-label="Analyses"
        data-collapsed
        className="flex w-full shrink-0 items-center gap-1 border-b border-border/60 bg-card/60 px-2 py-1.5 md:h-full md:w-14 md:flex-col md:border-r md:border-b-0 md:px-0 md:py-3"
      >
        {onToggleCollapsed && (
          <button type="button" onClick={onToggleCollapsed} aria-label="Expand sidebar" title="Expand sidebar" className={railButton}>
            <RailIcon expand />
          </button>
        )}
        <span className="min-w-0 truncate px-1 text-sm font-semibold text-foreground md:hidden">{projectName || 'Project'}</span>
        <div className="flex-1 md:hidden" />
        <button type="button" onClick={onOpenSettings} aria-label="Project settings" title="Project settings" className={railButton}>
          <GearIcon />
        </button>
        {onNew && (
          <button
            type="button"
            onClick={onNew}
            aria-label="New analysis"
            title="New analysis"
            aria-current={newActive ? 'page' : undefined}
            className={`${railButton} text-lg leading-none ${newActive ? 'bg-saramsa-brand text-white hover:bg-saramsa-brand-hover hover:text-white' : ''}`}
          >
            <span aria-hidden="true">+</span>
          </button>
        )}
        <div className="hidden min-h-0 w-full flex-1 flex-col items-center gap-1 overflow-y-auto border-t border-border/40 pt-2 md:mt-2 md:flex">
          {entries.map((entry, i) => {
            const name = runDisplayName(entry, i, entries.length);
            const active = selectedId === entry.id;
            return (
              <button
                key={entry.id}
                type="button"
                onClick={() => onSelect(entry.id)}
                aria-label={name}
                aria-current={active ? 'true' : undefined}
                title={`${name}${entry.file_name ? ` · ${entry.file_name}` : ''}`}
                className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg transition ${
                  active ? 'bg-saramsa-brand/10' : 'hover:bg-secondary/60'
                }`}
              >
                <span
                  aria-hidden="true"
                  className={`h-2 w-2 rounded-full ${
                    entry.status === 'analyzing'
                      ? 'animate-pulse bg-amber-500'
                      : entry.status === 'failed'
                        ? 'bg-destructive'
                        : active
                          ? 'bg-saramsa-brand'
                          : 'border border-muted-foreground/40'
                  }`}
                />
              </button>
            );
          })}
        </div>
      </aside>
    );
  }

  return (
    <aside
      aria-label="Analyses"
      className="flex w-full shrink-0 flex-col border-b border-border/60 bg-card/60 md:h-full md:w-[280px] md:border-b-0 md:border-r"
    >
      <div className="shrink-0 border-b border-border/40 px-4 py-3">
        <div className="flex items-center gap-2">
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-semibold text-foreground" title={projectName ?? undefined}>
              {projectName || 'Project'}
            </div>
            <div className="mt-1 text-xs text-muted-foreground">Tasks</div>
          </div>
          {onToggleCollapsed && (
            <button type="button" onClick={onToggleCollapsed} aria-label="Collapse sidebar" title="Collapse sidebar" className={railButton}>
              <RailIcon expand={false} />
            </button>
          )}
          <button
            type="button"
            onClick={onOpenSettings}
            aria-label="Project settings"
            title="Project settings"
            className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-muted-foreground transition hover:bg-secondary/60 hover:text-foreground"
          >
            <GearIcon />
          </button>
        </div>
        {onNew && (
          <button
            type="button"
            onClick={onNew}
            aria-current={newActive ? 'page' : undefined}
            className={`mt-3 flex h-9 w-full items-center justify-center gap-2 rounded-lg border text-sm font-medium transition ${
              newActive
                ? 'border-saramsa-brand bg-saramsa-brand text-white hover:bg-saramsa-brand-hover'
                : 'border-border/60 bg-background/80 text-foreground hover:bg-muted/60'
            }`}
          >
            <span aria-hidden="true" className="text-base leading-none">+</span>
            New analysis
          </button>
        )}
      </div>
      <div className="max-h-[220px] min-h-0 flex-1 divide-y divide-border/40 overflow-y-auto md:max-h-none">
        {isLoading && entries.length === 0 ? (
          <div className="space-y-1.5 p-2">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-[52px] animate-pulse rounded-lg bg-secondary/50" />
            ))}
          </div>
        ) : entries.length === 0 ? (
          <div className="px-4 py-4 text-xs text-muted-foreground">No analyses yet. Upload feedback to get started.</div>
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
