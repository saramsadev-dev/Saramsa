'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Check } from 'lucide-react';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { cn } from '@/components/ui/utils';
import { getProject, listRecentProjects } from '@/components/projects/projectsApi';
import { TRACKERS, isTracker } from '@/components/projects/trackers';
import { projectHref } from '@/lib/projectRoutes';
import { markProjectViewed } from '@/store/features/projects/projectsSlice';
import type { ApiProject } from '@/types/api';
import { Chevron } from './chevron';
import { crumbButton, menuDivider, menuItem, menuLabel, menuPanel } from './menu';

function TrackerMark({ project }: { project: ApiProject }) {
  const provider = project.externalLinks[0]?.provider;
  if (provider && isTracker(provider)) {
    const tracker = TRACKERS[provider];
    return <img src={tracker.logo} alt="" className={cn('h-3.5 w-3.5 shrink-0', tracker.logoClass)} />;
  }
  // No linked tool: the project's initial, styled like the workspace switcher's mark.
  return (
    <span
      aria-hidden="true"
      className="grid h-3.5 w-3.5 shrink-0 place-items-center rounded-[3px] bg-zinc-200 text-[9px] font-semibold leading-none text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200"
    >
      {project.name.trim().charAt(0).toUpperCase()}
    </span>
  );
}

export function ProjectSwitcher({ projectId }: { projectId: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [recent, setRecent] = useState<ApiProject[]>([]);
  const [current, setCurrent] = useState<ApiProject | null>(null);
  /** The project could not be loaded (deleted, no access, or a bad link). */
  const [missing, setMissing] = useState(false);
  const anchorRef = useRef<HTMLButtonElement | null>(null);
  const close = useCallback(() => setOpen(false), []);

  useEffect(() => {
    let cancelled = false;
    setMissing(false);
    listRecentProjects(8)
      .then(async (items) => {
        if (cancelled) return;
        setRecent(items);
        const found = items.find((p) => p.id === projectId);
        if (found) {
          setCurrent(found);
          return;
        }
        try {
          const project = await getProject(projectId);
          if (!cancelled) setCurrent(project);
        } catch {
          if (!cancelled) setMissing(true);
        }
      })
      .catch(() => {
        if (!cancelled) setMissing(true);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const openProject = (project: ApiProject) => {
    setOpen(false);
    if (project.id === projectId) return;
    markProjectViewed(project.id);
    router.push(projectHref(project.id));
  };

  const go = (href: string) => {
    setOpen(false);
    router.push(href);
  };

  return (
    <>
      <button
        ref={anchorRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Project: ${current?.name ?? (missing ? 'not found' : 'loading')}`}
        className={crumbButton}
      >
        {current && <TrackerMark project={current} />}
        <span className="min-w-0 max-w-[96px] truncate whitespace-nowrap sm:max-w-[220px]">{current?.name ?? (missing ? 'Project not found' : '…')}</span>
        <Chevron />
      </button>
      {open && (
        <FloatingPanel anchorRef={anchorRef} onClose={close} align="start" role="menu" aria-label="Projects" className={`${menuPanel} w-64`}>
          <div className={menuLabel}>Projects</div>
          <div className="max-h-72 overflow-y-auto">
            {recent.map((project) => {
              const isCurrent = project.id === projectId;
              return (
                <button
                  key={project.id}
                  type="button"
                  role="menuitem"
                  aria-current={isCurrent ? 'page' : undefined}
                  onClick={() => openProject(project)}
                  className={cn(menuItem, isCurrent && 'bg-zinc-100 dark:bg-zinc-800/70')}
                >
                  <TrackerMark project={project} />
                  <span className="truncate">{project.name}</span>
                  {isCurrent && <Check className="ml-auto h-3.5 w-3.5 shrink-0 text-zinc-500" aria-label="Current project" />}
                </button>
              );
            })}
          </div>
          <div className={menuDivider} />
          <button type="button" role="menuitem" onClick={() => go('/projects')} className={cn(menuItem, 'text-zinc-500 dark:text-zinc-400')}>
            All projects
          </button>
          <button type="button" role="menuitem" onClick={() => go('/projects?new=1')} className={cn(menuItem, 'text-zinc-500 dark:text-zinc-400')}>
            New project
          </button>
        </FloatingPanel>
      )}
    </>
  );
}
