'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useSelector } from 'react-redux';
import type { RootState } from '@/store/store';
import { cn } from '@/components/ui/utils';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import { listMembers as listWorkspaceMembers } from '@/lib/workspacesApi';
import type { ApiProject, Page, ProjectMember, WorkspaceMember } from '@/types/api';
import { ErrorLine, btn, h2, inputClass, menuItem, panelClass, row } from './projectSettingsUi';

type AssignableRole = 'admin' | 'editor' | 'viewer';
const ROLES: { value: AssignableRole; label: string }[] = [
  { value: 'admin', label: 'Admin' },
  { value: 'editor', label: 'Editor' },
  { value: 'viewer', label: 'Viewer' },
];
const roleLabel = (role: string) => (role === 'owner' ? 'Owner' : (ROLES.find((r) => r.value === role)?.label ?? role));

const AVATAR_COLORS = ['#f4f4f5', '#a5b4fc', '#86efac', '#fca5a5', '#fcd34d', '#93c5fd', '#f9a8d4', '#5eead4'];

type Person = { userId: string; email: string; firstName: string; lastName: string };

const fullName = (p: Person) => [p.firstName, p.lastName].filter(Boolean).join(' ') || p.email;

function Avatar({ person }: { person: Person }) {
  const name = fullName(person);
  const initials =
    [person.firstName, person.lastName]
      .filter(Boolean)
      .map((s) => s[0])
      .join('')
      .slice(0, 2) || person.email.slice(0, 2);
  let hash = 0;
  for (const c of person.userId) hash = (hash * 31 + c.charCodeAt(0)) >>> 0;
  return (
    <span
      aria-hidden="true"
      title={name}
      style={{ background: AVATAR_COLORS[hash % AVATAR_COLORS.length] }}
      className="grid h-8 w-8 shrink-0 place-items-center rounded-full text-[11px] font-semibold text-zinc-950 uppercase ring-1 ring-zinc-200 dark:ring-0"
    >
      {initials}
    </span>
  );
}

function RoleSelect({
  value,
  onChange,
  disabled,
  label,
}: {
  value: AssignableRole;
  onChange: (role: AssignableRole) => void;
  disabled?: boolean;
  label: string;
}) {
  return (
    <span className="relative inline-flex items-center">
      <select
        aria-label={label}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value as AssignableRole)}
        className="cursor-pointer appearance-none bg-transparent py-1 pr-4 text-right text-sm text-zinc-700 outline-none disabled:cursor-default disabled:opacity-60 dark:text-zinc-300 [&>option]:bg-white dark:[&>option]:bg-zinc-900"
      >
        {ROLES.map((r) => (
          <option key={r.value} value={r.value}>
            {r.label}
          </option>
        ))}
      </select>
      <svg width="8" height="8" viewBox="0 0 10 10" aria-hidden="true" className="pointer-events-none absolute right-0 text-zinc-400 dark:text-zinc-600">
        <path d="m2 3.5 3 3 3-3" stroke="currentColor" strokeWidth="1.6" fill="none" />
      </svg>
    </span>
  );
}

function MemberMenu({ member, onRemove, disabled }: { member: ProjectMember; onRemove: () => void; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement | null>(null);
  return (
    <>
      <button
        ref={ref}
        type="button"
        aria-label={`More for ${fullName(member)}`}
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen((o) => !o)}
        className="grid h-7 w-7 place-items-center rounded-md text-zinc-400 transition hover:bg-zinc-100 hover:text-zinc-700 disabled:opacity-50 dark:text-zinc-600 dark:hover:bg-zinc-900 dark:hover:text-zinc-300"
      >
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
          <circle cx="3" cy="7" r="1.1" fill="currentColor" />
          <circle cx="7" cy="7" r="1.1" fill="currentColor" />
          <circle cx="11" cy="7" r="1.1" fill="currentColor" />
        </svg>
      </button>
      {open && (
        <FloatingPanel anchorRef={ref} onClose={() => setOpen(false)} role="menu" className={cn(panelClass, 'w-44')}>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              onRemove();
            }}
            className={cn(menuItem, 'text-red-600 dark:text-red-400')}
          >
            Remove from project
          </button>
        </FloatingPanel>
      )}
    </>
  );
}

function AddMemberPicker({
  anchorRef,
  workspaceId,
  excluded,
  onClose,
  onAdd,
}: {
  anchorRef: React.RefObject<HTMLButtonElement | null>;
  workspaceId: string;
  excluded: Set<string>;
  onClose: () => void;
  onAdd: (userId: string, role: AssignableRole) => void;
}) {
  const [people, setPeople] = useState<WorkspaceMember[] | 'loading' | 'error'>('loading');
  const [query, setQuery] = useState('');
  const [role, setRole] = useState<AssignableRole>('editor');

  useEffect(() => {
    let cancelled = false;
    listWorkspaceMembers(workspaceId)
      .then((list) => {
        if (!cancelled) setPeople(list);
      })
      .catch(() => {
        if (!cancelled) setPeople('error');
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId]);

  const q = query.trim().toLowerCase();
  const options = Array.isArray(people)
    ? people.filter((p) => !excluded.has(p.userId) && (!q || `${fullName(p)} ${p.email}`.toLowerCase().includes(q)))
    : [];

  return (
    <FloatingPanel anchorRef={anchorRef} onClose={onClose} role="dialog" aria-label="Add member" className={cn(panelClass, 'w-80')}>
      <div className="flex items-center gap-2">
        <input
          autoFocus
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search name or email"
          aria-label="Search workspace members"
          className={cn(inputClass, 'h-8 flex-1 text-[13px]')}
        />
        <span className="shrink-0 pr-1">
          <RoleSelect value={role} onChange={setRole} label="Role for the new member" />
        </span>
      </div>
      <div className="mt-1 max-h-64 overflow-y-auto">
        {people === 'loading' ? (
          <p className="px-2 py-2 text-[13px] text-zinc-500">Loading…</p>
        ) : people === 'error' ? (
          <p className="px-2 py-2 text-[13px] text-red-600 dark:text-red-400">Could not load workspace members</p>
        ) : options.length === 0 ? (
          <p className="px-2 py-2 text-[13px] text-zinc-500">No one to add</p>
        ) : (
          options.map((p) => (
            <button key={p.userId} type="button" onClick={() => onAdd(p.userId, role)} className={menuItem}>
              <Avatar person={p} />
              <span className="min-w-0">
                <span className="block truncate text-zinc-900 dark:text-zinc-100">{fullName(p)}</span>
                <span className="block truncate text-xs text-zinc-500">{p.email}</span>
              </span>
            </button>
          ))
        )}
      </div>
    </FloatingPanel>
  );
}

export function ProjectMembers({ project, canManage }: { project: ApiProject; canManage: boolean }) {
  const meId = useSelector((s: RootState) => s.auth.user?.id ?? null);
  const [members, setMembers] = useState<ProjectMember[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const addRef = useRef<HTMLButtonElement | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await apiRequest('get', endpoints.projects.members(project.id));
      setMembers((res.data as Page<ProjectMember>).items);
    } catch (err) {
      setError(getApiErrorMessage(err, 'Could not load members.'));
    }
  }, [project.id]);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async (action: () => Promise<unknown>, fallback: string) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      await load();
    } catch (err) {
      setError(getApiErrorMessage(err, fallback));
    } finally {
      setBusy(false);
    }
  };

  const setRole = (userId: string, role: AssignableRole) =>
    run(() => apiRequest('put', endpoints.projects.member(project.id, userId), { role }), 'Could not change the role.');

  const remove = (userId: string) =>
    run(() => apiRequest('delete', endpoints.projects.member(project.id, userId)), 'Could not remove the member.');

  return (
    <div>
      <div className="flex items-center">
        <h2 className={h2}>Members</h2>
        <div className="flex-1" />
        {canManage && (
          <button ref={addRef} type="button" disabled={busy} onClick={() => setAdding((a) => !a)} className={btn}>
            Add member
          </button>
        )}
      </div>
      <div className="mt-4">
        {(members ?? []).map((m) => {
          const changeable = canManage && m.role !== 'owner' && m.userId !== meId;
          return (
            <div key={m.userId} className={row}>
              <Avatar person={m} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm text-zinc-900 dark:text-zinc-100">
                  {fullName(m)}
                  {m.userId === meId && <span className="ml-2 text-xs text-zinc-500">you</span>}
                </div>
                <div className="truncate text-[13px] text-zinc-500">{m.email}</div>
              </div>
              <div className="w-24 shrink-0 text-right">
                {changeable ? (
                  <RoleSelect
                    value={m.role as AssignableRole}
                    disabled={busy}
                    onChange={(role) => void setRole(m.userId, role)}
                    label={`Role of ${fullName(m)}`}
                  />
                ) : (
                  <span className="text-sm text-zinc-700 dark:text-zinc-300">{roleLabel(m.role)}</span>
                )}
              </div>
              {canManage && (
                <div className="w-7 shrink-0">
                  {changeable && <MemberMenu member={m} disabled={busy} onRemove={() => void remove(m.userId)} />}
                </div>
              )}
            </div>
          );
        })}
      </div>
      <ErrorLine error={error} />
      {adding && (
        <AddMemberPicker
          anchorRef={addRef}
          workspaceId={project.workspaceId}
          excluded={new Set((members ?? []).map((m) => m.userId))}
          onClose={() => setAdding(false)}
          onAdd={(userId, role) => {
            setAdding(false);
            void run(
              () => apiRequest('put', endpoints.projects.member(project.id, userId), { role }),
              'Could not add the member.',
            );
          }}
        />
      )}
    </div>
  );
}
