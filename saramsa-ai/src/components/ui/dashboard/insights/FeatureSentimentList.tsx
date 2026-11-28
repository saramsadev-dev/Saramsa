'use client';

import { useState } from 'react';
import type { FeatureSentiment } from '@/types/analysis';
import { plural } from '@/lib/plural';
import { FeatureSentimentRow } from './FeatureSentimentRow';
import { card, cardTitle } from './insightsUi';

/** Features with the most comments first. */
export function sortFeaturesByComments(features: FeatureSentiment[]): FeatureSentiment[] {
  return [...features].sort((a, b) => b.comment_count - a.comment_count || a.name.localeCompare(b.name));
}

interface FeatureSentimentListProps {
  projectId: string;
  runId: string;
  /** Already sorted by comment count. */
  features: FeatureSentiment[];
  featureNames: Record<string, string>;
  selected: string[];
  onToggleSelected: (featureId: string) => void;
  onClearSelection: () => void;
  onOpenUserStory: (workItemId: string) => void;
}

/** "Feature level sentiments": expandable feature rows whose select toggles drive the charts. */
export function FeatureSentimentList({
  projectId,
  runId,
  features,
  featureNames,
  selected,
  onToggleSelected,
  onClearSelection,
  onOpenUserStory,
}: FeatureSentimentListProps) {
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const nameOf = (f: FeatureSentiment) => f.name || featureNames[f.featureId] || f.featureId;
  const selectedNames = features.filter((f) => selected.includes(f.featureId)).map(nameOf);

  const toggleExpanded = (id: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <section aria-labelledby="feature-sentiments-title" className={`overflow-hidden ${card}`}>
      <div className="flex items-baseline gap-3 bg-zinc-50 px-4 py-2.5 dark:bg-card">
        <h3 id="feature-sentiments-title" className={`font-normal ${cardTitle}`}>
          Feature level sentiments
        </h3>
        <span className="ml-auto hidden text-xs text-zinc-500 sm:block">Select features to focus the charts</span>
      </div>
      {features.length === 0 ? (
        <p className="border-t border-zinc-200 px-4 py-4 text-sm text-zinc-500 dark:border-zinc-800/70">
          No comment matched a feature.
        </p>
      ) : (
        // About four collapsed rows show; the rest scroll. An open row gets more room.
        <ul
          className={`overflow-y-auto overscroll-contain border-t border-zinc-200 dark:border-zinc-800/70 ${
            expanded.size > 0 ? 'max-h-[min(70vh,640px)]' : 'max-h-[218px]'
          }`}
        >
          {features.map((f) => (
            <FeatureSentimentRow
              key={f.featureId}
              projectId={projectId}
              runId={runId}
              feature={f}
              name={nameOf(f)}
              expanded={expanded.has(f.featureId)}
              selected={selected.includes(f.featureId)}
              onToggleExpanded={() => toggleExpanded(f.featureId)}
              onToggleSelected={() => onToggleSelected(f.featureId)}
              onOpenUserStory={onOpenUserStory}
            />
          ))}
        </ul>
      )}
      {selectedNames.length > 0 && (
        <div
          role="status"
          className="flex items-start gap-3 border-t border-zinc-200 px-4 py-2.5 text-xs text-zinc-500 dark:border-zinc-800/70"
        >
          <p className="min-w-0 flex-1">
            <span className="text-zinc-800 dark:text-zinc-200">
              {selectedNames.length} selected
            </span>{' '}
            for interactive charts: {selectedNames.join(', ')}
          </p>
          <button
            type="button"
            onClick={onClearSelection}
            className="shrink-0 underline underline-offset-2 hover:text-zinc-800 dark:hover:text-zinc-200"
            aria-label={`Clear the ${plural(selectedNames.length, 'feature')} selected for the charts`}
          >
            Clear
          </button>
        </div>
      )}
    </section>
  );
}
