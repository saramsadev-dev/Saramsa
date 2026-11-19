'use client';

import { Loader2, Sparkles } from 'lucide-react';
import { encryptProjectId } from '@/lib/encryption';
import type { WorkProvider } from '@/lib/providers';
import type { UserStory, WorkItem } from '@/types/api';
import { Button } from '../button';
import { UserStoryList } from '../userStoryList';

export interface WorkItemsPanelProps {
  workItemsPanelLoading: boolean;
  isGeneratingUserStories: boolean;
  userStoriesLoading: boolean;
  isTaskViewLoading: boolean;
  loading: boolean;

  /** Tracker the project is linked to (label only; the server picks the link). */
  selectedPlatform: WorkProvider | null | undefined;
  currentProjectId: string;

  /** Work items of the displayed run's newest generation. */
  workItems: WorkItem[];
  userStory: UserStory | null;
  workItemsError: string | null;
  /** The displayed run when it can be turned into work items (finished). */
  analysisRunId: string | null;
  onGenerate: (runId: string) => void;
}

/** The "Work items" tab body of the Dashboard. */
export function WorkItemsPanel(props: WorkItemsPanelProps) {
  const {
    workItemsPanelLoading,
    isGeneratingUserStories,
    userStoriesLoading,
    isTaskViewLoading,
    loading,
    selectedPlatform,
    currentProjectId,
    workItems,
    userStory,
    workItemsError,
    analysisRunId,
    onGenerate,
  } = props;

  return (
    <div
      id="panel-workitems"
      role="tabpanel"
      aria-labelledby="tab-workitems"
      className={`space-y-6 transition-opacity duration-300 ${workItemsPanelLoading ? 'opacity-50' : 'opacity-100'}`}
    >
      {workItemsPanelLoading ? (
        <div className="bg-card/80 rounded-2xl border border-border/60 p-6">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <Loader2 className="h-5 w-5 shrink-0 animate-spin text-saramsa-brand" aria-hidden />
              <div>
                <p className="text-sm font-semibold text-foreground">Loading work items</p>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {isGeneratingUserStories
                    ? 'Generating stories from your analysis…'
                    : userStoriesLoading
                      ? 'Fetching work items for this analysis…'
                      : 'Refreshing analysis and backlog…'}
                </p>
              </div>
            </div>
          </div>
          <div className="mt-5 space-y-3">
            {[1, 2, 3, 4].map((i) => (
              <div
                key={i}
                className="h-14 rounded-xl border border-border/60 bg-secondary/40 animate-pulse"
              />
            ))}
          </div>
        </div>
      ) : (
        <div className="bg-card/80 rounded-2xl border border-border/60 p-6">
          {workItemsError && (
            <p className="mb-4 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
              {workItemsError}
            </p>
          )}
          {workItems.length > 0 ? (
            <UserStoryList
              key={`user-stories-${userStory?.id ?? 'none'}`}
              workItems={workItems}
              platform={selectedPlatform ?? undefined}
              projectId={currentProjectId}
              isAnalyzing={loading}
            />
          ) : (
            <div className="text-center py-8">
              <div className="w-16 h-16 mx-auto mb-4 bg-secondary/60 rounded-full flex items-center justify-center">
                <Sparkles className="w-8 h-8 text-muted-foreground" />
              </div>
              <h3 className="text-lg font-medium text-foreground mb-2">No work items yet</h3>
              <p className="text-muted-foreground mb-4">
                {userStory?.status === 'completed'
                  ? 'The last generation for this analysis produced no work items.'
                  : 'Work items are generated from a finished analysis.'}
              </p>
              {analysisRunId && (
                <Button variant="saramsa" onClick={() => onGenerate(analysisRunId)}>
                  <Sparkles className="w-4 h-4 mr-2" />
                  Generate work items
                </Button>
              )}
            </div>
          )}
        </div>
      )}

      {!isTaskViewLoading && currentProjectId && (
        <div className="bg-card/80 rounded-2xl border border-border/60 p-6">
          <div className="flex items-center justify-between gap-4">
            <div>
              <h3 className="text-lg font-semibold text-foreground">User Stories</h3>
              <p className="text-sm text-muted-foreground">
                Review generated user stories before pushing them.
              </p>
            </div>
            <a
              href={`/projects/${encryptProjectId(currentProjectId)}/review/`}
              className="inline-flex items-center rounded-lg bg-saramsa-brand px-4 py-2 text-sm font-medium text-white transition hover:bg-saramsa-brand-hover"
            >
              Open User Stories
            </a>
          </div>
        </div>
      )}
    </div>
  );
}
