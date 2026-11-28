'use client';

import { useEffect, useRef, useState, type FormEvent } from 'react';
import Link from 'next/link';
import { motion, useReducedMotion } from 'framer-motion';
import { cn } from '@/components/ui/utils';
import { getApiErrorMessage } from '@/lib/apiRequest';
import { useDialogFocus } from '@/lib/useDialogFocus';
import type { WorkProvider } from '@/lib/providers';
import { listExternalProjects } from '@/store/features/integrations/integrationsSlice';
import type { ApiProject, ExternalProject, IntegrationAccount } from '@/types/api';
import { createProject, updateProject, type ProjectInput } from './projectsApi';
import { TRACKERS, TRACKER_ORDER, isTracker } from './trackers';

export type PanelMode = { kind: 'create'; provider?: WorkProvider } | { kind: 'edit'; project: ApiProject };

interface ProjectPanelProps {
  mode: PanelMode;
  /** The workspace's connected tracker account per provider. */
  accounts: Partial<Record<WorkProvider, IntegrationAccount>>;
  onClose: () => void;
  onSaved: (project: ApiProject) => void;
}

const EASE_OUT = [0.22, 1, 0.36, 1] as const;
const EASE_IN = [0.4, 0, 1, 1] as const;
const INSTANT = { duration: 0 };

const inputClass =
  'w-full min-w-0 rounded-lg border border-zinc-200 bg-white px-3 text-sm text-zinc-800 placeholder-zinc-500 outline-none transition ' +
  'focus:border-zinc-300 focus:shadow-[0_0_0_3px_rgba(255,137,33,.15)] ' +
  'dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100 dark:placeholder-zinc-500 dark:focus:border-zinc-700';

type Options = ExternalProject[] | 'loading' | 'error';

const optionLabel = (p: ExternalProject) => (p.key ? `${p.key} · ${p.name}` : p.name);

export function ProjectPanel({ mode, accounts, onClose, onSaved }: ProjectPanelProps) {
  const reduceMotion = useReducedMotion();
  const editing = mode.kind === 'edit' ? mode.project : null;
  const existingLink = editing?.externalLinks.find((l) => isTracker(l.provider)) ?? null;

  const [name, setName] = useState(editing?.name ?? '');
  const [description, setDescription] = useState(editing?.description ?? '');
  const [provider, setProvider] = useState<WorkProvider | null>(
    existingLink && isTracker(existingLink.provider)
      ? existingLink.provider
      : mode.kind === 'create'
        ? (mode.provider ?? null)
        : null,
  );
  const [externalId, setExternalId] = useState(existingLink?.externalId ?? '');
  const [options, setOptions] = useState<Partial<Record<WorkProvider, Options>>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const nameRef = useRef<HTMLInputElement | null>(null);
  // The name the panel filled in from a tracker project, replaced when another project is picked.
  const autoNameRef = useRef<string | null>(null);

  const trackers = TRACKER_ORDER.filter((p) => accounts[p] || existingLink?.provider === p);

  const panelRef = useRef<HTMLElement | null>(null);
  // Focus the name field, keep Tab inside the panel, and hand focus back on close.
  useDialogFocus(panelRef, { initialFocus: nameRef });

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  useEffect(() => {
    if (!provider || options[provider] !== undefined) return;
    const account = accounts[provider];
    if (!account) return;
    setOptions((prev) => ({ ...prev, [provider]: 'loading' }));
    listExternalProjects(account.id)
      .then((list) => setOptions((prev) => ({ ...prev, [provider]: list })))
      .catch(() => setOptions((prev) => ({ ...prev, [provider]: 'error' })));
  }, [provider, accounts, options]);

  /** The tracker projects to choose from, keeping the current link even if the list lacks it. */
  const choices = (p: WorkProvider): ExternalProject[] => {
    const loaded = options[p];
    const list = Array.isArray(loaded) ? loaded : [];
    if (existingLink && existingLink.provider === p && !list.some((x) => x.id === existingLink.externalId)) {
      const current: ExternalProject = {
        id: existingLink.externalId,
        key: existingLink.externalKey ?? null,
        name: existingLink.externalKey || existingLink.externalId,
        url: existingLink.url ?? '',
        description: '',
      };
      return [current, ...list];
    }
    return list;
  };

  const chooseProvider = (p: WorkProvider | null) => {
    if (p === provider) return;
    setProvider(p);
    setExternalId(p && existingLink?.provider === p ? existingLink.externalId : '');
  };

  const chooseProject = (id: string) => {
    setExternalId(id);
    const picked = provider ? choices(provider).find((x) => x.id === id) : undefined;
    if (picked && (name.trim() === '' || name === autoNameRef.current)) {
      setName(picked.name);
      autoNameRef.current = picked.name;
    }
  };

  const selectedProject = provider ? choices(provider).find((x) => x.id === externalId) : undefined;
  const ready = name.trim() !== '' && (provider === null || selectedProject !== undefined);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!ready || busy) return;
    const accountId = provider ? (accounts[provider]?.id ?? existingLink?.integrationAccountId ?? null) : null;
    const input: ProjectInput = {
      name: name.trim(),
      description: description.trim(),
      link: provider && selectedProject && accountId ? { provider, accountId, project: selectedProject } : null,
    };
    setBusy(true);
    setError(null);
    try {
      const saved = editing ? await updateProject(editing.id, input) : await createProject(input);
      onSaved(saved);
    } catch (err) {
      setError(getApiErrorMessage(err, editing ? 'Could not save the project.' : 'Could not create the project.'));
      setBusy(false);
    }
  };

  const title = editing ? 'Edit project' : 'New project';

  return (
    <>
      <motion.div
        aria-hidden="true"
        onClick={onClose}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1, transition: reduceMotion ? INSTANT : { duration: 0.3, ease: EASE_OUT } }}
        exit={{ opacity: 0, transition: reduceMotion ? INSTANT : { duration: 0.28, ease: EASE_IN } }}
        className="absolute inset-0 z-30 bg-zinc-900/20 dark:bg-black/40"
      />
      <motion.aside
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        aria-labelledby="project-panel-title"
        initial={{ x: '100%' }}
        animate={{ x: 0, transition: reduceMotion ? INSTANT : { duration: 0.45, ease: EASE_OUT } }}
        exit={{ x: '100%', transition: reduceMotion ? INSTANT : { duration: 0.28, ease: EASE_IN } }}
        className="absolute inset-y-0 right-0 z-40 flex w-full flex-col border-l border-zinc-200 bg-white shadow-[-30px_0_80px_-20px_rgba(0,0,0,.18)] sm:w-[440px] dark:border-zinc-800 dark:bg-card dark:shadow-[-30px_0_80px_-20px_rgba(0,0,0,.8)]"
      >
        <form noValidate onSubmit={submit} className="flex min-h-0 flex-1 flex-col">
          <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-5 sm:p-6 short:sm:p-5">
            <div className="flex items-center">
              <h2 id="project-panel-title" className="text-lg font-medium text-zinc-900 dark:text-zinc-50">
                {title}
              </h2>
              <button
                type="button"
                aria-label="Close"
                onClick={onClose}
                className="ml-auto grid h-8 w-8 place-items-center rounded-md text-zinc-500 transition hover:bg-zinc-100 hover:text-zinc-700 dark:text-zinc-500 dark:hover:bg-zinc-800 dark:hover:text-zinc-200"
              >
                <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
                  <path d="m3 3 8 8M11 3l-8 8" stroke="currentColor" strokeWidth="1.5" />
                </svg>
              </button>
            </div>

            <div className="mt-6 grid gap-1.5 short:mt-4">
              <label htmlFor="project-name" className="text-xs text-zinc-500">
                Name
              </label>
              <input
                id="project-name"
                ref={nameRef}
                value={name}
                maxLength={255}
                onChange={(e) => {
                  setName(e.target.value);
                  autoNameRef.current = null;
                }}
                className={cn(inputClass, 'h-10')}
              />
            </div>

            <div className="mt-4 grid gap-1.5 short:mt-3">
              <label htmlFor="project-description" className="text-xs text-zinc-500">
                Description <span className="text-zinc-500">· optional</span>
              </label>
              <textarea
                id="project-description"
                value={description}
                maxLength={5000}
                rows={3}
                onChange={(e) => setDescription(e.target.value)}
                className={cn(inputClass, 'resize-none py-2')}
              />
            </div>

            <div id="project-tracker-label" className="mt-6 text-xs text-zinc-500 short:mt-4">
              Send work items to
            </div>
            <div role="radiogroup" aria-labelledby="project-tracker-label" className="mt-2 grid gap-2">
              {trackers.map((p) => {
                const tracker = TRACKERS[p];
                const checked = provider === p;
                const state = options[p];
                return (
                  <div
                    key={p}
                    className={cn(
                      'flex min-w-0 items-center gap-3 rounded-lg border px-3 transition',
                      checked
                        ? 'border-orange-500/60 bg-orange-500/5'
                        : 'border-zinc-200 hover:border-zinc-300 dark:border-zinc-800 dark:hover:border-zinc-700',
                    )}
                  >
                    <button
                      type="button"
                      role="radio"
                      aria-checked={checked}
                      onClick={() => chooseProvider(p)}
                      className={cn(
                        'flex shrink-0 items-center gap-3 py-2.5 text-sm',
                        checked ? 'text-zinc-900 dark:text-zinc-100' : 'text-zinc-600 dark:text-zinc-400',
                        !checked && 'flex-1',
                      )}
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element -- static brand SVG */}
                      <img src={tracker.logo} alt="" className={cn('h-4 w-4', tracker.logoClass)} />
                      {tracker.name}
                      {!checked && (
                        <span aria-hidden="true" className="ml-auto text-xs text-zinc-500">
                          Choose a project
                        </span>
                      )}
                    </button>
                    {checked && (
                      <div className="relative ml-auto flex min-w-0 flex-1 items-center justify-end">
                        {state === 'error' ? (
                          <span className="text-xs text-red-600 dark:text-red-400">Could not load projects</span>
                        ) : (
                          <>
                            <select
                              aria-label={`${tracker.name} project`}
                              value={externalId}
                              onChange={(e) => chooseProject(e.target.value)}
                              className="w-full min-w-0 appearance-none truncate bg-transparent py-2.5 pr-5 text-right font-mono text-xs text-zinc-600 outline-none dark:text-zinc-400"
                            >
                              <option value="" disabled>
                                {state === 'loading' ? 'Loading…' : 'Choose a project'}
                              </option>
                              {choices(p).map((x) => (
                                <option key={x.id} value={x.id}>
                                  {optionLabel(x)}
                                </option>
                              ))}
                            </select>
                            <svg
                              width="10"
                              height="10"
                              viewBox="0 0 10 10"
                              aria-hidden="true"
                              className="pointer-events-none absolute right-0 text-zinc-500"
                            >
                              <path d="m2 3.5 3 3 3-3" stroke="currentColor" strokeWidth="1.4" fill="none" />
                            </svg>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
              <button
                type="button"
                role="radio"
                aria-checked={provider === null}
                onClick={() => chooseProvider(null)}
                className={cn(
                  'flex items-center rounded-lg border px-3 py-2.5 text-left text-sm transition',
                  provider === null
                    ? 'border-orange-500/60 bg-orange-500/5 text-zinc-900 dark:text-zinc-100'
                    : 'border-zinc-200 text-zinc-500 hover:border-zinc-300 dark:border-zinc-800 dark:hover:border-zinc-700',
                )}
              >
                Don&apos;t link a tracker yet
              </button>
            </div>
            {trackers.length === 0 && (
              <p className="mt-2 text-xs text-zinc-500">
                <Link href="/config" className="underline-offset-4 hover:text-zinc-800 hover:underline dark:hover:text-zinc-300">
                  Connect Jira, Azure DevOps, Asana or Linear
                </Link>{' '}
                to send work items there.
              </p>
            )}

            {error && (
              <p role="alert" className="mt-4 text-sm text-red-600 dark:text-red-400">
                {error}
              </p>
            )}
          </div>

          <div className="grid gap-1.5 border-t border-zinc-100 p-5 pt-4 sm:px-6 dark:border-transparent">
            <button
              type="submit"
              disabled={!ready || busy}
              className={cn(
                'h-10 w-full rounded-lg bg-orange-500 text-sm font-medium text-zinc-950 transition hover:bg-orange-400',
                busy ? 'disabled:cursor-wait' : 'disabled:cursor-not-allowed disabled:bg-zinc-200 disabled:text-zinc-500 dark:disabled:bg-zinc-800',
              )}
            >
              {busy ? (editing ? 'Saving…' : 'Creating…') : editing ? 'Save changes' : 'Create project'}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="h-9 w-full rounded-lg text-sm text-zinc-500 transition hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200"
            >
              Cancel
            </button>
          </div>
        </form>
      </motion.aside>
    </>
  );
}
