'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { cn } from '@/components/ui/utils';
import { useAuth } from '@/lib/useAuth';
import { setActiveWorkspaceId } from '@/lib/workspace';
import * as workspacesApi from '@/lib/workspacesApi';
import type { WorkspaceMember } from '@/types/api';
import { Row, SectionTitle, btn, btnDanger, btnDangerSolid, capitalize, errorText, input, popover } from './ui';

const memberName = (m: WorkspaceMember) => `${m.firstName || ''} ${m.lastName || ''}`.trim() || m.email;

export function WorkspaceSection() {
  const { user, activeWorkspace, reloadWorkspaces } = useAuth();
  const workspaceId = activeWorkspace?.id ?? null;
  const workspaceName = activeWorkspace?.name ?? '';
  const role = activeWorkspace?.role;
  const canRename = role === 'owner' || role === 'admin';
  const isOwner = role === 'owner';

  const [nameDraft, setNameDraft] = useState(workspaceName);
  const [busy, setBusy] = useState<'rename' | 'transfer' | 'delete' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [panel, setPanel] = useState<'transfer' | 'delete' | null>(null);
  const [transferTarget, setTransferTarget] = useState('');
  const [deleteConfirm, setDeleteConfirm] = useState('');
  const transferRef = useRef<HTMLButtonElement | null>(null);
  const deleteRef = useRef<HTMLButtonElement | null>(null);
  const closePanel = useCallback(() => {
    setPanel(null);
    setTransferTarget('');
    setDeleteConfirm('');
  }, []);

  useEffect(() => setNameDraft(workspaceName), [workspaceName]);

  useEffect(() => {
    if (!workspaceId || !isOwner) return;
    workspacesApi
      .listMembers(workspaceId)
      .then(setMembers)
      .catch(() => setMembers([]));
  }, [workspaceId, isOwner]);

  const rename = async () => {
    const cleaned = nameDraft.trim();
    if (!workspaceId || !cleaned || cleaned === workspaceName) return;
    setBusy('rename');
    setError(null);
    try {
      await workspacesApi.updateWorkspace(workspaceId, { name: cleaned });
      await reloadWorkspaces();
      toast.success('Workspace renamed');
    } catch (err: any) {
      setError(err?.message || 'Failed to rename workspace.');
    } finally {
      setBusy(null);
    }
  };

  const transfer = async () => {
    if (!workspaceId || !transferTarget) return;
    setBusy('transfer');
    setError(null);
    try {
      const updated = await workspacesApi.transferOwnership(workspaceId, transferTarget);
      setMembers(updated);
      closePanel();
      await reloadWorkspaces();
      toast.success('Ownership transferred');
    } catch (err: any) {
      setError(err?.message || 'Failed to transfer ownership.');
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    if (!workspaceId || deleteConfirm !== workspaceName) return;
    setBusy('delete');
    setError(null);
    try {
      await workspacesApi.deleteWorkspace(workspaceId);
      // Forget the deleted workspace; the reload selects the user's default.
      setActiveWorkspaceId(null);
      window.location.href = '/settings?tab=workspace';
    } catch (err: any) {
      setError(err?.message || 'Failed to delete workspace.');
      setBusy(null);
    }
  };

  const transferable = members.filter((m) => m.userId !== user?.id && m.role !== 'owner');
  const nameDirty = !!nameDraft.trim() && nameDraft.trim() !== workspaceName;

  return (
    <div>
      <SectionTitle>Workspace</SectionTitle>
      <div className="mt-6">
        <Row label="Name">
          {canRename ? (
            <form
              className="flex min-w-0 flex-1 flex-wrap items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (nameDirty && !busy) rename();
              }}
            >
              <input
                aria-label="Workspace name"
                value={nameDraft}
                onChange={(e) => setNameDraft(e.target.value)}
                className={cn(input, 'w-full sm:w-80')}
              />
              <div className="flex-1" />
              <button type="submit" disabled={!nameDirty || busy === 'rename'} className={btn}>
                {busy === 'rename' ? 'Saving…' : 'Save'}
              </button>
            </form>
          ) : (
            <div className="text-sm text-zinc-800 dark:text-zinc-200">{workspaceName}</div>
          )}
        </Row>
        <Row label="Your role">
          <div className="text-sm text-zinc-800 dark:text-zinc-200">{role ? capitalize(role) : '—'}</div>
        </Row>
      </div>

      {error && (
        <p role="alert" className={cn(errorText, 'mt-3')}>
          {error}
        </p>
      )}

      {isOwner && (
        <>
          <div className="mt-12 text-sm text-red-600 dark:text-red-400">Danger zone</div>
          <div className="mt-2">
            <Row>
              <div className="text-sm text-zinc-900 dark:text-zinc-100">Transfer ownership</div>
              <div className="flex-1" />
              <button
                ref={transferRef}
                type="button"
                onClick={() => setPanel(panel === 'transfer' ? null : 'transfer')}
                aria-expanded={panel === 'transfer'}
                className={btn}
              >
                Transfer
              </button>
            </Row>
            <Row>
              <div className="text-sm text-zinc-900 dark:text-zinc-100">Delete workspace</div>
              <div className="flex-1" />
              <button
                ref={deleteRef}
                type="button"
                onClick={() => setPanel(panel === 'delete' ? null : 'delete')}
                aria-expanded={panel === 'delete'}
                className={btnDanger}
              >
                Delete
              </button>
            </Row>
          </div>
        </>
      )}

      {panel === 'transfer' && (
        <FloatingPanel anchorRef={transferRef} onClose={closePanel} role="dialog" aria-label="Transfer ownership" className={cn(popover, 'w-80')}>
          <p className="text-sm font-medium text-zinc-900 dark:text-zinc-100">Transfer ownership</p>
          <p className="mt-1 text-xs text-zinc-500">You become an admin.</p>
          <select
            aria-label="New owner"
            value={transferTarget}
            onChange={(e) => setTransferTarget(e.target.value)}
            disabled={transferable.length === 0}
            className={cn(input, 'mt-3 w-full appearance-auto')}
          >
            <option value="">{transferable.length === 0 ? 'No other members' : 'Choose a new owner'}</option>
            {transferable.map((m) => (
              <option key={m.userId} value={m.userId}>
                {memberName(m)}
              </option>
            ))}
          </select>
          <div className="mt-4 flex justify-end gap-2">
            <button type="button" onClick={closePanel} className={btn}>
              Cancel
            </button>
            <button type="button" onClick={transfer} disabled={!transferTarget || busy === 'transfer'} className={btnDangerSolid}>
              {busy === 'transfer' ? 'Transferring…' : 'Transfer'}
            </button>
          </div>
        </FloatingPanel>
      )}

      {panel === 'delete' && (
        <FloatingPanel anchorRef={deleteRef} onClose={closePanel} role="alertdialog" aria-label={`Delete ${workspaceName}?`} className={cn(popover, 'w-80')}>
          <p className="text-sm font-medium text-zinc-900 dark:text-zinc-100">Delete {workspaceName}?</p>
          <p className="mt-1 text-xs text-zinc-500">Every project, analysis and work item in it is deleted. This can&apos;t be undone.</p>
          <input
            aria-label="Workspace name to confirm"
            value={deleteConfirm}
            onChange={(e) => setDeleteConfirm(e.target.value)}
            placeholder={`Type "${workspaceName}"`}
            className={cn(input, 'mt-3 w-full')}
          />
          <div className="mt-4 flex justify-end gap-2">
            <button type="button" onClick={closePanel} className={btn}>
              Cancel
            </button>
            <button type="button" onClick={remove} disabled={deleteConfirm !== workspaceName || busy === 'delete'} className={btnDangerSolid}>
              {busy === 'delete' ? 'Deleting…' : 'Delete'}
            </button>
          </div>
        </FloatingPanel>
      )}
    </div>
  );
}
