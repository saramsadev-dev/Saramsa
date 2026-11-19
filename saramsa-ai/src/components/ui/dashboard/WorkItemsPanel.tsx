'use client';

import type { WorkProvider } from '@/lib/providers';
import type { UserStory, WorkItem } from '@/types/api';
import { UserStoryList } from '../userStoryList';

export interface WorkItemsPanelProps {
  loading: boolean;
  isGenerating: boolean;
  /** Tracker the project is linked to (label only; the server picks the link). */
  selectedPlatform: WorkProvider | null | undefined;
  currentProjectId: string;
  /** Work items of the displayed run's newest generation. */
  workItems: WorkItem[];
  userStory: UserStory | null;
  workItemsError: string | null;
  /** The displayed run when it can be turned into work items (finished). */
  analysisRunId: string | null;
  runName?: string;
  featureNames: Record<string, string>;
  reviewHref: string;
  onGenerate: (runId: string) => void;
}

/** The "Work items" tab of the project page. */
export function WorkItemsPanel(props: WorkItemsPanelProps) {
  const { loading, isGenerating, selectedPlatform, currentProjectId, workItems, userStory, workItemsError, analysisRunId, runName, featureNames, reviewHref, onGenerate } = props;

  if (loading) {
    return (
      <div>
        <div className="text-[15px] text-zinc-900 dark:text-zinc-100">{isGenerating ? 'Generating work items…' : 'Loading work items…'}</div>
        <div className="mt-5 space-y-px overflow-hidden rounded-xl ring-1 ring-zinc-200 dark:ring-zinc-800">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-[60px] animate-pulse bg-zinc-50 dark:bg-zinc-900/60" />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div>
      {workItemsError && <p className="mb-4 text-sm text-red-600 dark:text-red-400">{workItemsError}</p>}
      {workItems.length > 0 ? (
        <UserStoryList
          key={`user-stories-${userStory?.id ?? 'none'}`}
          workItems={workItems}
          platform={selectedPlatform ?? undefined}
          projectId={currentProjectId}
          runName={runName}
          featureNames={featureNames}
          reviewHref={reviewHref}
        />
      ) : (
        <div>
          <div className="text-[15px] text-zinc-900 dark:text-zinc-100">No work items yet</div>
          <div className="mt-1 text-sm text-zinc-500">
            {!analysisRunId
              ? 'Work items are generated from a finished analysis.'
              : userStory?.status === 'completed'
                ? 'The last generation for this analysis produced no work items.'
                : 'Generate work items from this analysis.'}
          </div>
          {analysisRunId && (
            <button
              type="button"
              onClick={() => onGenerate(analysisRunId)}
              className="mt-5 flex h-9 items-center rounded-lg bg-orange-500 px-4 text-sm font-medium text-zinc-950 transition hover:bg-orange-400"
            >
              Generate work items
            </button>
          )}
        </div>
      )}
    </div>
  );
}
