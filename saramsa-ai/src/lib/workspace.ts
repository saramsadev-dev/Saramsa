import type { Workspace } from '@/types/api';

/**
 * The selected workspace id, sent as `X-Workspace-Id` on every API request
 * (apiRequest.ts). Kept in localStorage so it survives reloads and is
 * readable outside React.
 */
export const WORKSPACE_STORAGE_KEY = 'sa_workspace_id';

function isBrowser(): boolean {
  return typeof window !== 'undefined' && typeof localStorage !== 'undefined';
}

export function getActiveWorkspaceId(): string | null {
  if (!isBrowser()) return null;
  return localStorage.getItem(WORKSPACE_STORAGE_KEY);
}

export function setActiveWorkspaceId(workspaceId: string | null): void {
  if (!isBrowser()) return;
  if (workspaceId) {
    localStorage.setItem(WORKSPACE_STORAGE_KEY, workspaceId);
  } else {
    localStorage.removeItem(WORKSPACE_STORAGE_KEY);
  }
}

/**
 * Pick the workspace to act in: the stored selection if the user is still a
 * member, else the server-side default (`isDefault`), else the first one.
 */
export function pickActiveWorkspace(
  workspaces: Workspace[],
  storedId: string | null = getActiveWorkspaceId(),
): Workspace | null {
  if (workspaces.length === 0) return null;
  return (
    workspaces.find((w) => w.id === storedId) ??
    workspaces.find((w) => w.isDefault) ??
    workspaces[0]
  );
}
