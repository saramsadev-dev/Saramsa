'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { AnimatePresence } from 'framer-motion';
import { cn } from '@/components/ui/utils';
import { getApiErrorMessage } from '@/lib/apiRequest';
import { encryptProjectId } from '@/lib/encryption';
import type { WorkProvider } from '@/lib/providers';
import { listIntegrationAccounts } from '@/store/features/integrations/integrationsSlice';
import { markProjectViewed } from '@/store/features/projects/projectsSlice';
import type { ApiProject, IntegrationAccount, ProjectSummary } from '@/types/api';
import { ProjectPanel, type PanelMode } from './ProjectPanel';
import { ProjectRow, ROW_GRID } from './ProjectRow';
import { PAGE_SIZE, deleteProject, getProjectSummaries, listProjectsPage } from './projectsApi';
import { TRACKERS, TRACKER_ORDER, isTracker } from './trackers';

const SEARCH_DEBOUNCE_MS = 250;
/** Page numbers are listed only up to this many pages; beyond it Previous/Next suffice. */
const MAX_PAGE_BUTTONS = 7;

const primaryButton =
  'flex shrink-0 items-center rounded-lg bg-orange-500 text-sm font-medium text-zinc-950 transition hover:bg-orange-400 active:scale-[.98]';

interface ListState {
  items: ApiProject[];
  total: number;
}

function SearchIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true" className="shrink-0">
      <circle cx="7" cy="7" r="5" stroke="currentColor" strokeWidth="1.5" fill="none" />
      <path d="m11 11 3 3" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

export function ProjectsPage() {
  const router = useRouter();
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  const [list, setList] = useState<ListState | null>(null);
  const [summaries, setSummaries] = useState<Record<string, ProjectSummary>>({});
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  // Projects in the workspace, unfiltered: the header count stays put while searching.
  const [workspaceTotal, setWorkspaceTotal] = useState<number | null>(null);
  const [accounts, setAccounts] = useState<Partial<Record<WorkProvider, IntegrationAccount>>>({});
  const [panel, setPanel] = useState<PanelMode | null>(null);
  const searchRef = useRef<HTMLInputElement | null>(null);

  // `/projects?new=1` (the navbar's "New project") opens the create panel; drop the flag so a reload doesn't reopen it.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get('new') !== '1') return;
    setPanel({ kind: 'create' });
    params.delete('new');
    const rest = params.toString();
    window.history.replaceState(window.history.state, '', `${window.location.pathname}${rest ? `?${rest}` : ''}`);
  }, []);

  useEffect(() => {
    let cancelled = false;
    listIntegrationAccounts()
      .then((all) => {
        if (cancelled) return;
        const byProvider: Partial<Record<WorkProvider, IntegrationAccount>> = {};
        for (const account of all) if (isTracker(account.provider)) byProvider[account.provider] = account;
        setAccounts(byProvider);
      })
      .catch(() => {
        // No tracker choices or import link; creating a plain project still works.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const next = query.trim();
    if (next === search) return;
    const timer = setTimeout(() => {
      setSearch(next);
      setOffset(0);
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [query, search]);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    listProjectsPage(search, offset)
      .then(async (page) => {
        if (cancelled) return;
        if (page.items.length === 0 && page.total > 0 && offset > 0) {
          // The page emptied (its last project was deleted): step back.
          setOffset(Math.max(0, Math.floor((page.total - 1) / PAGE_SIZE) * PAGE_SIZE));
          return;
        }
        setList({ items: page.items, total: page.total });
        if (!search) setWorkspaceTotal(page.total);
        const byId = await getProjectSummaries(page.items.map((p) => p.id));
        if (!cancelled) setSummaries((prev) => ({ ...prev, ...byId }));
      })
      .catch((err) => {
        if (!cancelled) setError(getApiErrorMessage(err, 'Could not load projects.'));
      });
    return () => {
      cancelled = true;
    };
  }, [search, offset, reloadKey]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))) return;
      if (!searchRef.current) return;
      event.preventDefault();
      searchRef.current.focus();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  const reload = () => setReloadKey((k) => k + 1);

  const openProject = (project: ApiProject) => {
    markProjectViewed(project.id);
    let id = project.id;
    try {
      id = encryptProjectId(project.id);
    } catch {
      // Falls back to the plain id, which the project routes also accept.
    }
    router.push(`/projects/${id}/dashboard/`);
  };

  const removeProject = async (project: ApiProject) => {
    await deleteProject(project.id);
    setList((prev) => (prev ? { items: prev.items.filter((p) => p.id !== project.id), total: prev.total - 1 } : prev));
    reload();
  };

  const closePanel = useCallback(() => setPanel(null), []);

  const onSaved = () => {
    setPanel(null);
    if (panel?.kind === 'create') {
      setQuery('');
      setSearch('');
      setOffset(0);
    }
    reload();
  };

  const importFrom = TRACKER_ORDER.find((p) => accounts[p]);
  const isEmptyWorkspace = list !== null && list.total === 0 && search === '';
  const pageCount = list ? Math.max(1, Math.ceil(list.total / PAGE_SIZE)) : 1;
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;

  return (
    <div className="relative h-full overflow-hidden">
      <div className="mx-auto flex h-full w-full max-w-[1180px] flex-col px-4 pb-4 pt-8 text-zinc-700 antialiased sm:px-8 sm:pb-6 sm:pt-10 short:pt-6 short:pb-4 dark:text-zinc-300">
        {isEmptyWorkspace ? (
          <>
            <h1 className="text-[26px] font-medium tracking-tight text-zinc-900 dark:text-zinc-50">Projects</h1>
            <div className="mt-24 flex flex-col items-center text-center short:mt-16">
              <h2 className="text-lg font-medium text-zinc-900 dark:text-zinc-100">Start your first project</h2>
              <p className="mt-2 max-w-sm text-sm text-zinc-500">
                A project holds one product&apos;s feedback, its analyses and the work items they produce.
              </p>
              <div className="mt-7 flex flex-wrap items-center justify-center gap-5">
                <button type="button" onClick={() => setPanel({ kind: 'create' })} className={cn(primaryButton, 'h-10 px-5')}>
                  New project
                </button>
                {importFrom && (
                  <button
                    type="button"
                    onClick={() => setPanel({ kind: 'create', provider: importFrom })}
                    className="flex items-center gap-2 text-sm text-zinc-600 transition hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element -- static brand SVG */}
                    <img src={TRACKERS[importFrom].logo} alt="" className={cn('h-3.5 w-3.5', TRACKERS[importFrom].logoClass)} />
                    Import from {TRACKERS[importFrom].name}
                  </button>
                )}
              </div>
            </div>
          </>
        ) : (
          <>
            <header className="flex shrink-0 flex-wrap items-end gap-3 sm:gap-4">
              <h1 className="text-[26px] font-medium tracking-tight text-zinc-900 dark:text-zinc-50">
                Projects{' '}
                {workspaceTotal !== null && (
                  <span className="ml-1 font-mono text-base tabular-nums text-zinc-400 dark:text-zinc-600">{workspaceTotal}</span>
                )}
              </h1>
              <div className="flex-1" />
              <button type="button" onClick={() => setPanel({ kind: 'create' })} className={cn(primaryButton, 'h-9 px-4 sm:order-last')}>
                New project
              </button>
              <label className="flex h-9 w-full items-center gap-2 rounded-lg border border-zinc-200 bg-white px-3 text-sm text-zinc-400 transition focus-within:border-zinc-300 focus-within:shadow-[0_0_0_3px_rgba(249,115,22,.15)] sm:w-64 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-500 dark:focus-within:border-zinc-700">
                <SearchIcon />
                <input
                  ref={searchRef}
                  type="search"
                  aria-label="Search projects"
                  placeholder="Search projects"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  className="h-full min-w-0 flex-1 bg-transparent text-zinc-800 placeholder-zinc-400 outline-none [&::-webkit-search-cancel-button]:hidden dark:text-zinc-100 dark:placeholder-zinc-500"
                />
                <kbd className="hidden rounded border border-zinc-200 px-1.5 font-mono text-[11px] text-zinc-400 sm:inline dark:border-zinc-800 dark:text-zinc-600">
                  /
                </kbd>
              </label>
            </header>

            {error ? (
              <div className="mt-8 flex flex-col items-center gap-3 py-16 text-center text-sm text-zinc-500">
                <p role="alert">{error}</p>
                <button type="button" onClick={reload} className="text-zinc-700 underline-offset-4 hover:underline dark:text-zinc-300">
                  Try again
                </button>
              </div>
            ) : list && list.total === 0 ? (
              <p className="mt-16 text-center text-sm text-zinc-500">No projects match “{search}”</p>
            ) : (
              <>
                <div className="mt-8 flex min-h-0 flex-col overflow-hidden rounded-2xl bg-white ring-1 ring-zinc-200 short:mt-5 dark:bg-transparent dark:ring-zinc-800">
                  <div
                    className={cn(
                      ROW_GRID,
                      'shrink-0 border-b border-zinc-200 bg-zinc-50 px-4 py-2.5 text-xs text-zinc-500 sm:px-5 dark:border-zinc-800 dark:bg-[#0e0e0e]',
                    )}
                  >
                    <div>Project</div>
                    <div className="hidden md:block">Tracker</div>
                    <div>Sentiment</div>
                    <div className="hidden text-right md:block">Comments</div>
                    <div className="hidden text-right md:block">Analysed</div>
                    <div />
                  </div>
                  <div className="min-h-0 overflow-y-auto">
                    {list
                      ? list.items.map((project, i) => (
                          <ProjectRow
                            key={project.id}
                            project={project}
                            summary={summaries[project.id]}
                            first={i === 0}
                            onOpen={() => openProject(project)}
                            onEdit={() => setPanel({ kind: 'edit', project })}
                            onDelete={() => removeProject(project)}
                          />
                        ))
                      : Array.from({ length: 4 }, (_, i) => (
                          <div
                            key={i}
                            className={cn(ROW_GRID, 'px-4 py-4 sm:px-5', i > 0 && 'border-t border-zinc-200/80 dark:border-zinc-800/70')}
                          >
                            <div className="h-3 w-40 animate-pulse rounded bg-zinc-100 dark:bg-zinc-800/70" />
                          </div>
                        ))}
                  </div>
                </div>

                {list && list.total > 0 && (
                  <nav
                    aria-label="Pagination"
                    className="mt-3 flex shrink-0 items-center justify-between gap-3 text-xs text-zinc-500"
                  >
                    <span className="font-mono tabular-nums">
                      {offset + 1}–{offset + list.items.length} of {list.total}
                    </span>
                    {pageCount > 1 && (
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          disabled={offset === 0}
                          onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                          className="h-8 rounded-md px-2.5 text-zinc-600 transition hover:bg-zinc-100 disabled:opacity-40 disabled:hover:bg-transparent dark:text-zinc-400 dark:hover:bg-zinc-900"
                        >
                          Previous
                        </button>
                        {pageCount <= MAX_PAGE_BUTTONS &&
                          Array.from({ length: pageCount }, (_, i) => i + 1).map((n) => (
                            <button
                              key={n}
                              type="button"
                              aria-label={`Page ${n}`}
                              aria-current={n === currentPage ? 'page' : undefined}
                              onClick={() => setOffset((n - 1) * PAGE_SIZE)}
                              className={cn(
                                'hidden h-8 min-w-8 rounded-md px-2 font-mono tabular-nums transition sm:block',
                                n === currentPage
                                  ? 'bg-zinc-100 text-zinc-900 dark:bg-zinc-800 dark:text-zinc-100'
                                  : 'text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-900',
                              )}
                            >
                              {n}
                            </button>
                          ))}
                        <button
                          type="button"
                          disabled={offset + PAGE_SIZE >= list.total}
                          onClick={() => setOffset(offset + PAGE_SIZE)}
                          className="h-8 rounded-md px-2.5 text-zinc-600 transition hover:bg-zinc-100 disabled:opacity-40 disabled:hover:bg-transparent dark:text-zinc-400 dark:hover:bg-zinc-900"
                        >
                          Next
                        </button>
                      </div>
                    )}
                  </nav>
                )}
              </>
            )}
          </>
        )}
      </div>

      <AnimatePresence>
        {panel && (
          <ProjectPanel
            key={panel.kind === 'edit' ? `edit-${panel.project.id}` : `create-${panel.provider ?? 'none'}`}
            mode={panel}
            accounts={accounts}
            onClose={closePanel}
            onSaved={onSaved}
          />
        )}
      </AnimatePresence>
    </div>
  );
}
