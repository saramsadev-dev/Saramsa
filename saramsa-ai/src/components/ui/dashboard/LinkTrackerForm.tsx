'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useDispatch, useSelector } from 'react-redux';
import type { AppDispatch, RootState } from '@/store/store';
import { cn } from '@/components/ui/utils';
import type { WorkProvider } from '@/lib/providers';
import type { ApiProject, ExternalProject } from '@/types/api';
import { listExternalProjects } from '@/store/features/integrations/integrationsSlice';
import { updateProject } from '@/store/features/projects/projectsSlice';
import { TRACKERS, TRACKER_ORDER, isTracker } from '@/components/projects/trackers';
import { ErrorLine, btn, inputClass, row } from './projectSettingsUi';

const TOOLS_HREF = '/settings?tab=tools';

type Options = ExternalProject[] | 'loading' | 'error';
const optionLabel = (p: ExternalProject) => (p.key ? `${p.key} · ${p.name}` : p.name);

/** Where "Connect" sends the user for a tool that isn't connected yet; `returnTo` brings them back. */
export function connectToolHref(provider: WorkProvider, returnTo?: string) {
  if (!returnTo) return TOOLS_HREF;
  return `/config?tool=${provider}&returnTo=${encodeURIComponent(returnTo)}`;
}

function ProjectSelect({
  provider,
  options,
  value,
  disabled,
  onChange,
}: {
  provider: WorkProvider;
  options: Options | undefined;
  value: string;
  disabled: boolean;
  onChange: (id: string) => void;
}) {
  if (options === 'error') return <span className="text-xs text-red-600 dark:text-red-400">Could not load projects</span>;
  const list = Array.isArray(options) ? options : [];
  return (
    <div className="relative w-full min-w-0 sm:w-64">
      <select
        aria-label={`${TRACKERS[provider].name} project`}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className={cn(inputClass, 'h-9 appearance-none truncate pr-8 disabled:opacity-60')}
      >
        <option value="" disabled>
          {Array.isArray(options) ? 'Choose a project' : 'Loading…'}
        </option>
        {list.map((x) => (
          <option key={x.id} value={x.id}>
            {optionLabel(x)}
          </option>
        ))}
      </select>
      <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-zinc-500">
        <path d="m2 3.5 3 3 3-3" stroke="currentColor" strokeWidth="1.4" fill="none" />
      </svg>
    </div>
  );
}

export function TrackerName({ provider }: { provider: WorkProvider }) {
  const tracker = TRACKERS[provider];
  return (
    <div className="flex min-w-0 flex-1 items-center gap-4">
      {/* eslint-disable-next-line @next/next/no-img-element -- static brand SVG */}
      <img src={tracker.logo} alt="" className={cn('h-5 w-5 shrink-0', tracker.logoClass)} />
      <span className="text-sm text-zinc-900 dark:text-zinc-100">{tracker.name}</span>
    </div>
  );
}

export interface LinkTrackerFormProps {
  project: ApiProject;
  /** Called with the saved project after a link, a change of project or an unlink. */
  onLinked: (p: ApiProject) => void;
  /** Shows a Cancel button (in a dialog). */
  onCancel?: () => void;
  /** Read-only when false (non-admins in Project settings). Defaults to true. */
  canEdit?: boolean;
  /**
   * When set, tools that aren't connected yet get a "Connect" link to `/config?tool=…&returnTo=`
   * so the user comes back here; otherwise one link to Settings › Tools.
   */
  returnTo?: string;
}

/**
 * The project's work item tool: link one of the connected trackers to a project in it, change the
 * project, or unlink. Used by Project settings › Work item tool and by the in-place "Link a work
 * item tool" dialog of the User stories tab.
 */
export function LinkTrackerForm({ project, onLinked, onCancel, canEdit = true, returnTo }: LinkTrackerFormProps) {
  const dispatch = useDispatch<AppDispatch>();
  const accounts = useSelector((s: RootState) => s.integrations.accounts) ?? [];
  const link = (project.externalLinks ?? []).find((l) => isTracker(l.provider)) ?? null;
  const linkedProvider = link && isTracker(link.provider) ? link.provider : null;
  const [linking, setLinking] = useState<WorkProvider | null>(null);
  const [options, setOptions] = useState<Partial<Record<WorkProvider, Options>>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const accountFor = (p: WorkProvider): string | null =>
    (link?.provider === p ? link.integrationAccountId : null) ?? accounts.find((a) => a.provider === p)?.id ?? null;

  const active = linkedProvider ?? linking;
  const activeAccount = active ? accountFor(active) : null;
  useEffect(() => {
    if (!active || !activeAccount || options[active] !== undefined) return;
    setOptions((prev) => ({ ...prev, [active]: 'loading' }));
    listExternalProjects(activeAccount)
      .then((list) => setOptions((prev) => ({ ...prev, [active]: list })))
      .catch(() => setOptions((prev) => ({ ...prev, [active]: 'error' })));
  }, [active, activeAccount, options]);

  /** The tracker's projects, keeping the current link even if the list lacks it. */
  const choices = (p: WorkProvider): Options | undefined => {
    const loaded = options[p];
    if (!link || link.provider !== p || !Array.isArray(loaded) || loaded.some((x) => x.id === link.externalId)) return loaded;
    const current: ExternalProject = {
      id: link.externalId,
      key: link.externalKey ?? null,
      name: link.externalKey || link.externalId,
      url: link.url ?? '',
      description: '',
    };
    return [current, ...loaded];
  };

  const save = async (provider: WorkProvider | null, externalId: string | null) => {
    const loaded = provider ? choices(provider) : undefined;
    const picked = Array.isArray(loaded) ? loaded.find((x) => x.id === externalId) : undefined;
    const accountId = provider ? accountFor(provider) : null;
    if (provider && (!picked || !accountId)) return;
    setBusy(true);
    setError(null);
    const result = await dispatch(
      updateProject({
        id: project.id,
        externalLinks:
          provider && picked
            ? [{ provider, externalId: picked.id, externalKey: picked.key, url: picked.url, integrationAccountId: accountId }]
            : [],
      }),
    );
    setBusy(false);
    if (updateProject.fulfilled.match(result)) {
      onLinked(result.payload);
      setLinking(null);
    } else setError(result.payload || 'Could not update the work item tool.');
  };

  const connected = TRACKER_ORDER.filter((p) => accounts.some((a) => a.provider === p));
  const notConnected = TRACKER_ORDER.filter((p) => !connected.includes(p));

  return (
    <div>
      {linkedProvider && link ? (
        <div className={cn(row, 'flex-wrap sm:flex-nowrap')}>
          <TrackerName provider={linkedProvider} />
          <ProjectSelect
            provider={linkedProvider}
            options={choices(linkedProvider)}
            value={link.externalId}
            disabled={!canEdit || busy}
            onChange={(id) => void save(linkedProvider, id)}
          />
          {canEdit && (
            <button type="button" disabled={busy} onClick={() => void save(null, null)} className={btn}>
              Unlink
            </button>
          )}
        </div>
      ) : (
        <>
          {connected.length === 0 && !returnTo && (
            <div className={row}>
              <Link href={TOOLS_HREF} className={btn}>
                Connect a work item tool
              </Link>
            </div>
          )}
          {connected.map((p) => (
            <div key={p} className={cn(row, 'flex-wrap sm:flex-nowrap')}>
              <TrackerName provider={p} />
              {linking === p ? (
                <ProjectSelect provider={p} options={choices(p)} value="" disabled={busy} onChange={(id) => void save(p, id)} />
              ) : (
                canEdit && (
                  <button type="button" disabled={busy} onClick={() => setLinking(p)} className={btn}>
                    Link
                  </button>
                )
              )}
            </div>
          ))}
          {returnTo &&
            canEdit &&
            notConnected.map((p) => (
              <div key={p} className={cn(row, 'flex-wrap sm:flex-nowrap')}>
                <TrackerName provider={p} />
                <Link href={connectToolHref(p, returnTo)} className={btn}>
                  Connect
                </Link>
              </div>
            ))}
        </>
      )}
      <ErrorLine error={error} />
      {onCancel && (
        <div className="mt-5 flex justify-end">
          <button type="button" disabled={busy} onClick={onCancel} className={btn}>
            Cancel
          </button>
        </div>
      )}
    </div>
  );
}
