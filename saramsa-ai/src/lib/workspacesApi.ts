import { apiRequest } from './apiRequest';
import { endpoints } from './endpoints';
import type {
  AssignableWorkspaceRole,
  Page,
  Workspace,
  WorkspaceInvite,
  WorkspaceInviteCreated,
  WorkspaceMember,
} from '@/types/api';

// Workspace-management routes name the workspace in the path, so they don't
// need (and must not depend on) the X-Workspace-Id header.
const pathScoped = { skipWorkspace: true } as const;

export async function listWorkspaces(): Promise<Workspace[]> {
  const res = await apiRequest('get', endpoints.workspaces.list(), undefined, true, false, pathScoped);
  return (res.data as Page<Workspace>).items;
}

export async function createWorkspace(body: { name: string; description?: string }): Promise<Workspace> {
  const res = await apiRequest(
    'post',
    endpoints.workspaces.create(),
    { name: body.name, description: body.description ?? '' },
    true,
    false,
    pathScoped,
  );
  return res.data as Workspace;
}

export async function setDefaultWorkspace(workspaceId: string): Promise<Workspace> {
  const res = await apiRequest('put', endpoints.workspaces.setDefault(workspaceId), undefined, true, false, pathScoped);
  return res.data as Workspace;
}

export async function updateWorkspace(
  workspaceId: string,
  body: { name?: string; description?: string },
): Promise<Workspace> {
  const res = await apiRequest('patch', endpoints.workspaces.detail(workspaceId), body, true, false, pathScoped);
  return res.data as Workspace;
}

export async function deleteWorkspace(workspaceId: string): Promise<void> {
  await apiRequest('delete', endpoints.workspaces.detail(workspaceId), undefined, true, false, pathScoped);
}

export async function transferOwnership(workspaceId: string, userId: string): Promise<WorkspaceMember[]> {
  const res = await apiRequest(
    'post',
    endpoints.workspaces.transferOwnership(workspaceId),
    { userId },
    true,
    false,
    pathScoped,
  );
  return (res.data as Page<WorkspaceMember>).items;
}

export async function listMembers(workspaceId: string): Promise<WorkspaceMember[]> {
  const res = await apiRequest('get', endpoints.workspaces.members(workspaceId), undefined, true, false, pathScoped);
  return (res.data as Page<WorkspaceMember>).items;
}

export async function updateMemberRole(
  workspaceId: string,
  userId: string,
  role: AssignableWorkspaceRole,
): Promise<WorkspaceMember> {
  const res = await apiRequest(
    'patch',
    endpoints.workspaces.member(workspaceId, userId),
    { role },
    true,
    false,
    pathScoped,
  );
  return res.data as WorkspaceMember;
}

export async function removeMember(workspaceId: string, userId: string): Promise<void> {
  await apiRequest('delete', endpoints.workspaces.member(workspaceId, userId), undefined, true, false, pathScoped);
}

export async function listInvites(workspaceId: string): Promise<WorkspaceInvite[]> {
  const res = await apiRequest('get', endpoints.workspaces.invites(workspaceId), undefined, true, false, pathScoped);
  return (res.data as Page<WorkspaceInvite>).items;
}

export async function createInvite(
  workspaceId: string,
  body: { email: string; role: AssignableWorkspaceRole },
): Promise<WorkspaceInviteCreated> {
  const res = await apiRequest('post', endpoints.workspaces.invites(workspaceId), body, true, false, pathScoped);
  return res.data as WorkspaceInviteCreated;
}

export async function revokeInvite(workspaceId: string, inviteId: string): Promise<void> {
  await apiRequest('delete', endpoints.workspaces.invite(workspaceId, inviteId), undefined, true, false, pathScoped);
}
