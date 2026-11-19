'use client';

import { AnalysisRunItem } from './AnalysisRunItem';
import type { AnalysisHistoryEntry } from '@/store/features/analysis/analysisSlice';

interface AnalysisRunListProps {
  entries: AnalysisHistoryEntry[];
  selectedId: string | null;
  isLoading: boolean;
  onSelect: (id: string) => void;
  onRename: (id: string, name: string) => void;
  onDelete?: (id: string) => Promise<void>;
  onCancel?: (id: string, taskId: string) => Promise<void>;
}

export function AnalysisRunList({ entries, selectedId, isLoading, onSelect, onRename, onDelete, onCancel }: AnalysisRunListProps) {
  return (
    <aside className="w-full shrink-0 border-b border-zinc-200 bg-zinc-50 px-2 py-4 md:h-full md:w-[248px] md:overflow-y-auto md:border-b-0 md:border-r dark:border-zinc-800 dark:bg-[#0d0d0f]">
      <div className="px-3 pb-2 text-xs text-zinc-500">Analyses</div>
      {isLoading && entries.length === 0 ? (
        <div className="space-y-1.5 px-1">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-[52px] animate-pulse rounded-lg bg-zinc-100 dark:bg-zinc-900" />
          ))}
        </div>
      ) : entries.length === 0 ? (
        <div className="px-3 text-sm text-zinc-500">None yet</div>
      ) : (
        <div className="max-h-[220px] overflow-y-auto md:max-h-none">
          {entries.map((entry, i) => (
            <AnalysisRunItem
              key={entry.id}
              entry={entry}
              isActive={selectedId === entry.id}
              onClick={() => onSelect(entry.id)}
              onRename={onRename}
              onDelete={onDelete}
              onCancel={onCancel}
              index={i}
              totalCount={entries.length}
            />
          ))}
        </div>
      )}
    </aside>
  );
}
