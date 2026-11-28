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

/** "Feature Level Sentiments": expandable feature rows whose select toggles drive the charts. */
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
    <section aria-labelledby="feature-sentiments-title" className={`p-4 sm:p-6 ${card}`}>
      <div className="mb-4 flex items-baseline gap-3">
        <h3 id="feature-sentiments-title" className={cardTitle}>
          Feature Level Sentiments
        </h3>
        <span className="ml-auto hidden text-xs text-muted-foreground sm:block">Select features to focus the charts</span>
      </div>
      {features.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border/60 bg-background/60 px-4 py-6 text-center text-sm text-muted-foreground">
          No comment matched a feature.
        </p>
      ) : (
        // About four collapsed rows show; the rest scroll. An open row gets more room.
        <ul
          className={`space-y-2 overflow-y-auto overscroll-contain pr-1 ${
            expanded.size > 0 ? 'max-h-[min(70vh,640px)]' : 'max-h-[220px]'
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
          className="mt-4 flex items-start gap-3 rounded-xl border border-border/70 bg-secondary/60 p-3 text-xs text-muted-foreground"
        >
          <p className="min-w-0 flex-1">
            <span className="font-medium text-foreground">{selectedNames.length} selected</span> for interactive charts:{' '}
            {selectedNames.join(', ')}
          </p>
          <button
            type="button"
            onClick={onClearSelection}
            className="shrink-0 underline underline-offset-2 hover:text-foreground"
            aria-label={`Clear the ${plural(selectedNames.length, 'feature')} selected for the charts`}
          >
            Clear
          </button>
        </div>
      )}
    </section>
  );
}
