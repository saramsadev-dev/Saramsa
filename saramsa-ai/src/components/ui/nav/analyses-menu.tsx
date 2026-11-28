'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { useVisiblePolling } from '@/lib/useVisiblePolling';
import {
  ANALYSIS_STARTED_EVENT,
  ago,
  elapsed,
  finishedNotice,
  notifyAnalysesFinished,
  getAnalysisActivity,
  runHref,
  type AnalysisActivity,
  type RunActivity,
} from '@/lib/analysisActivity';
import { runName } from '@/lib/runName';
import { menuDivider, menuPanel } from './menu';

const RUNNING_POLL_MS = 10_000;
const IDLE_POLL_MS = 5 * 60_000;

function Spinner() {
  return (
    <span
      aria-hidden="true"
      className="inline-block h-3 w-3 shrink-0 animate-spin rounded-full border-2 border-zinc-300 border-t-orange-500 dark:border-zinc-700 dark:border-t-orange-500"
    />
  );
}

const sectionLabel = 'px-2.5 pb-1.5 pt-2 text-[11px] font-medium uppercase tracking-wider text-zinc-500 dark:text-zinc-400';
const row =
  'flex items-start gap-2.5 rounded-lg px-2.5 py-2.5 outline-none transition hover:bg-zinc-100 focus-visible:bg-zinc-100 dark:hover:bg-zinc-800 dark:focus-visible:bg-zinc-800';
const rowList = 'divide-y divide-zinc-200 dark:divide-zinc-700';

function RunningRow({ run, now, onOpen }: { run: RunActivity; now: number; onOpen: () => void }) {
  return (
    <Link href={runHref(run)} role="menuitem" onClick={onOpen} className={row}>
      <span className="mt-1">
        <Spinner />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium text-zinc-950 dark:text-zinc-50">{run.projectName}</span>
        <span className="mt-0.5 block truncate text-xs text-zinc-600 dark:text-zinc-400">
          {runName(run.name, run.displayNumber)} · {elapsed(run.startedAt, now)}
        </span>
        <span className="mt-2 block h-0.5 overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800">
          <span className="block h-full w-[35%] animate-[analyses-progress_1.4s_ease-in-out_infinite] bg-orange-500" />
        </span>
      </span>
    </Link>
  );
}

function RecentRow({ run, now, onOpen }: { run: RunActivity; now: number; onOpen: () => void }) {
  let detail;
  if (run.status === 'failed') detail = <span className="text-red-600 dark:text-red-400">Stopped early</span>;
  else if (run.status === 'partial') detail = <>{runName(run.name, run.displayNumber)}, partly done</>;
  else if (run.status === 'cancelled') detail = <>{runName(run.name, run.displayNumber)}, cancelled</>;
  else detail = runName(run.name, run.displayNumber);
  return (
    <Link href={runHref(run)} role="menuitem" onClick={onOpen} className={row}>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium text-zinc-950 dark:text-zinc-50">{run.projectName}</span>
        <span className="mt-0.5 block truncate text-xs text-zinc-600 dark:text-zinc-400">{detail}</span>
      </span>
      <span className="shrink-0 pt-0.5 text-xs text-zinc-600 dark:text-zinc-400">{ago(run.completedAt ?? run.startedAt, now)}</span>
    </Link>
  );
}

/** Polls the workspace's analysis runs: fast while any runs, slowly otherwise. Toasts runs that finish. */
function useAnalysisActivity(enabled: boolean, workspaceId: string | null, openMenu: () => void) {
  const router = useRouter();
  const [activity, setActivity] = useState<AnalysisActivity | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const runningRef = useRef<Set<string> | null>(null);
  const requestRef = useRef(0);

  const refresh = useCallback(() => {
    const request = ++requestRef.current;
    getAnalysisActivity()
      .then((next) => {
        if (request !== requestRef.current) return;
        const previous = runningRef.current;
        runningRef.current = new Set(next.running.map((r) => r.runId));
        setActivity(next);
        setNow(Date.now());
        if (previous) {
          const stillRunning = runningRef.current;
          notifyAnalysesFinished(Array.from(previous).filter((id) => !stillRunning.has(id)));
        }
        // The first load only learns what is running; it never toasts.
        const notice = previous ? finishedNotice(previous, next) : null;
        if (!notice) return;
        const run = notice.run;
        toast(
          <span>
            {notice.text}
            {notice.project && (
              <>
                : <span className="font-medium">{notice.project}</span>
              </>
            )}
          </span>,
          {
            duration: 10_000,
            action: { label: 'View', onClick: () => (run ? router.push(runHref(run)) : openMenu()) },
          },
        );
      })
      .catch(() => {});
  }, [router, openMenu]);

  // A different workspace starts over: nothing it runs was "seen running" yet. (The first
  // load comes from the polling below.)
  const workspaceRef = useRef(workspaceId);
  useEffect(() => {
    if (workspaceRef.current === workspaceId) return;
    workspaceRef.current = workspaceId;
    runningRef.current = null;
    setActivity(null);
    if (enabled && workspaceId) refresh();
  }, [enabled, workspaceId, refresh]);

  useEffect(() => {
    if (!enabled) return;
    window.addEventListener('usage-updated', refresh);
    window.addEventListener(ANALYSIS_STARTED_EVENT, refresh);
    return () => {
      window.removeEventListener('usage-updated', refresh);
      window.removeEventListener(ANALYSIS_STARTED_EVENT, refresh);
    };
  }, [enabled, refresh]);

  const running = (activity?.running.length ?? 0) > 0;
  useVisiblePolling(refresh, running ? RUNNING_POLL_MS : IDLE_POLL_MS, enabled && Boolean(workspaceId));

  return { activity, now };
}

export function AnalysesMenu({ enabled, workspaceId }: { enabled: boolean; workspaceId: string | null }) {
  const [open, setOpen] = useState(false);
  const anchorRef = useRef<HTMLButtonElement | null>(null);
  const close = useCallback(() => setOpen(false), []);
  const openMenu = useCallback(() => setOpen(true), []);
  const { activity, now } = useAnalysisActivity(enabled, workspaceId, openMenu);

  const running = activity?.running ?? [];
  const recent = activity?.recent ?? [];
  const busy = running.length > 0;
  const label = busy ? (running.length > 1 ? `Analysing ${running.length}` : 'Analysing') : 'Analyses';

  return (
    <>
      <button
        ref={anchorRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={label}
        className={
          busy
            ? 'flex h-7 shrink-0 items-center gap-2 rounded-md bg-orange-50 px-2 text-xs font-medium text-orange-700 ring-1 ring-orange-300 transition hover:bg-orange-100 aria-expanded:bg-orange-100 sm:px-2.5 dark:bg-orange-500/10 dark:text-orange-300 dark:ring-orange-500/40 dark:hover:bg-orange-500/20 dark:aria-expanded:bg-orange-500/20'
            : 'flex h-7 shrink-0 items-center rounded-md bg-zinc-100 px-2 text-xs font-medium text-zinc-700 ring-1 ring-zinc-300 transition hover:bg-zinc-200 hover:text-zinc-950 aria-expanded:bg-zinc-200 sm:px-2.5 dark:bg-zinc-900 dark:text-zinc-200 dark:ring-zinc-700 dark:hover:bg-zinc-800 dark:hover:text-zinc-50 dark:aria-expanded:bg-zinc-800'
        }
      >
        {busy && <Spinner />}
        <span className={busy ? 'hidden sm:inline' : undefined}>{label}</span>
      </button>
      {open && (
        <FloatingPanel
          anchorRef={anchorRef}
          onClose={close}
          role="menu"
          aria-label="Analyses"
          align="end"
          className={`${menuPanel} w-[340px] max-w-[calc(100vw-16px)]`}
        >
          {busy && (
            <>
              <div className={sectionLabel}>Running</div>
              <div className={rowList}>
                {running.map((run) => (
                  <RunningRow key={run.runId} run={run} now={now} onOpen={close} />
                ))}
              </div>
            </>
          )}
          {busy && recent.length > 0 && <div className={`${menuDivider} mx-2`} />}
          {recent.length > 0 && (
            <>
              <div className={sectionLabel}>{busy ? 'Recent' : 'Recent analyses'}</div>
              <div className={rowList}>
                {recent.map((run) => (
                  <RecentRow key={run.runId} run={run} now={now} onOpen={close} />
                ))}
              </div>
            </>
          )}
          {!busy && recent.length === 0 && (
            <div className="px-2.5 py-3 text-sm text-zinc-500">{activity ? 'No analyses yet' : 'Loading…'}</div>
          )}
        </FloatingPanel>
      )}
    </>
  );
}
