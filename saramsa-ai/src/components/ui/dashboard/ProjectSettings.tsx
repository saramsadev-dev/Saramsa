'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useDispatch, useSelector } from 'react-redux';
import type { AppDispatch, RootState } from '@/store/store';
import { cn } from '@/components/ui/utils';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { getApiErrorMessage } from '@/lib/apiRequest';
import type { WorkProvider } from '@/lib/providers';
import type { ApiProject, ExternalProject, WorkItemQualityRules } from '@/types/api';
import { getQualityRules, saveQualityRules } from '@/lib/workItemsApi';
import {
  createFeedbackSource,
  deleteFeedbackSource,
  fetchFeedbackSources,
  fetchIntegrationAccounts,
  fetchSlackChannels,
  listExternalProjects,
} from '@/store/features/integrations/integrationsSlice';
import { deleteProject, updateProject } from '@/store/features/projects/projectsSlice';
import { getProject } from '@/components/projects/projectsApi';
import { TRACKERS, TRACKER_ORDER, isTracker } from '@/components/projects/trackers';
import { ProjectMembers } from './ProjectMembers';
import { ErrorLine, btn, h2, inputClass, menuItem, panelClass, row } from './projectSettingsUi';

export type SettingsSection = 'general' | 'sources' | 'tool' | 'quality' | 'members' | 'danger';

const NAV: { key: SettingsSection; label: string }[] = [
  { key: 'general', label: 'General' },
  { key: 'sources', label: 'Feedback sources' },
  { key: 'tool', label: 'Work item tool' },
  { key: 'quality', label: 'Quality rules' },
  { key: 'members', label: 'Members' },
  { key: 'danger', label: 'Danger zone' },
];

export const SETTINGS_SECTIONS: readonly SettingsSection[] = NAV.map((n) => n.key);

/** `?section=` value → section, or null when missing/unknown (e.g. `parseSettingsSection('sources')`). */
export function parseSettingsSection(raw: string | null | undefined): SettingsSection | null {
  return raw && (SETTINGS_SECTIONS as readonly string[]).includes(raw) ? (raw as SettingsSection) : null;
}

/** Description limit enforced by the backend; the counter appears from 90% of it. */
export const DESCRIPTION_MAX = 5000;
const DESCRIPTION_COUNTER_FROM = 4500;

const RANK: Record<string, number> = { viewer: 1, editor: 2, admin: 3, owner: 4 };
const atLeast = (role: string | undefined, minimum: string) => (RANK[role ?? ''] ?? 0) >= RANK[minimum];

const SOURCES_HREF = '/settings?tab=sources';
const TOOLS_HREF = '/settings?tab=tools';

/**
 * Opens on `initialSection` when given, else on the URL's `?section=` (e.g. `?tab=settings&section=sources`),
 * else on General. A changed `initialSection` prop switches the section. Sections the user can't see
 * (Quality rules for non-admins, Danger zone without delete rights) fall back to General.
 */
export function ProjectSettings({ projectId, initialSection }: { projectId: string; initialSection?: SettingsSection }) {
  const dispatch = useDispatch<AppDispatch>();
  const searchParams = useSearchParams();
  const requested = initialSection ?? parseSettingsSection(searchParams?.get('section')) ?? 'general';
  const [project, setProject] = useState<ApiProject | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [section, setSection] = useState<SettingsSection>(requested);

  useEffect(() => {
    setSection(requested);
  }, [requested]);

  useEffect(() => {
    let cancelled = false;
    getProject(projectId)
      .then((p) => {
        if (!cancelled) setProject(p);
      })
      .catch((err) => {
        if (!cancelled) setLoadError(getApiErrorMessage(err, 'Could not load the project.'));
      });
    dispatch(fetchIntegrationAccounts());
    dispatch(fetchFeedbackSources({ projectId }));
    return () => {
      cancelled = true;
    };
  }, [projectId, dispatch]);

  const isAdmin = atLeast(project?.role, 'admin');
  const canDelete = project?.canDelete ?? false;
  const nav = NAV.filter((n) => (n.key !== 'danger' || canDelete) && (n.key !== 'quality' || isAdmin));
  // Until the project (and so the role) is known keep the requested section; then fall back if it's hidden.
  const shown: SettingsSection = !project || nav.some((n) => n.key === section) ? section : 'general';

  let content: ReactNode = null;
  if (loadError) content = <ErrorLine error={loadError} />;
  else if (!project) content = null;
  else if (shown === 'general') content = <General project={project} canEdit={isAdmin} onSaved={setProject} />;
  else if (shown === 'sources') content = <Sources projectId={projectId} canEdit={atLeast(project.role, 'editor')} />;
  else if (shown === 'tool') content = <Tool project={project} canEdit={isAdmin} onSaved={setProject} />;
  else if (shown === 'quality') content = <QualityRules projectId={projectId} />;
  else if (shown === 'members') content = <ProjectMembers project={project} canManage={isAdmin} />;
  else if (shown === 'danger' && canDelete) content = <Danger projectId={projectId} />;

  return (
    <div className="flex h-full min-h-0 flex-col md:flex-row">
      <nav
        aria-label="Project settings"
        className="flex shrink-0 gap-1 overflow-x-auto border-b border-zinc-200 bg-zinc-50 px-3 py-2 md:w-[220px] md:flex-col md:overflow-visible md:border-r md:border-b-0 md:py-5 dark:border-zinc-800 dark:bg-card"
      >
        {nav.map((n) => {
          const on = n.key === shown;
          return (
            <button
              key={n.key}
              type="button"
              aria-current={on ? 'page' : undefined}
              onClick={() => setSection(n.key)}
              className={cn(
                'shrink-0 rounded-lg px-3 py-[7px] text-left text-sm whitespace-nowrap transition',
                on
                  ? n.key === 'danger'
                    ? 'bg-zinc-200/70 font-medium text-red-600 dark:bg-zinc-800/70 dark:text-red-400'
                    : 'bg-zinc-200/70 font-medium text-zinc-900 dark:bg-zinc-800/70 dark:text-zinc-50'
                  : n.key === 'danger'
                    ? 'text-red-600 hover:bg-red-500/5 dark:text-red-400/80'
                    : 'text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-300 dark:hover:bg-zinc-900 dark:hover:text-zinc-100',
              )}
            >
              {n.label}
            </button>
          );
        })}
      </nav>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-8 md:px-12 md:py-8">
        <div className="max-w-[720px]">{content}</div>
      </div>
    </div>
  );
}

function General({ project, canEdit, onSaved }: { project: ApiProject; canEdit: boolean; onSaved: (p: ApiProject) => void }) {
  const dispatch = useDispatch<AppDispatch>();
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const changed = name.trim() !== project.name || description.trim() !== project.description;
  const ready = canEdit && changed && name.trim() !== '' && !busy;

  const save = async () => {
    if (!ready) return;
    setBusy(true);
    setError(null);
    const result = await dispatch(updateProject({ id: project.id, name: name.trim(), description: description.trim() }));
    setBusy(false);
    if (updateProject.fulfilled.match(result)) {
      onSaved(result.payload);
      setName(result.payload.name);
      setDescription(result.payload.description);
    } else setError(result.payload || 'Could not save the project.');
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <h2 className={h2}>General</h2>
      <div className="mt-4">
        <div className={cn(row, 'flex-wrap sm:flex-nowrap')}>
          <label htmlFor="ps-name" className="w-36 shrink-0 text-[13px] text-zinc-500">
            Name
          </label>
          <input
            id="ps-name"
            value={name}
            maxLength={255}
            readOnly={!canEdit}
            onChange={(e) => setName(e.target.value)}
            className={cn(inputClass, 'h-9 sm:w-80')}
          />
          <div className="hidden flex-1 sm:block" />
          {canEdit && (
            <button type="submit" disabled={!ready} className={btn}>
              {busy ? 'Saving…' : 'Save'}
            </button>
          )}
        </div>
        <div className={cn(row, 'flex-wrap sm:flex-nowrap')}>
          <label htmlFor="ps-description" className="w-36 shrink-0 self-start pt-2 text-[13px] text-zinc-500">
            Description
          </label>
          <div className="w-full sm:w-80">
            <textarea
              id="ps-description"
              value={description}
              maxLength={DESCRIPTION_MAX}
              rows={4}
              readOnly={!canEdit}
              aria-describedby={description.length >= DESCRIPTION_COUNTER_FROM ? 'ps-description-count' : undefined}
              onChange={(e) => setDescription(e.target.value)}
              className={cn(inputClass, 'block min-h-[84px] resize-y py-2 leading-5')}
            />
            {description.length >= DESCRIPTION_COUNTER_FROM && (
              <p
                id="ps-description-count"
                className={cn(
                  'mt-1 text-right text-xs tabular-nums',
                  description.length >= DESCRIPTION_MAX ? 'text-red-600 dark:text-red-400' : 'text-zinc-500',
                )}
              >
                {description.length.toLocaleString('en-US')} / {DESCRIPTION_MAX.toLocaleString('en-US')}
              </p>
            )}
          </div>
        </div>
      </div>
      <ErrorLine error={error} />
    </form>
  );
}

function Sources({ projectId, canEdit }: { projectId: string; canEdit: boolean }) {
  const dispatch = useDispatch<AppDispatch>();
  const { accounts, feedbackSources, slackChannels, fetchingChannels } = useSelector((s: RootState) => s.integrations);
  const slack = accounts.find((a) => a.provider === 'slack') ?? null;
  const linked = feedbackSources.filter((s) => s.provider === 'slack' && s.projectId === projectId);
  const [picking, setPicking] = useState(false);
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const addRef = useRef<HTMLButtonElement | null>(null);

  const openPicker = () => {
    if (slack && slackChannels.length === 0 && !fetchingChannels) dispatch(fetchSlackChannels({ accountId: slack.id }));
    setQuery('');
    setPicking(true);
  };

  const add = async (channelId: string, channelName: string) => {
    if (!slack) return;
    setPicking(false);
    setBusy(true);
    setError(null);
    const result = await dispatch(createFeedbackSource({ projectId, integrationAccountId: slack.id, channelId, channelName }));
    if (!createFeedbackSource.fulfilled.match(result)) setError(result.payload || `Could not add #${channelName}.`);
    setBusy(false);
  };

  const remove = async (sourceId: string) => {
    setBusy(true);
    setError(null);
    const result = await dispatch(deleteFeedbackSource({ projectId, sourceId }));
    if (!deleteFeedbackSource.fulfilled.match(result)) setError(result.payload || 'Could not remove the channel.');
    setBusy(false);
  };

  const linkedIds = new Set(linked.map((s) => s.channelId));
  const q = query.trim().toLowerCase();
  const options = slackChannels.filter((c) => !linkedIds.has(c.id) && (!q || c.name.toLowerCase().includes(q)));
  const chip = 'inline-flex items-center gap-1.5 rounded-md bg-zinc-100 px-2 py-[3px] text-xs dark:bg-zinc-800';

  return (
    <div>
      <h2 className={h2}>Feedback sources</h2>
      <div className="mt-4">
        <div className={row}>
          {/* eslint-disable-next-line @next/next/no-img-element -- static brand SVG */}
          <img src="/integrations/slack.svg" alt="" className="h-5 w-5 shrink-0" />
          <div className="min-w-0 flex-1">
            <div className="text-sm text-zinc-900 dark:text-zinc-100">Slack</div>
            {slack && (linked.length > 0 || canEdit) && (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {linked.map((s) => (
                  <span key={s.id} className={cn(chip, 'text-zinc-700 dark:text-zinc-300')}>
                    #{s.channelName}
                    {canEdit && (
                      <button
                        type="button"
                        aria-label={`Remove #${s.channelName}`}
                        disabled={busy}
                        onClick={() => void remove(s.id)}
                        className="text-zinc-500 hover:text-zinc-800 disabled:opacity-50 dark:text-zinc-500 dark:hover:text-zinc-200"
                      >
                        <svg width="8" height="8" viewBox="0 0 8 8" aria-hidden="true">
                          <path d="m1 1 6 6M7 1 1 7" stroke="currentColor" strokeWidth="1.3" />
                        </svg>
                      </button>
                    )}
                  </span>
                ))}
                {canEdit && (
                  <button
                    ref={addRef}
                    type="button"
                    disabled={busy}
                    onClick={() => (picking ? setPicking(false) : openPicker())}
                    className={cn(chip, 'text-zinc-500 hover:text-zinc-800 disabled:opacity-50 dark:hover:text-zinc-200')}
                  >
                    + Add channel
                  </button>
                )}
              </div>
            )}
          </div>
          {!slack && (
            <Link href={SOURCES_HREF} className={btn}>
              Connect
            </Link>
          )}
        </div>
      </div>
      <ErrorLine error={error} />
      {picking && (
        <FloatingPanel anchorRef={addRef} onClose={() => setPicking(false)} align="start" className={cn(panelClass, 'w-64')}>
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search channels"
            aria-label="Search channels"
            className={cn(inputClass, 'h-8 text-[13px]')}
          />
          <div className="mt-1 max-h-60 overflow-y-auto">
            {fetchingChannels && slackChannels.length === 0 ? (
              <p className="px-2 py-2 text-[13px] text-zinc-500">Loading…</p>
            ) : options.length === 0 ? (
              <p className="px-2 py-2 text-[13px] text-zinc-500">No channels</p>
            ) : (
              options.map((c) => (
                <button key={c.id} type="button" onClick={() => void add(c.id, c.name)} className={menuItem}>
                  #{c.name}
                </button>
              ))
            )}
          </div>
        </FloatingPanel>
      )}
    </div>
  );
}

type Options = ExternalProject[] | 'loading' | 'error';
const optionLabel = (p: ExternalProject) => (p.key ? `${p.key} · ${p.name}` : p.name);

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

function Tool({ project, canEdit, onSaved }: { project: ApiProject; canEdit: boolean; onSaved: (p: ApiProject) => void }) {
  const dispatch = useDispatch<AppDispatch>();
  const accounts = useSelector((s: RootState) => s.integrations.accounts);
  const link = project.externalLinks.find((l) => isTracker(l.provider)) ?? null;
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
      onSaved(result.payload);
      setLinking(null);
    } else setError(result.payload || 'Could not update the work item tool.');
  };

  const connected = TRACKER_ORDER.filter((p) => accounts.some((a) => a.provider === p));

  return (
    <div>
      <h2 className={h2}>Work item tool</h2>
      <div className="mt-4">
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
        ) : connected.length === 0 ? (
          <div className={row}>
            <Link href={TOOLS_HREF} className={btn}>
              Connect a work item tool
            </Link>
          </div>
        ) : (
          connected.map((p) => (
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
          ))
        )}
      </div>
      <ErrorLine error={error} />
    </div>
  );
}

function TrackerName({ provider }: { provider: WorkProvider }) {
  const tracker = TRACKERS[provider];
  return (
    <div className="flex min-w-0 flex-1 items-center gap-4">
      {/* eslint-disable-next-line @next/next/no-img-element -- static brand SVG */}
      <img src={tracker.logo} alt="" className={cn('h-5 w-5 shrink-0', tracker.logoClass)} />
      <span className="text-sm text-zinc-900 dark:text-zinc-100">{tracker.name}</span>
    </div>
  );
}

const RULE_LIMIT = 5000;

const DEFAULT_RULES: WorkItemQualityRules = {
  requireAcceptanceCriteria: true,
  minAcceptanceCriteriaLength: 20,
  requirePriority: true,
  requireTags: false,
  minDescriptionLength: 30,
  allowPushWithWarnings: false,
};

const RULE_KEYS = Object.keys(DEFAULT_RULES) as (keyof WorkItemQualityRules)[];
const sameRules = (a: WorkItemQualityRules, b: WorkItemQualityRules) => RULE_KEYS.every((k) => a[k] === b[k]);

type RuleFlag = 'requireAcceptanceCriteria' | 'requirePriority' | 'requireTags' | 'allowPushWithWarnings';
type RuleLength = 'minAcceptanceCriteriaLength' | 'minDescriptionLength';

/** Checks run on user stories before they're sent to the work item tool. Admins only (the nav hides it otherwise). */
function QualityRules({ projectId }: { projectId: string }) {
  const [saved, setSaved] = useState<WorkItemQualityRules | null>(null);
  const [rules, setRules] = useState<WorkItemQualityRules>(DEFAULT_RULES);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getQualityRules(projectId)
      .then((r) => {
        if (cancelled) return;
        setSaved(r);
        setRules(r);
      })
      .catch((err) => {
        if (!cancelled) setLoadError(getApiErrorMessage(err, 'Could not load the quality rules.'));
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  if (loadError) return <ErrorLine error={loadError} />;
  if (!saved) return null;

  const set = <K extends keyof WorkItemQualityRules>(key: K, value: WorkItemQualityRules[K]) =>
    setRules((prev) => ({ ...prev, [key]: value }));
  const clampLength = (raw: string) => Math.max(0, Math.min(RULE_LIMIT, Math.floor(Number(raw) || 0)));
  const changed = !sameRules(rules, saved);

  const save = async () => {
    if (!changed || busy) return;
    setBusy(true);
    setError(null);
    try {
      const next = await saveQualityRules(projectId, rules);
      setSaved(next);
      setRules(next);
    } catch (err) {
      setError(getApiErrorMessage(err, 'Could not save the quality rules.'));
    } finally {
      setBusy(false);
    }
  };

  const flag = (id: string, label: string, key: RuleFlag) => (
    <div className={row}>
      <label htmlFor={id} className="flex min-w-0 flex-1 cursor-pointer items-center gap-3 text-sm text-zinc-900 dark:text-zinc-100">
        <input
          id={id}
          type="checkbox"
          checked={rules[key]}
          onChange={(e) => set(key, e.target.checked)}
          className="h-4 w-4 shrink-0 accent-orange-500"
        />
        {label}
      </label>
    </div>
  );

  const length = (id: string, label: string, key: RuleLength, disabled = false) => (
    <div className={cn(row, 'flex-wrap sm:flex-nowrap')}>
      <label htmlFor={id} className={cn('min-w-0 flex-1 text-sm text-zinc-900 dark:text-zinc-100', disabled && 'opacity-50')}>
        {label}
      </label>
      <div className="flex items-center gap-2">
        <input
          id={id}
          type="number"
          inputMode="numeric"
          min={0}
          max={RULE_LIMIT}
          disabled={disabled}
          value={rules[key]}
          onChange={(e) => set(key, clampLength(e.target.value))}
          className={cn(inputClass, 'h-9 w-24 text-right tabular-nums disabled:opacity-50')}
        />
        <span className={cn('text-[13px] text-zinc-500', disabled && 'opacity-50')}>characters</span>
      </div>
    </div>
  );

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div className="flex items-center gap-4">
        <h2 className={cn(h2, 'flex-1')}>Quality rules</h2>
        <button type="submit" disabled={!changed || busy} className={btn}>
          {busy ? 'Saving…' : 'Save'}
        </button>
      </div>
      <p className="mt-1 text-[13px] text-zinc-500">Checked on each user story before it&apos;s sent to the work item tool.</p>
      <div className="mt-4">
        {flag('qr-ac', 'Require acceptance criteria', 'requireAcceptanceCriteria')}
        {length('qr-ac-min', 'Minimum acceptance criteria length', 'minAcceptanceCriteriaLength', !rules.requireAcceptanceCriteria)}
        {length('qr-desc-min', 'Minimum description length', 'minDescriptionLength')}
        {flag('qr-priority', 'Require a priority', 'requirePriority')}
        {flag('qr-tags', 'Require tags', 'requireTags')}
        {flag('qr-warnings', 'Allow sending with warnings', 'allowPushWithWarnings')}
      </div>
      <ErrorLine error={error} />
    </form>
  );
}

function Danger({ projectId }: { projectId: string }) {
  const dispatch = useDispatch<AppDispatch>();
  const router = useRouter();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const remove = async () => {
    setBusy(true);
    setError(null);
    const result = await dispatch(deleteProject(projectId));
    if (deleteProject.fulfilled.match(result)) {
      router.push('/projects');
      return;
    }
    setBusy(false);
    setError(result.payload || 'Could not delete the project.');
  };

  return (
    <div>
      <h2 className={cn(h2, 'text-red-600 dark:text-red-400')}>Danger zone</h2>
      <div className="mt-4">
        <div className={row}>
          <div className="min-w-0 flex-1 text-sm text-zinc-900 dark:text-zinc-100">
            {confirming ? 'Delete this project and everything in it?' : 'Delete project'}
          </div>
          {confirming ? (
            <>
              <button type="button" disabled={busy} onClick={() => setConfirming(false)} className={btn}>
                Cancel
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void remove()}
                className="inline-flex h-8 shrink-0 items-center rounded-lg bg-red-600 px-3 text-[13px] font-medium text-white transition hover:bg-red-500 disabled:opacity-50"
              >
                {busy ? 'Deleting…' : 'Delete'}
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => setConfirming(true)}
              className="inline-flex h-8 shrink-0 items-center rounded-lg px-3 text-[13px] text-red-600 ring-1 ring-red-300 ring-inset transition hover:bg-red-50 dark:text-red-400 dark:ring-red-900 dark:hover:bg-red-950/40"
            >
              Delete
            </button>
          )}
        </div>
      </div>
      <ErrorLine error={error} />
    </div>
  );
}
