'use client';

import type { ApiProject } from '@/types/api';
import { LinkTrackerForm } from '../LinkTrackerForm';
import { ModalShell } from './ModalShell';

/**
 * "Link a work item tool" in place, from Configure & Push: link a connected tracker's project
 * without leaving the tab; `onLinked` then continues straight to the send step.
 */
export function LinkTrackerDialog({
  project,
  onLinked,
  onCancel,
  returnTo,
}: {
  project: ApiProject;
  onLinked: (p: ApiProject) => void;
  onCancel: () => void;
  /** Where "Connect" for a not-yet-connected tool should come back to. */
  returnTo?: string;
}) {
  return (
    <ModalShell label="Link a work item tool" onClose={onCancel} width="max-w-[560px]">
      <div className="text-lg text-zinc-950 dark:text-zinc-50">Link a work item tool</div>
      <p className="mt-1 text-sm text-zinc-500">Choose where this project&apos;s user stories are created. You can change it later in Project settings.</p>
      <div className="mt-4">
        <LinkTrackerForm project={project} onLinked={onLinked} onCancel={onCancel} returnTo={returnTo} />
      </div>
    </ModalShell>
  );
}
