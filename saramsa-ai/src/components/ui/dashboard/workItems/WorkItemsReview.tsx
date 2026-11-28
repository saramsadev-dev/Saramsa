'use client';

import { useEffect, useMemo, useState } from 'react';
import { useSelector } from 'react-redux';
import type { RootState } from '@/store/store';
import { getProject } from '@/components/projects/projectsApi';
import type { ApiProject, WorkItem } from '@/types/api';
import { UserStoriesTab } from './UserStoriesTab';

/**
 * @deprecated Mount `UserStoriesTab` instead. The old review's props, kept so the Dashboard's
 * current mount compiles; everything is delegated to `UserStoriesTab`, which loads its own
 * stories (`items`/`loading`/`error`/`merge`/`onLinkTool`/`onGenerate` are ignored).
 */
export interface WorkItemsReviewProps {
  projectId: string;
  items: WorkItem[];
  loading: boolean;
  error: string | null;
  merge: (items: WorkItem[]) => void;
  tool: { provider: string; name: string; key: string | null } | null;
  onLinkTool: () => void;
  isPlatformAdmin: boolean;
  isGenerating: boolean;
  /** The analysis run the tab is scoped to. */
  generateRunId: string | null;
  onGenerate: (runId: string) => void;
  featureNames: Record<string, string>;
}

const EDIT_ROLES = ['editor', 'admin', 'owner'];

/** @deprecated Thin wrapper around `UserStoriesTab`. */
export function WorkItemsReview({ projectId, isPlatformAdmin, generateRunId, featureNames }: WorkItemsReviewProps) {
  const fromStore = useSelector((state: RootState) => state.projects.projects.find((p) => p.id === projectId) ?? null);
  const [fetched, setFetched] = useState<ApiProject | null>(null);
  useEffect(() => {
    if (fromStore) return;
    let active = true;
    getProject(projectId)
      .then((p) => active && setFetched(p))
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [projectId, fromStore]);
  const project = fromStore ?? fetched;
  const canEdit = useMemo(() => isPlatformAdmin || EDIT_ROLES.includes(project?.role ?? ''), [isPlatformAdmin, project?.role]);
  if (!project) return null;
  return (
    <UserStoriesTab
      projectId={projectId}
      project={project}
      analysisRunId={generateRunId}
      canEdit={canEdit}
      featureNames={featureNames}
    />
  );
}
