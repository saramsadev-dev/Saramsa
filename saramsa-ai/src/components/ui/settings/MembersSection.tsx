'use client';

import { useCallback, useEffect, useMemo, useRef, useState, type ClipboardEvent, type KeyboardEvent } from 'react';
import { toast } from 'sonner';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { cn } from '@/components/ui/utils';
import { useAuth } from '@/lib/useAuth';
import * as workspacesApi from '@/lib/workspacesApi';
import type { AssignableWorkspaceRole, WorkspaceInvite, WorkspaceMember } from '@/types/api';
import { menuItem, menuPanel } from '../nav/menu';
import { SectionTitle, btn, btnDangerSolid, btnPrimary, capitalize, errorText, popover, subText } from './ui';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Splits typed or pasted text into trimmed, lower-cased, de-duplicated addresses. */
export function splitEmails(text: string): string[] {
  const out: string[] = [];
  for (const part of text.split(/[\s,;]+/)) {
    const email = part.trim().toLowerCase();
    if (email && !out.includes(email)) out.push(email);
  }
  return out;
}

export const isEmail = (value: string) => EMAIL_RE.test(value);

const ROLES: AssignableWorkspaceRole[] = ['viewer', 'member', 'admin'];

/** What each role can do, as the workspace and project services enforce it. */
const ROLE_SUMMARY: Record<AssignableWorkspaceRole, string> = {
  viewer: 'Sees the projects they are added to. Can’t create projects.',
  member: 'Creates projects and works in the ones they are added to.',
  admin: 'Sees every project. Manages connections, members and billing.',
};

const PERMISSIONS: [string, boolean, boolean, boolean, boolean][] = [
  ['Create projects', false, true, true, true],
  ['See every project', false, false, true, true],
  ['Connections', false, false, true, true],
  ['Members & billing', false, false, true, true],
  ['Delete workspace', false, false, false, true],
];

const AVATAR_COLORS = ['#f4f4f5', '#a5b4fc', '#86efac', '#fcd34d', '#f9a8d4', '#7dd3fc'];

function avatarColor(id: string): string {
  let hash = 0;
  for (let i = 0; i < id.length; i++) hash = (hash * 31 + id.charCodeAt(i)) | 0;
  return AVATAR_COLORS[Math.abs(hash) % AVATAR_COLORS.length];
}

const memberName = (m: WorkspaceMember) => `${m.firstName || ''} ${m.lastName || ''}`.trim() || m.email;

function initials(m: WorkspaceMember): string {
  const fromName = [m.firstName, m.lastName].filter(Boolean).map((p) => p.charAt(0)).join('');
  return (fromName || m.email.charAt(0) || '?').slice(0, 2).toUpperCase();
}

export function MembersSection() {
  const { user, activeWorkspace } = useAuth();
  const workspaceId = activeWorkspace?.id ?? null;
  const role = activeWorkspace?.role;
  const canManage = role === 'owner' || role === 'admin';

  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [invites, setInvites] = useState<WorkspaceInvite[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');

  const load = useCallback(async () => {
    if (!workspaceId) {
      setLoading(false);
      return;
    }
    try {
      const [memberList, inviteList] = await Promise.all([
        workspacesApi.listMembers(workspaceId),
        // Invites are admin/owner only.
        canManage ? workspacesApi.listInvites(workspaceId).catch(() => [] as WorkspaceInvite[]) : Promise.resolve([]),
      ]);
      setMembers(memberList);
      setInvites(inviteList.filter((i) => i.status === 'pending' || i.status === 'expired'));
    } catch (err: any) {
      setError(err?.message || 'Failed to load members.');
    } finally {
      setLoading(false);
    }
  }, [workspaceId, canManage]);

  useEffect(() => {
    load();
  }, [load]);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return members;
    return members.filter((m) => memberName(m).toLowerCase().includes(q) || m.email.toLowerCase().includes(q));
  }, [members, query]);

  const changeRole = async (member: WorkspaceMember, next: AssignableWorkspaceRole) => {
    if (!workspaceId) return;
    setError(null);
    try {
      const updated = await workspacesApi.updateMemberRole(workspaceId, member.userId, next);
      setMembers((list) => list.map((m) => (m.userId === member.userId ? { ...m, role: updated.role } : m)));
    } catch (err: any) {
      setError(err?.message || 'Failed to change role.');
    }
  };

  const removeMember = async (member: WorkspaceMember) => {
    if (!workspaceId) return;
    await workspacesApi.removeMember(workspaceId, member.userId);
    setMembers((list) => list.filter((m) => m.userId !== member.userId));
    toast.success(`Removed ${memberName(member)}`);
  };

  const resend = async (invite: WorkspaceInvite) => {
    if (!workspaceId || invite.role === 'owner') return;
    setError(null);
    try {
      // Re-inviting refreshes the open invite and emails a new link.
      await workspacesApi.createInvite(workspaceId, { email: invite.email, role: invite.role });
      toast.success(`Invite resent to ${invite.email}`);
      await load();
    } catch (err: any) {
      setError(err?.message || 'Failed to resend invite.');
    }
  };

  const revoke = async (invite: WorkspaceInvite) => {
    if (!workspaceId) return;
    setError(null);
    try {
      await workspacesApi.revokeInvite(workspaceId, invite.id);
      setInvites((list) => list.filter((i) => i.id !== invite.id));
    } catch (err: any) {
      setError(err?.message || 'Failed to revoke invite.');
    }
  };

  return (
    <div className={cn('grid gap-10', canManage && 'lg:grid-cols-[minmax(0,1fr)_340px]')}>
      <div className="min-w-0">
        <div className="flex items-baseline">
          <SectionTitle>Members</SectionTitle>
          {!loading && <span className="ml-2 font-mono text-sm tabular-nums text-zinc-500">{members.length}</span>}
        </div>
        <input
          type="search"
          aria-label="Search members"
          placeholder="Search members"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="mt-5 h-9 w-full rounded-lg bg-white px-3 ring-1 ring-inset ring-zinc-200 dark:ring-0 text-sm text-zinc-800 placeholder-zinc-500 outline-none focus:shadow-[0_0_0_3px_rgba(249,115,22,.15)] dark:bg-zinc-900/60 dark:text-zinc-200"
        />
        {error && (
          <p role="alert" className={cn(errorText, 'mt-3')}>
            {error}
          </p>
        )}
        <div className="mt-3">
          {loading && <div className={cn(subText, 'py-4')}>Loading…</div>}
          {visible.map((m) => (
            <MemberRow
              key={m.userId}
              member={m}
              isSelf={m.userId === user?.id}
              canManage={canManage}
              onRoleChange={(r) => changeRole(m, r)}
              onRemove={() => removeMember(m)}
            />
          ))}
          {!loading && visible.length === 0 && <div className={cn(subText, 'border-t border-zinc-200 py-4 dark:border-zinc-800/80')}>No members match.</div>}
        </div>

        {canManage && invites.length > 0 && (
          <>
            <div className={cn(subText, 'mt-7')}>Waiting to join</div>
            <div className="mt-1">
              {invites.map((inv) => (
                <div key={inv.id} className="flex items-center gap-3 border-t border-zinc-200 py-3 dark:border-zinc-800/80 sm:gap-4">
                  <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full border border-dashed border-zinc-300 text-[11px] text-zinc-500 dark:border-zinc-600">
                    {inv.email.slice(0, 2).toUpperCase()}
                  </span>
                  <div className="min-w-0 flex-1 truncate text-sm text-zinc-700 dark:text-zinc-300">{inv.email}</div>
                  <span className="hidden text-sm text-zinc-500 sm:inline">
                    {capitalize(inv.role)}
                    {inv.status === 'expired' && ' · expired'}
                  </span>
                  <button type="button" onClick={() => resend(inv)} className="text-sm text-zinc-500 transition hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100">
                    Resend
                  </button>
                  <button type="button" onClick={() => revoke(inv)} className="text-sm text-zinc-400 transition hover:text-red-600 dark:text-zinc-500 dark:hover:text-red-400">
                    Revoke
                  </button>
                </div>
              ))}
            </div>
          </>
        )}
      </div>

      {canManage && workspaceId && <InvitePane workspaceId={workspaceId} onInvited={load} />}
    </div>
  );
}

interface MemberRowProps {
  member: WorkspaceMember;
  isSelf: boolean;
  canManage: boolean;
  onRoleChange: (role: AssignableWorkspaceRole) => void;
  onRemove: () => Promise<void>;
}

function MemberRow({ member, isSelf, canManage, onRoleChange, onRemove }: MemberRowProps) {
  const [menu, setMenu] = useState<'closed' | 'menu' | 'confirm'>('closed');
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const close = useCallback(() => setMenu('closed'), []);
  const editable = canManage && !isSelf && member.role !== 'owner';
  const name = memberName(member);

  const confirmRemove = async () => {
    setRemoving(true);
    setRemoveError(null);
    try {
      await onRemove();
    } catch (err: any) {
      setRemoveError(err?.message || 'Could not remove. Try again.');
      setRemoving(false);
    }
  };

  return (
    <div className="flex items-center gap-3 border-t border-zinc-200 py-3 dark:border-zinc-800/80 sm:gap-4">
      <span
        aria-hidden="true"
        className="grid h-8 w-8 shrink-0 place-items-center rounded-full text-[11px] font-semibold text-zinc-950"
        style={{ background: avatarColor(member.userId) }}
      >
        {initials(member)}
      </span>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm text-zinc-900 dark:text-zinc-100">
          {name}
          {isSelf && <span className="ml-1.5 text-xs text-zinc-500">you</span>}
        </div>
        <div className={cn(subText, 'truncate')}>{member.email}</div>
      </div>
      {editable ? (
        <select
          aria-label={`Role of ${name}`}
          value={member.role}
          onChange={(e) => onRoleChange(e.target.value as AssignableWorkspaceRole)}
          className="h-8 cursor-pointer rounded-md bg-transparent px-1 text-right text-sm text-zinc-700 outline-none hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-900 [&>option]:bg-white dark:[&>option]:bg-zinc-900"
        >
          {ROLES.map((r) => (
            <option key={r} value={r}>
              {capitalize(r)}
            </option>
          ))}
        </select>
      ) : (
        <span className="px-1 text-sm text-zinc-700 dark:text-zinc-300">{capitalize(member.role)}</span>
      )}
      <span className="w-7 shrink-0 text-right">
        {editable && (
          <button
            ref={buttonRef}
            type="button"
            aria-label={`Actions for ${name}`}
            aria-haspopup="menu"
            aria-expanded={menu !== 'closed'}
            onClick={() => setMenu(menu === 'closed' ? 'menu' : 'closed')}
            className="grid h-7 w-7 place-items-center rounded-md text-zinc-500 transition hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-900 dark:hover:text-zinc-100"
          >
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true" fill="currentColor">
              <circle cx="3" cy="7" r="1.2" />
              <circle cx="7" cy="7" r="1.2" />
              <circle cx="11" cy="7" r="1.2" />
            </svg>
          </button>
        )}
      </span>
      {menu === 'menu' && (
        <FloatingPanel anchorRef={buttonRef} onClose={close} role="menu" aria-label={`Actions for ${name}`} className={cn(menuPanel, 'w-52')}>
          <button type="button" role="menuitem" onClick={() => setMenu('confirm')} className={cn(menuItem, 'text-red-600 dark:text-red-400')}>
            Remove from workspace
          </button>
        </FloatingPanel>
      )}
      {menu === 'confirm' && (
        <FloatingPanel anchorRef={buttonRef} onClose={close} role="alertdialog" aria-label={`Remove ${name}?`} className={cn(popover, 'w-72')}>
          <p className="text-sm font-medium text-zinc-900 dark:text-zinc-100">Remove {name}?</p>
          {removeError && (
            <p role="alert" className={cn(errorText, 'mt-2 text-xs')}>
              {removeError}
            </p>
          )}
          <div className="mt-4 flex justify-end gap-2">
            <button type="button" onClick={close} className={btn}>
              Cancel
            </button>
            <button type="button" onClick={confirmRemove} disabled={removing} className={btnDangerSolid}>
              {removing ? 'Removing…' : 'Remove'}
            </button>
          </div>
        </FloatingPanel>
      )}
    </div>
  );
}

function InvitePane({ workspaceId, onInvited }: { workspaceId: string; onInvited: () => Promise<void> }) {
  const [emails, setEmails] = useState<string[]>([]);
  const [draft, setDraft] = useState('');
  const [role, setRole] = useState<AssignableWorkspaceRole>('member');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [undelivered, setUndelivered] = useState<{ email: string; url: string }[]>([]);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const add = (text: string) => {
    const found = splitEmails(text);
    if (found.length) setEmails((list) => [...list, ...found.filter((e) => !list.includes(e))]);
  };

  const commitDraft = () => {
    add(draft);
    setDraft('');
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' || e.key === ',' || e.key === ';' || e.key === ' ') {
      if (!draft.trim()) {
        if (e.key === 'Enter') e.preventDefault();
        return;
      }
      e.preventDefault();
      commitDraft();
    } else if (e.key === 'Backspace' && !draft && emails.length) {
      setEmails((list) => list.slice(0, -1));
    }
  };

  const onPaste = (e: ClipboardEvent<HTMLInputElement>) => {
    const text = e.clipboardData.getData('text');
    if (!/[\s,;]/.test(text.trim())) return;
    e.preventDefault();
    add(draft + text);
    setDraft('');
  };

  const pending = [...emails, ...splitEmails(draft)].filter((e, i, all) => all.indexOf(e) === i);
  const invalid = pending.filter((e) => !isEmail(e));
  const canSend = pending.length > 0 && invalid.length === 0 && !sending;

  const send = async () => {
    if (!canSend) return;
    setSending(true);
    setError(null);
    setUndelivered([]);
    const failed: string[] = [];
    const notEmailed: { email: string; url: string }[] = [];
    let firstError: string | null = null;
    for (const email of pending) {
      try {
        const invite = await workspacesApi.createInvite(workspaceId, { email, role });
        if (!invite.emailSent && invite.inviteUrl) notEmailed.push({ email, url: invite.inviteUrl });
      } catch (err: any) {
        failed.push(email);
        firstError ??= err?.message || 'Failed to send invite.';
      }
    }
    const sent = pending.length - failed.length;
    if (sent) toast.success(sent === 1 ? 'Invite sent' : `${sent} invites sent`);
    setEmails(failed);
    setDraft('');
    setUndelivered(notEmailed);
    if (firstError) setError(failed.length > 1 ? `${failed.length} invites failed: ${firstError}` : firstError);
    setSending(false);
    await onInvited();
  };

  return (
    <aside className="self-start rounded-2xl bg-white p-5 ring-1 ring-zinc-200 dark:bg-[#0f0f11] dark:ring-zinc-800">
      <div className="text-[15px] font-medium text-zinc-900 dark:text-zinc-50">Invite people</div>
      <div
        onClick={() => inputRef.current?.focus()}
        className="mt-3 flex min-h-[72px] cursor-text flex-wrap content-start gap-1.5 rounded-lg border border-zinc-200 bg-white p-2 focus-within:border-zinc-300 focus-within:shadow-[0_0_0_3px_rgba(249,115,22,.15)] dark:border-zinc-800 dark:bg-zinc-950 dark:focus-within:border-zinc-700"
      >
        {emails.map((email) => (
          <span
            key={email}
            className={cn(
              'flex max-w-full items-center gap-1.5 rounded-md px-2 py-1 text-xs',
              isEmail(email)
                ? 'bg-zinc-100 text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200'
                : 'bg-red-50 text-red-700 ring-1 ring-inset ring-red-200 dark:bg-red-950/40 dark:text-red-300 dark:ring-red-900',
            )}
          >
            <span className="truncate">{email}</span>
            <button
              type="button"
              aria-label={`Remove ${email}`}
              onClick={(e) => {
                e.stopPropagation();
                setEmails((list) => list.filter((x) => x !== email));
              }}
              className="text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100"
            >
              ✕
            </button>
          </span>
        ))}
        <input
          ref={inputRef}
          type="text"
          inputMode="email"
          aria-label="Email addresses"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          onPaste={onPaste}
          onBlur={commitDraft}
          placeholder={emails.length ? '' : 'Add emails, separated by commas'}
          className="min-w-[8rem] flex-1 bg-transparent px-1 py-1 text-xs text-zinc-800 placeholder-zinc-400 outline-none dark:text-zinc-200 dark:placeholder-zinc-600"
        />
      </div>

      <div role="radiogroup" aria-label="Role" className="mt-4 grid grid-cols-3 gap-1 rounded-lg bg-zinc-100 p-1 text-xs dark:bg-zinc-900">
        {ROLES.map((r) => (
          <button
            key={r}
            type="button"
            role="radio"
            aria-checked={role === r}
            onClick={() => setRole(r)}
            className={cn(
              'rounded-md py-1.5 text-center transition',
              role === r
                ? 'bg-white text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,.08)] dark:bg-zinc-700 dark:text-zinc-50'
                : 'text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200',
            )}
          >
            {capitalize(r)}
          </button>
        ))}
      </div>
      <div className="mt-2 text-xs text-zinc-500 dark:text-zinc-400">{ROLE_SUMMARY[role]}</div>

      {invalid.length > 0 && <p className="mt-3 text-xs text-red-600 dark:text-red-400">Check {invalid.length === 1 ? invalid[0] : `${invalid.length} addresses`}.</p>}
      {error && (
        <p role="alert" className="mt-3 text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      )}

      <button type="button" onClick={send} disabled={!canSend} className={cn(btnPrimary, 'mt-4 h-9 w-full text-sm')}>
        {sending ? 'Sending…' : pending.length > 1 ? `Send ${pending.length} invites` : 'Send invite'}
      </button>

      {undelivered.length > 0 && (
        <div className="mt-3 space-y-1.5">
          <p className="text-xs text-zinc-500">Email not delivered. Share the link:</p>
          {undelivered.map(({ email, url }) => (
            <div key={email} className="flex items-center gap-2 text-xs">
              <span className="min-w-0 flex-1 truncate text-zinc-700 dark:text-zinc-300">{email}</span>
              <button
                type="button"
                onClick={() => navigator.clipboard?.writeText(url).then(() => toast.success('Link copied')).catch(() => {})}
                className="text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100"
              >
                Copy link
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="mt-6 border-t border-zinc-200 pt-4 text-xs dark:border-zinc-800">
        <div className="grid grid-cols-[1fr_repeat(4,36px)] gap-y-2 text-zinc-600 dark:text-zinc-400">
          <span />
          {['View', 'Mem', 'Adm', 'Own'].map((h) => (
            <span key={h} className="text-center text-zinc-400 dark:text-zinc-500">
              {h}
            </span>
          ))}
          {PERMISSIONS.map(([label, ...allowed]) => (
            <PermissionRow key={label} label={label} allowed={allowed} />
          ))}
        </div>
      </div>
    </aside>
  );
}

function PermissionRow({ label, allowed }: { label: string; allowed: boolean[] }) {
  return (
    <>
      <span>{label}</span>
      {allowed.map((ok, i) => (
        <span key={i} className={cn('text-center', ok ? 'text-zinc-800 dark:text-zinc-200' : 'text-zinc-300 dark:text-zinc-700')}>
          {ok ? '✓' : '–'}
        </span>
      ))}
    </>
  );
}
