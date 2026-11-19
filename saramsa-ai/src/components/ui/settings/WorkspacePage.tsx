"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, ArrowRightLeft, Building2, Copy, Loader2, Mail, Save, Trash2, Users, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/useAuth";
import { setActiveWorkspaceId } from "@/lib/workspace";
import * as workspacesApi from "@/lib/workspacesApi";
import type { AssignableWorkspaceRole, WorkspaceInvite, WorkspaceMember } from "@/types/api";

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function WorkspacePage() {
  const { user, activeWorkspace, reloadWorkspaces } = useAuth();
  const workspaceId = activeWorkspace?.id ?? null;
  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [loading, setLoading] = useState(true);
  // Per-action busy marker: each handler sets/clears its own tag so only the
  // button that started an action spins.
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<AssignableWorkspaceRole>("member");
  const [renameDraft, setRenameDraft] = useState("");
  const [transferTarget, setTransferTarget] = useState("");
  const [deleteConfirm, setDeleteConfirm] = useState("");
  const [invites, setInvites] = useState<WorkspaceInvite[]>([]);
  const [lastInviteUrl, setLastInviteUrl] = useState<string | null>(null);
  const [lastInviteEmail, setLastInviteEmail] = useState<string | null>(null);
  const [lastInviteEmailSent, setLastInviteEmailSent] = useState<boolean>(true);

  const role = activeWorkspace?.role;
  const canManageMembers = role === "owner" || role === "admin";
  const isOwner = role === "owner";
  const workspaceName = activeWorkspace?.name ?? "";

  const loadMembers = async () => {
    if (!workspaceId) return;
    try {
      setLoading(true);
      setError(null);
      const [memberList, inviteList] = await Promise.all([
        workspacesApi.listMembers(workspaceId),
        // Invites are admin/owner only; other members see none.
        canManageMembers
          ? workspacesApi.listInvites(workspaceId).catch(() => [] as WorkspaceInvite[])
          : Promise.resolve([] as WorkspaceInvite[]),
      ]);
      setMembers(memberList);
      setInvites(inviteList);
    } catch (err: any) {
      setError(err?.message || "Failed to load workspace members.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setRenameDraft(workspaceName);
  }, [workspaceName]);

  useEffect(() => {
    if (workspaceId) {
      loadMembers();
    } else {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId, canManageMembers]);

  const handleInvite = async () => {
    if (!workspaceId) return;
    const cleanedEmail = inviteEmail.trim();
    if (!cleanedEmail) {
      setError("Email is required.");
      return;
    }
    if (!EMAIL_RE.test(cleanedEmail)) {
      setError("Enter a valid email address.");
      return;
    }

    try {
      setBusyAction("invite");
      setError(null);
      setLastInviteUrl(null);
      setLastInviteEmail(null);
      const invite = await workspacesApi.createInvite(workspaceId, { email: cleanedEmail, role: inviteRole });
      setLastInviteUrl(invite.inviteUrl || null);
      setLastInviteEmail(invite.email || cleanedEmail);
      setLastInviteEmailSent(invite.emailSent);
      setInviteEmail("");
      setInviteRole("member");
      toast.success(`Invite sent to ${invite.email || cleanedEmail}`);
      await loadMembers();
    } catch (err: any) {
      setError(err?.message || "Failed to send invitation.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRevokeInvite = async (inviteId: string) => {
    if (!workspaceId) return;
    try {
      setBusyAction(`revoke:${inviteId}`);
      setError(null);
      await workspacesApi.revokeInvite(workspaceId, inviteId);
      toast.success("Invitation revoked");
      await loadMembers();
    } catch (err: any) {
      setError(err?.message || "Failed to revoke invitation.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCopyInviteLink = async () => {
    if (!lastInviteUrl) return;
    try {
      await navigator.clipboard.writeText(lastInviteUrl);
    } catch (err) {
      // Clipboard API may be blocked in insecure contexts; the URL is still
      // visible in the panel for manual copy.
      if (typeof console !== "undefined") {
        console.warn("WorkspacePage: clipboard copy failed", err);
      }
    }
  };

  const handleRemove = async (memberUserId: string, displayName: string) => {
    if (!workspaceId) return;
    if (!confirm(`Remove ${displayName} from this workspace? This cannot be undone.`)) return;
    try {
      setBusyAction(`remove:${memberUserId}`);
      setError(null);
      await workspacesApi.removeMember(workspaceId, memberUserId);
      setMembers((current) => current.filter((m) => m.userId !== memberUserId));
      toast.success(`Removed ${displayName} from the workspace`);
    } catch (err: any) {
      setError(err?.message || "Failed to remove member.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRename = async () => {
    if (!workspaceId) return;
    const cleaned = renameDraft.trim();
    if (!cleaned || cleaned === workspaceName) return;
    try {
      setBusyAction("rename");
      setError(null);
      await workspacesApi.updateWorkspace(workspaceId, { name: cleaned });
      // Reload the workspace list so the navbar chip and switcher show the new name.
      await reloadWorkspaces();
      toast.success("Workspace renamed");
    } catch (err: any) {
      setError(err?.message || "Failed to rename workspace.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleTransfer = async () => {
    if (!workspaceId || !transferTarget) return;
    if (!confirm("Transfer ownership of this workspace? You will be demoted to admin.")) return;
    try {
      setBusyAction("transfer");
      setError(null);
      const updated = await workspacesApi.transferOwnership(workspaceId, transferTarget);
      setMembers(updated);
      setTransferTarget("");
      // The caller's own role changed (owner -> admin).
      await reloadWorkspaces();
      toast.success("Ownership transferred");
    } catch (err: any) {
      setError(err?.message || "Failed to transfer ownership.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleDelete = async () => {
    if (!workspaceId) return;
    if (deleteConfirm !== workspaceName) {
      setError("Type the workspace name exactly to confirm deletion.");
      return;
    }
    try {
      setBusyAction("delete");
      setError(null);
      await workspacesApi.deleteWorkspace(workspaceId);
      // Forget the deleted workspace; the reload selects the user's default.
      setActiveWorkspaceId(null);
      window.location.href = "/settings?tab=workspace";
    } catch (err: any) {
      setError(err?.message || "Failed to delete workspace.");
      setBusyAction(null);
    }
  };

  const transferableMembers = members.filter(
    (m) => m.userId !== user?.id && m.role !== "owner",
  );

  return (
    <div className="space-y-8">
      <header className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-foreground">Workspace</h2>
          <p className="text-sm text-muted-foreground mt-2">Manage the active workspace and its members.</p>
        </div>
        <div className="inline-flex items-center gap-2 rounded-md border border-border bg-secondary/60 px-2.5 py-1.5 text-xs font-medium text-foreground">
          <Building2 className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          <span className="truncate max-w-[12rem]">{activeWorkspace?.name || "No workspace selected"}</span>
        </div>
      </header>

      {error && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          {error}
        </div>
      )}

      {canManageMembers && activeWorkspace && (
        <section className="rounded-lg border border-border bg-card">
          <div className="border-b border-border px-6 py-4">
            <h3 className="text-sm font-medium text-foreground">Workspace name</h3>
            <p className="text-xs text-muted-foreground mt-1">Visible to every member in the navbar and switcher.</p>
          </div>
          <div className="px-6 py-5">
            <div className="grid grid-cols-1 md:grid-cols-[1fr_auto] gap-3">
              <input
                value={renameDraft}
                onChange={(e) => setRenameDraft(e.target.value)}
                className="h-10 rounded-xl border border-border bg-background px-3 text-sm text-foreground outline-none focus:border-ring focus:ring-2 focus:ring-ring/30"
              />
              <Button
                onClick={handleRename}
                disabled={busyAction === "rename" || !renameDraft.trim() || renameDraft.trim() === workspaceName}
                variant="saramsa"
                className="h-10 flex items-center gap-2"
              >
                {busyAction === "rename" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                Save
              </Button>
            </div>
          </div>
        </section>
      )}

      {canManageMembers && (
        <section className="rounded-lg border border-border bg-card">
          <div className="border-b border-border px-6 py-4">
            <h3 className="text-sm font-medium text-foreground">Invite by email</h3>
            <p className="text-xs text-muted-foreground mt-1">
              They'll receive an invite link to create an account (or sign in) and join this workspace.
            </p>
          </div>
          <div className="px-6 py-5 space-y-5">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleInvite();
              }}
              className="grid grid-cols-1 md:grid-cols-[1fr_180px_auto] gap-3"
            >
              <input
                type="email"
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="teammate@example.com"
                className="h-10 rounded-xl border border-border bg-background px-3 text-sm text-foreground outline-none focus:border-ring focus:ring-2 focus:ring-ring/30"
              />
              <select
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value as AssignableWorkspaceRole)}
                className="h-10 rounded-xl border border-border bg-background px-3 text-sm text-foreground outline-none focus:border-ring focus:ring-2 focus:ring-ring/30"
              >
                <option value="viewer">Viewer</option>
                <option value="member">Member</option>
                <option value="admin">Admin</option>
              </select>
              <Button type="submit" disabled={busyAction === "invite"} variant="saramsa" className="h-10 flex items-center gap-2">
                {busyAction === "invite" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mail className="h-4 w-4" />}
                Send invite
              </Button>
            </form>

            {lastInviteUrl && lastInviteEmail && (
              <div className="rounded-md border border-saramsa-brand/30 bg-saramsa-brand/5 px-3 py-3 space-y-2">
                <p className="text-xs font-medium text-foreground break-words">
                  Invite sent to <span className="font-semibold">{lastInviteEmail}</span>
                  {lastInviteEmailSent ? '.' : '. (Email delivery failed — share the link below manually.)'}
                </p>
                <div className="flex items-center gap-2">
                  <code className="flex-1 truncate rounded-lg border border-border bg-background px-2 py-1.5 text-xs text-muted-foreground">
                    {lastInviteUrl}
                  </code>
                  <Button
                    type="button"
                    variant="outline"
                    className="h-8 px-2"
                    onClick={handleCopyInviteLink}
                    title="Copy invite link"
                  >
                    <Copy className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>
            )}
          </div>
        </section>
      )}

      {canManageMembers && invites.length > 0 && (
        <section className="rounded-lg border border-border bg-card">
          <div className="flex items-center gap-2 border-b border-border px-6 py-4">
            <Mail className="h-4 w-4 text-muted-foreground" />
            <h3 className="text-sm font-medium text-foreground">Pending invites</h3>
          </div>
          <ul className="divide-y divide-border">
            {invites.map((inv) => (
              <li key={inv.id} className="flex items-center justify-between gap-4 px-6 py-4">
                <div className="min-w-0">
                  <p className="text-sm font-medium text-foreground truncate">{inv.email}</p>
                  <p className="text-xs text-muted-foreground">
                    {inv.role} · {inv.status === "expired" ? "expired" : "expires"} {new Date(inv.expiresAt).toLocaleDateString()}
                  </p>
                </div>
                <Button
                  onClick={() => handleRevokeInvite(inv.id)}
                  disabled={busyAction === `revoke:${inv.id}`}
                  variant="ghost"
                  className="h-8 px-2 text-destructive hover:bg-destructive/10"
                  title="Revoke invitation"
                >
                  {busyAction === `revoke:${inv.id}` ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <X className="h-4 w-4" />
                  )}
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="rounded-lg border border-border bg-card">
        <div className="flex items-center gap-2 border-b border-border px-6 py-4">
          <Users className="h-4 w-4 text-muted-foreground" />
          <h3 className="text-sm font-medium text-foreground">Members</h3>
        </div>

        {loading ? (
          <div className="flex items-center justify-center py-10">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : (
          <ul className="divide-y divide-border max-h-[28rem] overflow-y-auto">
            {members.map((member) => {
              const displayName =
                `${member.firstName || ""} ${member.lastName || ""}`.trim() ||
                member.email ||
                member.userId;
              const removing = busyAction === `remove:${member.userId}`;
              const isCurrentUser = member.userId === user?.id;
              return (
                <li key={member.userId} className="flex items-center justify-between gap-4 px-6 py-4">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-foreground truncate">{displayName}</p>
                    <p className="text-xs text-muted-foreground truncate">{member.email || member.userId}</p>
                  </div>
                  <div className="flex items-center gap-3 flex-shrink-0">
                    <span className="rounded-full bg-secondary px-2.5 py-0.5 text-xs font-medium capitalize text-foreground">
                      {member.role}
                    </span>
                    {isCurrentUser && (
                      <span className="text-xs text-muted-foreground">You</span>
                    )}
                    {canManageMembers && member.role !== "owner" && !isCurrentUser && (
                      <Button
                        onClick={() => handleRemove(member.userId, displayName)}
                        disabled={removing}
                        variant="ghost"
                        className="h-8 px-2 text-destructive hover:bg-destructive/10"
                      >
                        {removing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="h-4 w-4" />}
                      </Button>
                    )}
                  </div>
                </li>
              );
            })}
            {!members.length && (
              <li className="px-6 py-10 text-sm text-muted-foreground">No members found for this workspace.</li>
            )}
          </ul>
        )}
      </section>

      {isOwner && activeWorkspace && (
        <section className="rounded-lg border border-destructive/30 bg-destructive/5">
          <div className="flex items-center gap-2 border-b border-destructive/30 px-6 py-4">
            <AlertTriangle className="h-4 w-4 text-destructive" />
            <h3 className="text-sm font-semibold text-destructive">Danger zone</h3>
          </div>

          <div className="px-6 py-5 space-y-6 divide-y divide-destructive/20">
            <div className="space-y-4">
              <div>
                <p className="text-sm font-medium text-foreground">Transfer ownership</p>
                <p className="text-xs text-muted-foreground mt-1">
                  Hand this workspace to another member. You will be demoted to admin.
                </p>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-[1fr_auto] gap-3">
                <select
                  value={transferTarget}
                  onChange={(e) => setTransferTarget(e.target.value)}
                  disabled={transferableMembers.length === 0}
                  className="h-10 rounded-xl border border-border bg-background px-3 text-sm text-foreground outline-none focus:border-ring focus:ring-2 focus:ring-ring/30 disabled:opacity-60"
                >
                  <option value="">{transferableMembers.length === 0 ? "No eligible members" : "Choose a new owner"}</option>
                  {transferableMembers.map((m) => (
                    <option key={m.userId} value={m.userId}>
                      {(m.firstName || m.lastName) ? `${m.firstName || ""} ${m.lastName || ""}`.trim() : m.email || m.userId}
                      {m.email ? ` (${m.email})` : ""}
                    </option>
                  ))}
                </select>
                <Button
                  onClick={handleTransfer}
                  disabled={busyAction === "transfer" || !transferTarget}
                  variant="outline"
                  className="h-10 flex items-center gap-2"
                >
                  {busyAction === "transfer" ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowRightLeft className="h-4 w-4" />}
                  Transfer
                </Button>
              </div>
            </div>

            <div className="pt-6 space-y-4">
              <div>
                <p className="text-sm font-medium text-destructive">Delete workspace</p>
                <p className="text-xs text-muted-foreground mt-1">
                  Permanently removes this workspace and every project, integration, and credit balance attached to it. This cannot be undone.
                </p>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-[1fr_auto] gap-3">
                <input
                  value={deleteConfirm}
                  onChange={(e) => setDeleteConfirm(e.target.value)}
                  placeholder={`Type "${workspaceName}" to confirm`}
                  className="h-10 rounded-xl border border-destructive/40 bg-background px-3 text-sm text-foreground outline-none focus:border-destructive focus:ring-2 focus:ring-destructive/30"
                />
                <Button
                  onClick={handleDelete}
                  disabled={busyAction === "delete" || deleteConfirm !== workspaceName}
                  variant="ghost"
                  className="h-10 flex items-center gap-2 text-destructive hover:bg-destructive/10 disabled:opacity-50"
                >
                  {busyAction === "delete" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="h-4 w-4" />}
                  Delete workspace
                </Button>
              </div>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
