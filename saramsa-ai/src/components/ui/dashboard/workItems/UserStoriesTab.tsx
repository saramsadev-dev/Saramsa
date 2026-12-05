'use client';

import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import type { AppDispatch, RootState } from '@/store/store';
import { getApiErrorMessage } from '@/lib/apiRequest';
import * as workItemsApi from '@/lib/workItemsApi';
import { getRelatedInsightsForWorkItem } from '@/lib/insightTraceability';
import { QUOTA_EXCEEDED } from '@/lib/quota';
import { getProviderLabel, type WorkProvider } from '@/lib/providers';
import { QuotaNotice } from '@/components/ui/QuotaNotice';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { TRACKERS, isTracker } from '@/components/projects/trackers';
import { generateUserStories, selectIsGeneratingWorkItems } from '@/store/features/analysis/analysisSlice';
import { fetchIntegrationAccounts } from '@/store/features/integrations/integrationsSlice';
import { removeWorkItems, upsertWorkItems } from '@/store/features/userStories/userStoriesSlice';
import type { ApiProject, DismissReason, UserStory, WorkItem, WorkItemUpdate } from '@/types/api';
import {
  AREAS_OPEN,
  REMOVE_REASONS,
  TOP_ROWS_SHOWN,
  bucketOf,
  commentCount,
  customerCountOf,
  customersLabel,
  groupByArea,
  humanizeKey,
  reasonLabel,
  splitBuckets,
  type Area,
  type Bucket,
} from './workItemBuckets';
import { WorkItemDetail, actionBtn, chip, kbd, shortDate } from './WorkItemDetail';
import { PriorityBadge } from './PriorityBadge';
import { TypeBadge } from './TypeBadge';
import { SendDialog, type SendOutcome, type SendTool } from './SendDialog';
import { LinkTrackerDialog } from './LinkTrackerDialog';
import { DeleteStoriesModal } from './DeleteStoriesModal';
import { ReviewQueueBar } from './ReviewQueueBar';
import { ModalShell, primaryBtn } from './ModalShell';
import { useStoryList, type QueueFilters, type StoryScope } from './useProjectWorkItems';

export interface UserStoriesTabProps {
  projectId: string;
  project: ApiProject;
  /** The selected analysis run; the default scope shows the stories generated from it. */
  analysisRunId: string | null;
  canEdit: boolean;
  /** featureKey → display name from the selected analysis (the project's feature list fills the rest). */
  featureNames: Record<string, string>;
  initialScope?: 'analysis' | 'all';
  /** Open this story when it is loaded (e.g. from Insights › "User stories from this feature"). */
  initialWorkItemId?: string | null;
}

/** The tool's brand colour for an external key such as WEB-142. */
const TOOL_KEY_COLOR: Record<string, string> = {
  jira: 'text-[#0c66e4] dark:text-[#4c9aff]',
  azure: 'text-[#0078d4] dark:text-[#3a96dd]',
  asana: 'text-[#e8384f] dark:text-[#f06a6a]',
  linear: 'text-[#5e6ad2] dark:text-[#8b93ff]',
};

const TABS: { key: Bucket; label: string }[] = [
  { key: 'todo', label: 'To send' },
  { key: 'sent', label: 'Sent' },
  { key: 'snoozed', label: 'Snoozed' },
  { key: 'removed', label: 'Removed' },
];

/** How the list is arranged: grouped by problem area, or one list by impact. */
type StoryView = 'area' | 'impact';
const VIEW_KEY = 'saramsa.userStories.view';
function readView(): StoryView {
  try {
    return window.localStorage.getItem(VIEW_KEY) === 'impact' ? 'impact' : 'area';
  } catch {
    return 'area';
  }
}

const SNOOZE_DAYS = [7, 14, 30];

type Toast = { id: number; message: string; undo?: () => void };

const toolDisplayName = (provider: string) =>
  isTracker(provider) ? TRACKERS[provider].name : getProviderLabel(provider as WorkProvider);

function Box({ state }: { state: 'on' | 'off' | 'mixed' }) {
  return (
    <span
      aria-hidden="true"
      className={`grid h-4 w-4 shrink-0 place-items-center rounded ${
        state === 'off' ? 'ring-1 ring-border dark:ring-zinc-600' : 'bg-saramsa-brand'
      }`}
    >
      {state === 'on' && (
        <svg width="10" height="10" viewBox="0 0 10 10">
          <path d="m2 5 2 2 4-4" stroke="#ffffff" strokeWidth="1.7" fill="none" />
        </svg>
      )}
      {state === 'mixed' && <span className="h-[1.5px] w-2 bg-white" />}
    </span>
  );
}

const isTyping = (target: EventTarget | null) => {
  const el = target as HTMLElement | null;
  return (
    !!el &&
    (el.isContentEditable ||
      ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) ||
      !!el.closest?.('[data-pick-menu]') ||
      !!el.closest?.('[data-modal]'))
  );
};

const Icon = {
  send: (
    <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
      <path d="M14.5 1.5 7 9M14.5 1.5l-4.5 13-3-5.5-5.5-3 13-4.5Z" stroke="currentColor" strokeWidth="1.3" fill="none" strokeLinejoin="round" />
    </svg>
  ),
  edit: (
    <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
      <path d="M11 2.5 13.5 5 6 12.5H3.5V10L11 2.5Z" stroke="currentColor" strokeWidth="1.3" fill="none" strokeLinejoin="round" />
    </svg>
  ),
  trash: (
    <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
      <path d="M2.5 4h11M6 4V2.5h4V4M4 4l.7 9.5h6.6L12 4" stroke="currentColor" strokeWidth="1.3" fill="none" strokeLinejoin="round" />
    </svg>
  ),
  chevron: (
    <svg width="8" height="8" viewBox="0 0 10 10" aria-hidden="true" className="opacity-60">
      <path d="m2 3.5 3 3 3-3" stroke="currentColor" strokeWidth="1.6" fill="none" />
    </svg>
  ),
  dots: (
    <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
      <circle cx="3" cy="8" r="1.3" fill="currentColor" />
      <circle cx="8" cy="8" r="1.3" fill="currentColor" />
      <circle cx="13" cy="8" r="1.3" fill="currentColor" />
    </svg>
  ),
};

const iconBtn =
  'grid h-7 w-7 shrink-0 place-items-center rounded-md text-muted-foreground transition hover:bg-secondary hover:text-foreground';
const menuClass = 'z-50 min-w-44 rounded-lg border border-border/60 bg-popover py-1 text-sm text-popover-foreground shadow-md';
const menuItemBase =
  'flex w-full items-center gap-2 px-3 py-1.5 text-left outline-none transition hover:bg-secondary/70 focus-visible:bg-secondary/70';
const menuItemClass = `${menuItemBase} text-foreground/85`;
const menuGroupClass = 'px-3 pt-2 pb-0.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase';
/** Bulk bar buttons: compact and quiet, so the bar reads as one strip. */
const bulkBase =
  'inline-flex h-7 shrink-0 items-center gap-1 rounded-md px-1.5 text-[13px] whitespace-nowrap transition hover:bg-secondary disabled:opacity-50';
const bulkBtn = `${bulkBase} text-foreground/85`;
/** Tertiary footer actions. */
const ghostBtn =
  'inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg px-2.5 text-sm text-muted-foreground transition hover:bg-secondary/70 hover:text-foreground disabled:opacity-50';

const SHORTCUTS: [string, string][] = [
  ['↑ ↓', 'Previous / next story'],
  ['Space', 'Tick the story'],
  ['X', 'Remove (then 1–4 for the reason)'],
  ['R', 'Rewrite with AI'],
  ['P', 'Push'],
  ['D', 'Delete'],
  ['Esc', 'Cancel'],
];

/** A small "Shortcuts" link with the review keys in a popover. */
function Shortcuts() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement | null>(null);
  const close = useCallback(() => setOpen(false), []);
  return (
    <>
      <button
        ref={ref}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="hidden shrink-0 px-1 text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline lg:inline pointer-coarse:hidden!"
      >
        Shortcuts
      </button>
      {open && (
        <FloatingPanel anchorRef={ref} onClose={close} role="dialog" aria-label="Keyboard shortcuts" className={`${menuClass} w-64 p-3`}>
          <ul className="space-y-1.5 text-xs">
            {SHORTCUTS.map(([keys, what]) => (
              <li key={keys} className="flex items-center gap-3">
                <span className={`${kbd} shrink-0`}>{keys}</span>
                <span className="text-muted-foreground">{what}</span>
              </li>
            ))}
          </ul>
        </FloatingPanel>
      )}
    </>
  );
}

/** A button with a small menu under it. */
function MenuButton({
  label,
  className,
  disabled,
  ariaLabel,
  align = 'end',
  children,
}: {
  label: React.ReactNode;
  className: string;
  disabled?: boolean;
  ariaLabel?: string;
  align?: 'start' | 'end';
  children: (close: () => void) => React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement | null>(null);
  const close = useCallback(() => setOpen(false), []);
  return (
    <>
      <button
        ref={ref}
        type="button"
        disabled={disabled}
        aria-label={ariaLabel}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={className}
      >
        {label}
      </button>
      {open && (
        <FloatingPanel anchorRef={ref} onClose={close} align={align} role="menu" aria-label={ariaLabel} className={menuClass}>
          <div data-pick-menu>{children(close)}</div>
        </FloatingPanel>
      )}
    </>
  );
}

export function UserStoriesTab({
  projectId,
  project,
  analysisRunId,
  canEdit,
  featureNames,
  initialScope,
  initialWorkItemId,
}: UserStoriesTabProps) {
  const dispatch = useDispatch<AppDispatch>();
  const isGenerating = useSelector((state: RootState) => selectIsGeneratingWorkItems(state));
  const runData = useSelector((state: RootState) => state.analysis?.analysisData ?? null);
  const sliceIds = useSelector((state: RootState) => state.userStories?.workItems ?? []);

  // ── project & tool ────────────────────────────────────────────────────
  const [projectState, setProjectState] = useState(project);
  useEffect(() => setProjectState(project), [project]);
  const link = projectState.externalLinks?.find((l) => isTracker(l.provider)) ?? null;
  const tool: SendTool | null = link ? { provider: link.provider, name: toolDisplayName(link.provider), key: link.externalKey || null } : null;
  const keyColor = TOOL_KEY_COLOR[tool?.provider ?? ''] ?? TOOL_KEY_COLOR.jira;

  // ── scope & list ──────────────────────────────────────────────────────
  const [scope, setScope] = useState<StoryScope>(initialScope ?? (analysisRunId ? 'analysis' : 'all'));
  /** Set once the scope comes from the URL (`?scope=`) or the user; until then it follows the analysis. */
  const scopeChosenRef = useRef(!!initialScope);
  // On a deep link or reload the analysis is often not known yet at mount, so the tab starts on
  // "All analyses"; once the analysis arrives, show its stories (and Regenerate) unless the URL
  // asked for all analyses.
  useEffect(() => {
    if (analysisRunId && !scopeChosenRef.current) setScope('analysis');
  }, [analysisRunId]);
  const [filters, setFilters] = useState<QueueFilters>({});
  const list = useStoryList({ projectId, scope, analysisRunId, filters: scope === 'all' ? filters : undefined, isGenerating });
  const { items, merge: mergeList, drop: dropList } = list;

  // Features: the project's active list, plus the names the selected analysis knows.
  const [taxonomy, setTaxonomy] = useState<{ key: string; name: string }[]>([]);
  useEffect(() => {
    let active = true;
    workItemsApi
      .getFeatureTaxonomy(projectId)
      .then((t) => active && setTaxonomy((t?.features ?? []).map((f) => ({ key: f.key, name: f.name }))))
      .catch(() => active && setTaxonomy([]));
    return () => {
      active = false;
    };
  }, [projectId]);
  const features = useMemo(() => {
    const byKey = new Map(taxonomy.map((f) => [f.key, f.name]));
    for (const [key, name] of Object.entries(featureNames)) if (!byKey.has(key)) byKey.set(key, name);
    return Array.from(byKey, ([key, name]) => ({ key, name })).sort((a, b) => a.name.localeCompare(b.name));
  }, [taxonomy, featureNames]);
  const featureOf = useCallback(
    (item: WorkItem) =>
      (item.featureKey && (featureNames[item.featureKey] || features.find((f) => f.key === item.featureKey)?.name)) ||
      (item.featureKey ? item.tags?.[0] : '') ||
      item.category ||
      '',
    [featureNames, features],
  );

  // ── generation state of the selected analysis ─────────────────────────
  const [runStories, setRunStories] = useState<UserStory[] | null>(null);
  const [serverGenerating, setServerGenerating] = useState(false);
  const [quotaHit, setQuotaHit] = useState<{ quotaKind?: string } | null>(null);
  const [confirmRegenerate, setConfirmRegenerate] = useState(false);
  const loadRunStories = useCallback(async () => {
    if (!analysisRunId) {
      setRunStories(null);
      return;
    }
    try {
      const page = await workItemsApi.listUserStories(projectId, { analysisRunId, limit: 20 });
      setRunStories(page.items);
    } catch {
      setRunStories(null);
    }
  }, [projectId, analysisRunId]);
  useEffect(() => {
    void loadRunStories();
  }, [loadRunStories, isGenerating]);

  // A generation running on the server that this page didn't start (another tab, a refresh): wait for it.
  const liveStory = runStories?.find((s) => s.status === 'queued' || s.status === 'running') ?? null;
  useEffect(() => {
    if (!liveStory || isGenerating) return;
    const controller = new AbortController();
    setServerGenerating(true);
    workItemsApi
      .waitForUserStory(projectId, liveStory.id, { signal: controller.signal })
      .catch(() => undefined)
      .finally(() => {
        if (controller.signal.aborted) return;
        setServerGenerating(false);
        void loadRunStories();
        void list.reload();
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [liveStory?.id, isGenerating, projectId]);

  const generating = isGenerating || serverGenerating;
  const hasCompletedGeneration = !!runStories?.some((s) => s.status === 'completed');
  const runFinished =
    !runData || runData.id !== analysisRunId || !runData.status || runData.status === 'completed' || runData.status === 'partial';
  const canGenerate = canEdit && !!analysisRunId && runFinished && !generating;

  const generate = async () => {
    if (!analysisRunId) return;
    setConfirmRegenerate(false);
    // Generating again for an analysis that already has stories must say so: the API answers 409 otherwise.
    const action = await dispatch(generateUserStories({ projectId, analysisRunId, regenerate: hasCompletedGeneration }));
    if (generateUserStories.fulfilled.match(action)) {
      setQuotaHit(null);
      if (typeof window !== 'undefined') window.dispatchEvent(new Event('usage-updated'));
      void loadRunStories();
      return;
    }
    if (action.meta.apiCode === QUOTA_EXCEEDED) {
      setQuotaHit({ quotaKind: action.meta.quotaKind });
      return;
    }
    showToast(action.payload ?? getApiErrorMessage(action.error, 'User story generation failed.'));
  };

  // ── selection & UI state ──────────────────────────────────────────────
  const [filter, setFilter] = useState<Bucket>('todo');
  const [selectedId, setSelectedId] = useState<string | null>(initialWorkItemId ?? null);
  const [ticked, setTicked] = useState<Set<string>>(() => new Set());
  /** Edited by a person in this session (the API has no "edited" flag, so "AI draft" is per session). */
  const [edited, setEdited] = useState<Set<string>>(() => new Set());
  const [removing, setRemoving] = useState(false);
  const [rewriteFor, setRewriteFor] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<Toast | null>(null);
  const [send, setSend] = useState<WorkItem[] | null>(null);
  /** Linking a tool in place; the stories to send once it is linked. */
  const [linkThenSend, setLinkThenSend] = useState<WorkItem[] | null>(null);
  const [deleting, setDeleting] = useState<WorkItem[] | null>(null);
  const [statsKey, setStatsKey] = useState(0);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  /** Lists showing every row, not only the top TOP_ROWS_SHOWN by impact. */
  const [expanded, setExpanded] = useState<Partial<Record<Bucket, boolean>>>({});
  const moreRegionId = useId();
  const moreBtnRef = useRef<HTMLButtonElement | null>(null);
  const focusTitle = useRef(false);
  const pendingOpen = useRef<string | null>(initialWorkItemId ?? null);

  useEffect(() => () => {
    if (toastTimer.current) clearTimeout(toastTimer.current);
  }, []);

  const showToast = useCallback((message: string, undo?: () => void) => {
    if (toastTimer.current) clearTimeout(toastTimer.current);
    const id = Date.now();
    setToast({ id, message, undo });
    toastTimer.current = setTimeout(() => setToast((t) => (t?.id === id ? null : t)), 6000);
  }, []);

  const buckets = useMemo(() => splitBuckets(items), [items]);
  // By area (default): drafts grouped by the product feature they are about, the area most
  // customers report first. By impact: one list in impact order.
  const [view, setViewState] = useState<StoryView>('area');
  useEffect(() => setViewState(readView()), []); // after mount, so server and client render alike
  const setView = (next: StoryView) => {
    setViewState(next);
    try {
      window.localStorage.setItem(VIEW_KEY, next);
    } catch {
      /* private mode: the choice lasts this visit */
    }
  };
  const areaName = useCallback(
    (key: string) => featureNames[key] || features.find((f) => f.key === key)?.name || humanizeKey(key),
    [featureNames, features],
  );
  const areas = useMemo(
    () => (view === 'area' ? groupByArea(buckets[filter], areaName) : []),
    [view, buckets, filter, areaName],
  );
  /** Open areas and areas showing their single mentions, per list (`${filter}:${area}`). */
  const [openAreas, setOpenAreas] = useState<Record<string, boolean>>({});
  const [openSingles, setOpenSingles] = useState<Record<string, boolean>>({});
  const areaOpen = (area: Area, index: number) => openAreas[`${filter}:${area.key}`] ?? index < AREAS_OPEN;
  const singlesOpen = (area: Area) => !!openSingles[`${filter}:${area.key}`];
  // In area view the list (and ↑/↓) runs area by area.
  const visible = useMemo(
    () => (view === 'area' ? areas.flatMap((a) => a.items) : buckets[filter]),
    [view, areas, buckets, filter],
  );
  const selected = visible.find((i) => i.id === selectedId) ?? null;
  const tickable = filter !== 'sent' && canEdit;
  const tickedItems = visible.filter((i) => ticked.has(i.id));
  const allState: 'on' | 'off' | 'mixed' =
    tickedItems.length === 0 ? 'off' : tickedItems.length === visible.length ? 'on' : 'mixed';
  // The list shows its top rows by impact; the rest wait behind "Show N more" (still counted,
  // selectable with Select all, and reachable with ↓, which expands the list).
  const isExpanded = !!expanded[filter];
  const shownRows = visible.slice(0, TOP_ROWS_SHOWN);
  const collapsedRows = visible.slice(TOP_ROWS_SHOWN);
  const shownIds = new Set(
    view === 'area'
      ? areas.flatMap((a, i) => (!areaOpen(a, i) ? [] : singlesOpen(a) ? a.items : a.main)).map((x) => x.id)
      : (isExpanded ? visible : shownRows).map((x) => x.id),
  );
  const tickedNotShown = tickedItems.filter((i) => !shownIds.has(i.id)).length;
  const notShown = visible.length - shownIds.size;
  /** What a row in this list is called: sent stories are tickets, the rest are drafts. */
  const rowNoun = (n: number) => (filter === 'sent' ? (n === 1 ? 'user story' : 'user stories') : n === 1 ? 'draft' : 'drafts');

  /** Keep the Insights tab's copy of the run's stories in step (only items it already holds). */
  const syncSlice = useCallback(
    (updated: WorkItem[]) => {
      const held = new Set(sliceIds.map((w) => w.id));
      const mine = updated.filter((i) => held.has(i.id));
      if (mine.length) dispatch(upsertWorkItems(mine));
    },
    [dispatch, sliceIds],
  );
  const merge = useCallback(
    (updated: WorkItem[]) => {
      mergeList(updated);
      syncSlice(updated);
    },
    [mergeList, syncSlice],
  );
  const drop = useCallback(
    (ids: string[]) => {
      dropList(ids);
      dispatch(removeWorkItems(ids));
      setTicked((prev) => {
        const next = new Set(prev);
        ids.forEach((id) => next.delete(id));
        return next;
      });
    },
    [dispatch, dropList],
  );

  // Open the story asked for (deep link) once it has loaded, in whichever list it is.
  useEffect(() => {
    const id = pendingOpen.current;
    if (!id || list.loading) return;
    const item = items.find((i) => i.id === id);
    pendingOpen.current = null;
    if (!item) return;
    const bucket = bucketOf(item);
    if (bucket) setFilter(bucket);
    setSelectedId(id);
  }, [items, list.loading]);

  // Keep a selection inside the visible list.
  useEffect(() => {
    if (pendingOpen.current) return;
    if (!visible.some((i) => i.id === selectedId)) setSelectedId(visible[0]?.id ?? null);
  }, [visible, selectedId]);

  // Selecting a collapsed row (↓ past the top rows, a deep link, Fix) expands its list.
  // In area view, it opens the row's area (and its single mentions if the row is one).
  useEffect(() => {
    if (!selectedId) return;
    if (view === 'area') {
      const index = areas.findIndex((a) => a.items.some((i) => i.id === selectedId));
      const area = areas[index];
      if (!area) return;
      const key = `${filter}:${area.key}`;
      if (!areaOpen(area, index)) setOpenAreas((prev) => ({ ...prev, [key]: true }));
      if (!singlesOpen(area) && area.singles.some((i) => i.id === selectedId))
        setOpenSingles((prev) => ({ ...prev, [key]: true }));
      return;
    }
    if (expanded[filter]) return;
    if (visible.findIndex((i) => i.id === selectedId) >= TOP_ROWS_SHOWN) setExpanded((prev) => ({ ...prev, [filter]: true }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, filter, visible, view]);

  const toggleArea = (area: Area, index: number) => {
    const key = `${filter}:${area.key}`;
    // Closing the selected row's area keeps it open in the detail pane; ↑/↓ reopen areas as they go.
    setOpenAreas((prev) => ({ ...prev, [key]: !areaOpen(area, index) }));
  };
  const toggleSingles = (area: Area) => {
    const key = `${filter}:${area.key}`;
    setOpenSingles((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const toggleExpanded = () => {
    setExpanded((prev) => ({ ...prev, [filter]: !prev[filter] }));
    // Collapsing moves the button up the list: keep it (and the focus on it) in view.
    if (isExpanded) requestAnimationFrame(() => moreBtnRef.current?.scrollIntoView({ block: 'nearest' }));
  };

  useEffect(() => {
    listRef.current?.querySelector(`[data-wi="${selectedId}"]`)?.scrollIntoView({ block: 'nearest' });
    if (focusTitle.current) {
      focusTitle.current = false;
      requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Title"]')?.focus());
    }
  }, [selectedId]);

  const select = (id: string | null) => {
    setSelectedId(id);
    setRemoving(false);
    setRewriteFor(null);
  };

  const switchTab = (bucket: Bucket) => {
    setFilter(bucket);
    setTicked(new Set());
    select(buckets[bucket][0]?.id ?? null);
  };

  const switchScope = (next: StoryScope) => {
    if (next === scope) return;
    scopeChosenRef.current = true;
    setScope(next);
    setTicked(new Set());
    setExpanded({});
    setOpenAreas({});
    setOpenSingles({});
    setFilter('todo');
    setSelectedId(null);
  };

  const toggleTick = (id: string) =>
    setTicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const toggleAll = () => setTicked(allState === 'on' ? new Set() : new Set(visible.map((i) => i.id)));

  /** The story after `id` in the visible list (or before it), to select once `id` leaves the list. */
  const neighbourOf = (id: string) => {
    const index = visible.findIndex((i) => i.id === id);
    return visible[index + 1] ?? visible[index - 1] ?? null;
  };

  // ── actions ───────────────────────────────────────────────────────────
  const save = useCallback(
    async (id: string, fields: WorkItemUpdate) => {
      try {
        const saved = await workItemsApi.updateWorkItem(projectId, id, fields);
        merge([saved]);
        setEdited((prev) => new Set(prev).add(id));
        return true;
      } catch (err) {
        showToast(getApiErrorMessage(err, 'Could not save the change.'));
        return false;
      }
    },
    [projectId, merge, showToast],
  );

  /** Back to "To send" as pending, exactly as before it was removed or snoozed. */
  const putBack = useCallback(
    async (ids: string[]) => {
      try {
        const restored = await Promise.all(ids.map((id) => workItemsApi.reopenWorkItem(projectId, id)));
        merge(restored);
        setStatsKey((k) => k + 1);
        return true;
      } catch (err) {
        showToast(getApiErrorMessage(err, 'Could not put it back.'));
        return false;
      }
    },
    [projectId, merge, showToast],
  );

  const dismiss = async (targets: WorkItem[], reason: DismissReason) => {
    if (targets.length === 0 || busy) return;
    const label = reasonLabel(reason);
    const next = targets.length === 1 ? neighbourOf(targets[0].id) : null;
    setBusy(true);
    try {
      const done: WorkItem[] = [];
      for (const item of targets) done.push(await workItemsApi.dismissWorkItem(projectId, item.id, reason));
      merge(done);
      setTicked(new Set());
      setStatsKey((k) => k + 1);
      if (next) select(next.id);
      const ids = done.map((i) => i.id);
      showToast(targets.length === 1 ? `Removed: ${label}` : `Removed ${targets.length}: ${label}`, async () => {
        if (await putBack(ids)) {
          setFilter('todo');
          select(ids[0]);
        }
      });
    } catch (err) {
      showToast(getApiErrorMessage(err, 'Could not remove it.'));
      void list.reload();
    } finally {
      setBusy(false);
      setRemoving(false);
    }
  };

  const snooze = async (item: WorkItem, days: number) => {
    if (busy) return;
    const next = neighbourOf(item.id);
    setBusy(true);
    try {
      // A story has one review status: snoozing an approved story withdraws the approval (it counts
      // as snoozed, not approved, and comes back for review when the snooze ends). Undo restores it
      // exactly, approval included.
      const wasApproved = item.status === 'approved';
      merge([await workItemsApi.snoozeWorkItem(projectId, item.id, days)]);
      setStatsKey((k) => k + 1);
      select(next?.id ?? null);
      showToast(wasApproved ? `Snoozed for ${days} days; no longer approved` : `Snoozed for ${days} days`, async () => {
        let restored = false;
        if (wasApproved) {
          try {
            merge([await workItemsApi.approveWorkItem(projectId, item.id)]);
            setStatsKey((k) => k + 1);
            restored = true;
          } catch (err) {
            showToast(getApiErrorMessage(err, 'Could not put it back.'));
          }
        } else {
          restored = await putBack([item.id]);
        }
        if (restored) {
          setFilter('todo');
          select(item.id);
        }
      });
    } catch (err) {
      showToast(getApiErrorMessage(err, 'Could not snooze it.'));
    } finally {
      setBusy(false);
    }
  };

  const approve = async (targets: WorkItem[]) => {
    const ids = targets.filter((i) => i.status !== 'approved').map((i) => i.id);
    if (ids.length === 0 || busy) return;
    setBusy(true);
    try {
      if (ids.length === 1) merge([await workItemsApi.approveWorkItem(projectId, ids[0])]);
      else {
        for (let i = 0; i < ids.length; i += 200) {
          const res = await workItemsApi.bulkApproveWorkItems(projectId, ids.slice(i, i + 200));
          merge(res.items);
        }
      }
      setStatsKey((k) => k + 1);
      showToast(ids.length === 1 ? 'Approved' : `Approved ${ids.length}`);
    } catch (err) {
      showToast(getApiErrorMessage(err, 'Could not approve.'));
    } finally {
      setBusy(false);
    }
  };

  const restoreSelected = async () => {
    const item = selected;
    if (!item || busy) return;
    const next = neighbourOf(item.id);
    setBusy(true);
    if (await putBack([item.id])) {
      select(next?.id ?? null);
      showToast('Put back in To send');
    }
    setBusy(false);
  };

  const confirmDelete = async () => {
    const targets = deleting ?? [];
    const ids = targets.map((i) => i.id);
    const next = targets.length === 1 ? neighbourOf(ids[0]) : null;
    if (ids.length === 1) await workItemsApi.deleteWorkItem(projectId, ids[0]);
    else {
      for (let i = 0; i < ids.length; i += 500) await workItemsApi.bulkDeleteWorkItems(projectId, ids.slice(i, i + 500));
    }
    drop(ids);
    setDeleting(null);
    setStatsKey((k) => k + 1);
    if (next) select(next.id);
    showToast(ids.length === 1 ? 'Deleted' : `Deleted ${ids.length} user stories`);
  };

  const mergeInto = async (targetId: string) => {
    const sources = tickedItems.filter((i) => i.id !== targetId);
    let target: WorkItem | null = null;
    for (const source of sources) target = await workItemsApi.mergeWorkItems(projectId, source.id, targetId);
    if (target) merge([target]);
    drop(sources.map((s) => s.id));
    setStatsKey((k) => k + 1);
    select(targetId);
    showToast(`Merged ${sources.length} into one`);
  };

  /** Push: link a tool first when there is none, then the send dialog. */
  const startPush = (targets: WorkItem[]) => {
    const pushable = targets.filter((i) => i.pushStatus !== 'pushed' && i.status !== 'dismissed' && i.status !== 'merged');
    if (!tool) {
      dispatch(fetchIntegrationAccounts());
      setLinkThenSend(pushable);
      return;
    }
    if (pushable.length) setSend(pushable);
  };

  const onLinked = (p: ApiProject) => {
    setProjectState(p);
    const pending = linkThenSend ?? [];
    setLinkThenSend(null);
    const linked = p.externalLinks?.find((l) => isTracker(l.provider));
    if (!linked) return;
    if (pending.length) setSend(pending);
    else showToast(`Linked to ${toolDisplayName(linked.provider)}. Tick stories to push them.`);
  };

  const onSendClosed = (outcome: SendOutcome | null) => {
    setSend(null);
    if (!outcome) return;
    const sentIds = new Set(outcome.created.map((i) => i.id));
    setTicked((prev) => new Set(Array.from(prev).filter((id) => !sentIds.has(id))));
    setStatsKey((k) => k + 1);
    if (outcome.created.length > 0) {
      setFilter('sent');
      select(outcome.created[0].id);
    }
  };

  const fix = (id: string) => {
    setSend(null);
    const item = items.find((i) => i.id === id);
    const bucket = item ? bucketOf(item) : null;
    if (bucket) setFilter(bucket);
    focusTitle.current = true;
    select(id);
  };

  const edit = (id: string) => {
    focusTitle.current = true;
    select(id);
    if (id === selectedId) {
      requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Title"]')?.focus());
    }
  };

  // ── keyboard: ↑/↓ move, X remove, R rewrite, Space tick, 1–4 reason, D delete, P push, Esc cancel ──
  const dialogOpen = !!send || !!linkThenSend || !!deleting || confirmRegenerate;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (dialogOpen) return;
      if (isTyping(e.target)) {
        if (e.key === 'Escape') (e.target as HTMLElement).blur();
        return;
      }
      if (e.key === 'Escape') {
        setRemoving(false);
        setRewriteFor(null);
        return;
      }
      const index = visible.findIndex((i) => i.id === selectedId);
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        const next = visible[index + (e.key === 'ArrowDown' ? 1 : -1)];
        if (next) select(next.id);
        e.preventDefault();
        return;
      }
      if (!canEdit || !selected) return;
      const key = e.key.toLowerCase();
      if (key === 'd') {
        e.preventDefault();
        setDeleting([selected]);
        return;
      }
      if (filter !== 'todo') {
        if (e.key === ' ' && tickable) {
          e.preventDefault();
          toggleTick(selected.id);
        }
        return;
      }
      if (removing && ['1', '2', '3', '4'].includes(key)) {
        e.preventDefault();
        const option = REMOVE_REASONS[Number(key) - 1];
        if (option) void dismiss([selected], option.reason);
      } else if (key === 'x') {
        setRewriteFor(null);
        setRemoving(true);
      } else if (key === 'r') {
        e.preventDefault();
        setRemoving(false);
        setRewriteFor(selected.id);
      } else if (key === 'p') {
        e.preventDefault();
        startPush([selected]);
      } else if (e.key === ' ') {
        e.preventDefault();
        toggleTick(selected.id);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  // ── derived view bits ─────────────────────────────────────────────────
  const insights = useMemo(
    () => (runData && runData.id === analysisRunId ? (runData.insights ?? []) : []),
    [runData, analysisRunId],
  );
  const insightsFor = (item: WorkItem) =>
    getRelatedInsightsForWorkItem(
      insights,
      { id: item.id, title: item.title, description: item.description, tags: item.tags, featureArea: featureOf(item), type: item.type },
      2,
    )
      .filter((m) => m.score >= 2)
      .map((m) => m.item);

  const externalKey = (item: WorkItem) => item.external?.key || item.external?.id || 'Sent';
  const sentToolName = (item: WorkItem) => (item.external?.provider ? toolDisplayName(item.external.provider) : (tool?.name ?? 'your tool'));
  const pushableTicked = filter === 'todo' ? tickedItems.filter((i) => i.pushStatus !== 'pushed') : [];
  const counts = { draft: buckets.todo.length, sent: buckets.sent.length, removed: buckets.removed.length, snoozed: buckets.snoozed.length };
  const empty = !list.loading && items.length === 0;
  const returnTo = typeof window !== 'undefined' ? `${window.location.pathname}${window.location.search}` : undefined;

  const renderRow = (item: WorkItem) => {
    const on = item.id === selectedId;
    const isTicked = ticked.has(item.id);
    const feature = featureOf(item);
    return (
      <div
        key={item.id}
        data-wi={item.id}
        role="option"
        aria-selected={on}
        onClick={() => select(item.id)}
        className={`group relative flex cursor-pointer items-start gap-3 border-b border-l-2 border-b-border/40 py-3 pr-4 pl-[14px] transition-colors ${
          on ? 'border-l-saramsa-brand bg-saramsa-brand/5' : 'border-l-transparent hover:bg-secondary/40'
        }`}
      >
        {tickable && (
          <button
            type="button"
            role="checkbox"
            aria-checked={isTicked}
            aria-label={`Select ${item.title}`}
            onClick={(e) => {
              e.stopPropagation();
              toggleTick(item.id);
            }}
            className="mt-0.5 rounded focus-visible:ring-2 focus-visible:ring-saramsa-brand/50 focus-visible:outline-none"
          >
            <Box state={isTicked ? 'on' : 'off'} />
          </button>
        )}
        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
          <div className={`line-clamp-2 text-sm leading-snug ${on ? 'font-medium text-foreground' : 'text-foreground/85'}`}>
            {item.title}
          </div>
          <div className="flex items-center gap-1.5 text-xs">
            <PriorityBadge priority={item.priority} />
            <TypeBadge type={item.type} />
            <span
              className="shrink-0 whitespace-nowrap text-muted-foreground tabular-nums"
              title="Distinct customer comments behind this story"
              data-customers
            >
              {customersLabel(customerCountOf(item))}
            </span>
            {feature && view !== 'area' && (
              <>
                <span aria-hidden="true" className="text-muted-foreground/60">
                  ·
                </span>
                <span className="truncate text-muted-foreground">{feature}</span>
              </>
            )}
            {filter === 'todo' && item.pushStatus === 'failed' ? (
              <span className="ml-auto shrink-0 text-destructive" title={item.pushError ?? undefined}>
                Send failed
              </span>
            ) : filter === 'todo' && item.status === 'approved' ? (
              <span className="ml-auto shrink-0 font-medium text-saramsa-brand">Approved</span>
            ) : null}
            {filter === 'sent' && <span className={`ml-auto shrink-0 font-mono ${keyColor}`}>{externalKey(item)}</span>}
            {filter === 'snoozed' && (
              <span className="ml-auto shrink-0 text-muted-foreground">until {shortDate(item.snoozedUntil)}</span>
            )}
            {filter === 'removed' && (
              <span className="ml-auto shrink-0 text-muted-foreground">{reasonLabel(item.dismissReason)}</span>
            )}
          </div>
        </div>
        {canEdit && (
          <div
            className="absolute top-2 right-2 hidden items-center gap-0.5 rounded-md bg-popover/95 p-0.5 shadow-sm ring-1 ring-border/60 group-focus-within:flex group-hover:flex"
            data-row-actions
          >
            {filter === 'todo' && (
              <button
                type="button"
                aria-label={`Push ${item.title}`}
                title={tool ? `Push to ${tool.name} (P)` : 'Push (link a work item tool first)'}
                onClick={(e) => {
                  e.stopPropagation();
                  startPush([item]);
                }}
                className={iconBtn}
              >
                {Icon.send}
              </button>
            )}
            {filter !== 'sent' && filter !== 'removed' && (
              <button
                type="button"
                aria-label={`Edit ${item.title}`}
                title="Edit"
                onClick={(e) => {
                  e.stopPropagation();
                  edit(item.id);
                }}
                className={iconBtn}
              >
                {Icon.edit}
              </button>
            )}
            <button
              type="button"
              aria-label={`Delete ${item.title}`}
              title="Delete (D)"
              onClick={(e) => {
                e.stopPropagation();
                setDeleting([item]);
              }}
              className={`${iconBtn} hover:text-destructive`}
            >
              {Icon.trash}
            </button>
          </div>
        )}
      </div>
    );
};

  const pushLabel = !tool ? 'Configure & Push' : `Push to ${tool.name}`;
  const scopeLabel = scope === 'analysis' ? 'This analysis' : 'All analyses';

  return (
    <div className="relative flex min-h-0 flex-1 flex-col" data-user-stories-tab>
      {/* ── toolbar: title and counts, scope, tool status, push, more ── */}
      <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-border/40 px-4 py-2.5 sm:px-6">
        <h2 className="text-base font-semibold whitespace-nowrap text-foreground">
          User stories
          <span className="ml-1.5 text-sm font-normal text-muted-foreground" data-story-counts>
            · {counts.draft} draft
            {counts.sent > 0 && ` · ${counts.sent} sent`}
            {counts.removed > 0 && ` · ${counts.removed} removed`}
            {counts.snoozed > 0 && ` · ${counts.snoozed} snoozed`}
          </span>
        </h2>
        <MenuButton
          label={
            <>
              {scopeLabel} {Icon.chevron}
            </>
          }
          ariaLabel={`Scope: ${scopeLabel}`}
          align="start"
          className="inline-flex h-7 items-center gap-1.5 rounded-md px-2 text-[13px] font-medium text-muted-foreground ring-1 ring-border/60 transition hover:bg-secondary/60 hover:text-foreground"
        >
          {(close) =>
            (
              [
                ['analysis', 'This analysis'],
                ['all', 'All analyses'],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="menuitemradio"
                aria-checked={scope === key}
                disabled={key === 'analysis' && !analysisRunId}
                onClick={() => {
                  close();
                  switchScope(key);
                }}
                className={`${menuItemClass} disabled:opacity-50`}
              >
                <span className={`w-3 text-saramsa-brand ${scope === key ? '' : 'invisible'}`} aria-hidden="true">
                  ✓
                </span>
                {label}
              </button>
            ))
          }
        </MenuButton>
        <div className="flex-1" />
        <span
          data-destination
          className="inline-flex h-7 max-w-full items-center gap-1 truncate rounded-full px-2.5 text-xs text-muted-foreground ring-1 ring-border/60"
          title={tool ? `Stories are pushed to ${tool.key ?? 'your project'} in ${tool.name}` : 'No work item tool is linked to this project'}
        >
          {tool ? (
            <>
              <span aria-hidden="true">→</span>
              <span className="sr-only">Pushes to</span>
              {tool.key ? <span className={`font-mono font-medium ${keyColor}`}>{tool.key}</span> : 'your project'} in {tool.name}
            </>
          ) : (
            <>
              No tool linked
              {canEdit && (
                <>
                  {' · '}
                  <button
                    type="button"
                    onClick={() => startPush([])}
                    aria-label="Link a work item tool"
                    className="font-medium text-foreground underline underline-offset-2 hover:text-saramsa-brand"
                  >
                    Link
                  </button>
                </>
              )}
            </>
          )}
        </span>
        {canEdit && filter === 'todo' && buckets.todo.length > 0 && (
          <button
            type="button"
            disabled={(!!tool && pushableTicked.length === 0) || busy}
            onClick={() => startPush(pushableTicked)}
            title={tool && pushableTicked.length === 0 ? 'Tick stories to push them, or push one from its detail' : undefined}
            className={`${primaryBtn} h-8`}
          >
            {Icon.send}
            {pushLabel}
          </button>
        )}
        {canEdit && scope === 'analysis' && analysisRunId && (
          <MenuButton label={Icon.dots} ariaLabel="More actions" className={iconBtn}>
            {(close) => (
              <button
                type="button"
                role="menuitem"
                disabled={!canGenerate}
                onClick={() => {
                  close();
                  setConfirmRegenerate(true);
                }}
                className={`${menuItemClass} disabled:opacity-50`}
              >
                Regenerate user stories…
              </button>
            )}
          </MenuButton>
        )}
      </header>

      {scope === 'analysis' && runStories?.filter((story) => story.status === 'completed' && Number(story.report?.cappedDropped) > 0).map((story) => (
        <p key={story.id} className="shrink-0 px-4 pt-3 text-sm text-muted-foreground sm:px-6" role="status">
          {story.title}: {Number(story.report.cappedDropped)} proposed {Number(story.report.cappedDropped) === 1 ? 'item was' : 'items were'} omitted by the generation limit.
        </p>
      ))}

      {scope === 'all' && (
        <ReviewQueueBar
          projectId={projectId}
          refreshKey={statsKey}
          filters={filters}
          onFiltersChange={(f) => {
            setFilters(f);
            setTicked(new Set());
          }}
          features={features}
          canEdit={canEdit}
          pendingCount={buckets.todo.filter((i) => i.status === 'pending').length}
          onApproveAll={() => approve(buckets.todo.filter((i) => i.status === 'pending'))}
          mergeSources={filter === 'todo' || filter === 'snoozed' ? tickedItems : []}
          mergeTargets={[...buckets.todo, ...buckets.snoozed]}
          onMerge={mergeInto}
        />
      )}

      {quotaHit && (
        <div className="shrink-0 px-4 pt-3 sm:px-6">
          <QuotaNotice what="User stories" quotaKind={quotaHit.quotaKind} onDismiss={() => setQuotaHit(null)} />
        </div>
      )}

      {/* ── master / detail ── */}
      <div className="relative flex min-h-0 flex-1 flex-col md:flex-row">
        <aside className="flex h-[45%] w-full shrink-0 flex-col border-b border-border/60 bg-card/40 md:h-auto md:w-[clamp(320px,30vw,420px)] md:border-r md:border-b-0">
          {/* Select all and the status tabs share one row. */}
          <div className="flex shrink-0 items-center gap-3 border-b border-border/60 px-4">
            {tickable && visible.length > 0 && (
              <button
                type="button"
                role="checkbox"
                aria-checked={allState === 'mixed' ? 'mixed' : allState === 'on'}
                aria-label={`Select all ${visible.length} ${rowNoun(visible.length)}`}
                title={
                  (allState === 'on' ? `Untick all ${visible.length}` : `Tick all ${visible.length}`) +
                  (notShown > 0 ? `, including ${notShown} not shown` : '')
                }
                onClick={toggleAll}
                className="shrink-0 rounded focus-visible:ring-2 focus-visible:ring-saramsa-brand/50 focus-visible:outline-none"
              >
                <Box state={allState} />
              </button>
            )}
            <div role="tablist" aria-label="User story lists" className="-mb-px flex min-w-0 flex-1 gap-4 overflow-x-auto text-[13px]">
              {TABS.map((t) => {
                const on = filter === t.key;
                return (
                  <button
                    key={t.key}
                    type="button"
                    role="tab"
                    aria-selected={on}
                    onClick={() => switchTab(t.key)}
                    className={`shrink-0 border-b-2 py-2.5 whitespace-nowrap transition ${
                      on
                        ? 'border-saramsa-brand font-medium text-foreground'
                        : 'border-transparent text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    {t.label}{' '}
                    <span className={`font-mono text-[11px] ${on ? 'text-saramsa-brand' : 'text-muted-foreground'}`}>
                      {buckets[t.key].length}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {visible.length > 0 && !list.loading && (
            <div className="flex shrink-0 items-center gap-2 border-b border-border/60 px-4 py-1.5 text-xs text-muted-foreground">
              <span className="min-w-0 flex-1 truncate" data-view-summary>
                {view === 'area'
                  ? `${areas.length} ${areas.length === 1 ? 'area' : 'areas'}, most customers first`
                  : 'Most urgent first'}
              </span>
              <div role="radiogroup" aria-label="Arrange user stories" className="flex shrink-0 rounded-md ring-1 ring-border/70">
                {(
                  [
                    ['area', 'By area'],
                    ['impact', 'By impact'],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    role="radio"
                    aria-checked={view === key}
                    onClick={() => setView(key)}
                    className={`px-2 py-0.5 first:rounded-l-md last:rounded-r-md focus-visible:ring-2 focus-visible:ring-saramsa-brand/50 focus-visible:outline-none ${
                      view === key ? 'bg-secondary font-medium text-foreground' : 'hover:text-foreground'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div ref={listRef} role="listbox" aria-label="User stories" className="min-h-0 flex-1 overflow-y-auto">
            {list.loading || (generating && items.length === 0) ? (
              <div className="space-y-px">
                {[0, 1, 2, 3, 4].map((i) => (
                  <div key={i} className="h-[68px] animate-pulse bg-secondary/40" />
                ))}
              </div>
            ) : visible.length === 0 ? (
              <div className="p-8 text-center text-sm text-muted-foreground">
                {filter === 'todo' ? (items.length ? 'Nothing left to send' : 'No user stories yet') : 'Nothing here'}
              </div>
            ) : view === 'area' ? (
              <>
                {areas.map((area, index) => {
                  const open = areaOpen(area, index);
                  const regionId = `${moreRegionId}-${area.key}`;
                  const rows = singlesOpen(area) ? area.items : area.main;
                  return (
                    <div key={area.key} role="group" aria-label={area.name} data-area={area.key}>
                      <button
                        type="button"
                        aria-expanded={open}
                        aria-controls={regionId}
                        onClick={() => toggleArea(area, index)}
                        className="sticky top-0 z-10 flex w-full items-center gap-2 border-b border-border/60 bg-card px-4 py-2 text-left text-[13px] hover:bg-secondary/40 focus-visible:ring-2 focus-visible:ring-saramsa-brand/50 focus-visible:outline-none focus-visible:ring-inset"
                        data-area-heading
                      >
                        <span aria-hidden="true" className={`text-muted-foreground transition-transform ${open ? 'rotate-90' : ''}`}>
                          ›
                        </span>
                        <span className="min-w-0 flex-1 truncate font-medium text-foreground">{area.name}</span>
                        <span className="shrink-0 text-xs whitespace-nowrap text-muted-foreground tabular-nums">
                          {customersLabel(area.customers)} · {area.items.length} {rowNoun(area.items.length)}
                        </span>
                      </button>
                      <div id={regionId} hidden={!open}>
                        {open && rows.map(renderRow)}
                        {open && area.singles.length > 0 && (
                          <div className="px-4 py-1.5">
                            <button
                              type="button"
                              aria-expanded={singlesOpen(area)}
                              onClick={() => toggleSingles(area)}
                              className="text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-saramsa-brand/50 focus-visible:outline-none"
                              data-singles-toggle
                            >
                              {singlesOpen(area)
                                ? 'Hide single mentions'
                                : area.main.length === 0
                                  ? `Show ${area.singles.length} single ${area.singles.length === 1 ? 'mention' : 'mentions'} (one customer each)`
                                  : `+ ${area.singles.length} single ${area.singles.length === 1 ? 'mention' : 'mentions'} (one customer each)`}
                            </button>
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
                {list.hasMore && (
                  <div className="p-3 text-center">
                    <button type="button" disabled={list.loadingMore} onClick={() => void list.loadMore()} className={`${actionBtn} h-8`}>
                      {list.loadingMore ? 'Loading…' : `Load more (${list.total - items.length} left)`}
                    </button>
                  </div>
                )}
              </>
            ) : (
              <>
                {shownRows.map(renderRow)}
                {collapsedRows.length > 0 && (
                  <>
                    <div id={moreRegionId} role="group" aria-label={`Lower-impact ${rowNoun(2)}`} hidden={!isExpanded}>
                      {isExpanded && collapsedRows.map(renderRow)}
                    </div>
                    <div className="p-3 text-center">
                      <button
                        ref={moreBtnRef}
                        type="button"
                        aria-expanded={isExpanded}
                        aria-controls={moreRegionId}
                        onClick={toggleExpanded}
                        className={`${actionBtn} h-8`}
                        data-show-more
                      >
                        {isExpanded
                          ? 'Show fewer'
                          : `Show ${collapsedRows.length} more lower-impact ${rowNoun(collapsedRows.length)}`}
                      </button>
                    </div>
                  </>
                )}
                {list.hasMore && (
                  <div className="p-3 text-center">
                    <button type="button" disabled={list.loadingMore} onClick={() => void list.loadMore()} className={`${actionBtn} h-8`}>
                      {list.loadingMore ? 'Loading…' : `Load more (${list.total - items.length} left)`}
                    </button>
                  </div>
                )}
              </>
            )}
          </div>

          {/* Bulk actions appear only while stories are ticked. */}
          {canEdit && tickedItems.length > 0 && (
            <div
              data-bulk-actions
              role="toolbar"
              aria-label="Selected user stories"
              className="flex shrink-0 items-center gap-1 overflow-x-auto border-t border-border/60 bg-card px-3 py-2 text-[13px] shadow-[0_-6px_16px_-12px_rgba(0,0,0,.25)]"
            >
              <span className="mr-1 shrink-0 font-medium whitespace-nowrap text-foreground" data-selected-count>
                {tickedItems.length} selected
                {tickedNotShown > 0 && <span className="font-normal text-muted-foreground"> ({tickedNotShown} not shown)</span>}
              </span>
              {filter === 'todo' && (
                <>
                  <button
                    type="button"
                    aria-label="Approve selected"
                    disabled={!tickedItems.some((i) => i.status !== 'approved') || busy}
                    onClick={() => void approve(tickedItems)}
                    className={bulkBtn}
                  >
                    Approve
                  </button>
                  <MenuButton
                    label={<>Remove {Icon.chevron}</>}
                    ariaLabel="Remove selected"
                    disabled={busy}
                    align="start"
                    className={bulkBtn}
                  >
                    {(close) =>
                      REMOVE_REASONS.map((r) => (
                        <button
                          key={r.reason}
                          type="button"
                          role="menuitem"
                          onClick={() => {
                            close();
                            void dismiss(tickedItems, r.reason);
                          }}
                          className={menuItemClass}
                        >
                          {r.label}
                        </button>
                      ))
                    }
                  </MenuButton>
                  {pushableTicked.length > 0 && (
                    <button
                      type="button"
                      aria-label={tool ? `Push ${pushableTicked.length} to ${tool.name}` : `Push ${pushableTicked.length}`}
                      disabled={busy}
                      onClick={() => startPush(pushableTicked)}
                      className={bulkBtn}
                    >
                      Push {pushableTicked.length}
                    </button>
                  )}
                </>
              )}
              {(filter === 'snoozed' || filter === 'removed') && (
                <button
                  type="button"
                  aria-label="Put back selected"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    if (await putBack(tickedItems.map((i) => i.id))) {
                      showToast(`Put back ${tickedItems.length} in To send`);
                      setTicked(new Set());
                    }
                    setBusy(false);
                  }}
                  className={bulkBtn}
                >
                  Put back
                </button>
              )}
              <button
                type="button"
                aria-label="Delete selected"
                disabled={busy}
                onClick={() => setDeleting(tickedItems)}
                className={`${bulkBase} font-medium text-destructive hover:bg-destructive/10`}
              >
                Delete
              </button>
              <div className="flex-1" />
              <button type="button" aria-label="Clear selection" title="Clear selection" onClick={() => setTicked(new Set())} className={iconBtn}>
                <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                  <path d="m2.5 2.5 7 7m0-7-7 7" stroke="currentColor" strokeWidth="1.5" />
                </svg>
              </button>
            </div>
          )}
        </aside>

        <section className="relative flex min-h-0 min-w-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-10">
            <div className="mx-auto max-w-[720px]">
              {list.error && <p className="mb-4 text-sm text-destructive">{list.error}</p>}
              {list.loading ? (
                <div className="space-y-4">
                  <div className="h-5 w-40 animate-pulse rounded bg-secondary/50" />
                  <div className="h-8 w-3/4 animate-pulse rounded bg-secondary/50" />
                  <div className="h-24 animate-pulse rounded bg-secondary/50" />
                </div>
              ) : empty ? (
                <div className="pt-16 text-center" data-empty-state="user-stories">
                  <div className="text-[15px] font-medium text-foreground">
                    {generating ? 'Generating user stories…' : 'No user stories yet'}
                  </div>
                  {!generating && (
                    <div className="mt-1 text-sm text-muted-foreground">
                      {scope === 'all'
                        ? 'User stories are generated from a finished analysis.'
                        : !analysisRunId
                          ? 'Choose an analysis to see its user stories.'
                          : !runFinished
                            ? 'They are generated when the analysis finishes.'
                            : hasCompletedGeneration
                              ? 'This analysis produced no user stories.'
                              : 'Turn this analysis into user stories you can send to your work item tool.'}
                    </div>
                  )}
                  {scope === 'analysis' && canGenerate && !hasCompletedGeneration && (
                    <button type="button" onClick={() => void generate()} className={`${primaryBtn} mt-5`}>
                      Generate user stories
                    </button>
                  )}
                </div>
              ) : selected ? (
                <WorkItemDetail
                  key={selected.id}
                  projectId={projectId}
                  item={selected}
                  feature={featureOf(selected)}
                  features={features}
                  insights={insightsFor(selected)}
                  canEdit={canEdit}
                  edited={edited.has(selected.id)}
                  sentToolName={sentToolName(selected)}
                  keyColor={keyColor}
                  rewriteOpen={rewriteFor === selected.id}
                  onRewriteOpenChange={(open) => {
                    setRewriteFor(open ? selected.id : null);
                    if (!open) setRemoving(false);
                  }}
                  onSave={(fields) => save(selected.id, fields)}
                />
              ) : (
                <div className="pt-24 text-center text-sm text-muted-foreground">{filter === 'todo' ? 'All sent.' : 'Nothing here'}</div>
              )}
              {selected && !list.loading && (
                <div className="mt-2 text-xs text-muted-foreground" data-comment-count>
                  {commentCount(selected)} {commentCount(selected) === 1 ? 'comment' : 'comments'} in total
                  {selected.createdAt ? ` · generated ${shortDate(selected.createdAt)}` : ''}
                </div>
              )}
            </div>
          </div>

          {selected && (
            <div className="border-t border-border/60 px-4 py-2.5 sm:px-10" data-detail-footer>
              {filter === 'sent' ? (
                <div className="flex items-center gap-3">
                  <span className="min-w-0 truncate text-sm text-muted-foreground">
                    Created in {sentToolName(selected)} as{' '}
                    {selected.external?.url ? (
                      <a href={selected.external.url} target="_blank" rel="noreferrer" className={`font-mono hover:underline ${keyColor}`}>
                        {externalKey(selected)}
                      </a>
                    ) : (
                      <span className={`font-mono ${keyColor}`}>{externalKey(selected)}</span>
                    )}
                    .
                  </span>
                  <div className="flex-1" />
                  {canEdit && (
                    <button type="button" title="Delete (D)" onClick={() => setDeleting([selected])} className={`${ghostBtn} text-destructive`}>
                      Delete
                    </button>
                  )}
                </div>
              ) : filter === 'removed' || filter === 'snoozed' ? (
                <div className="flex items-center gap-3">
                  <span className="min-w-0 truncate text-sm text-muted-foreground">
                    {filter === 'removed'
                      ? `Removed: ${reasonLabel(selected.dismissReason)}.`
                      : `Snoozed until ${shortDate(selected.snoozedUntil)}; it comes back to To send then.`}
                  </span>
                  <div className="flex-1" />
                  {canEdit && (
                    <>
                      <button type="button" title="Delete (D)" disabled={busy} onClick={() => setDeleting([selected])} className={`${ghostBtn} text-destructive`}>
                        Delete
                      </button>
                      <button type="button" disabled={busy} onClick={() => void restoreSelected()} className={actionBtn}>
                        Put back
                      </button>
                    </>
                  )}
                </div>
              ) : !canEdit ? (
                <span className="text-sm text-muted-foreground">You can view user stories in this project.</span>
              ) : removing ? (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="mr-1 text-sm text-muted-foreground">Remove because</span>
                  {REMOVE_REASONS.map((r, k) => (
                    <button
                      key={r.reason}
                      type="button"
                      disabled={busy}
                      onClick={() => void dismiss([selected], r.reason)}
                      className={`${chip} inline-flex items-center gap-1.5`}
                    >
                      {r.label} <span className={kbd}>{k + 1}</span>
                    </button>
                  ))}
                  <div className="flex-1" />
                  <button type="button" onClick={() => setRemoving(false)} className={ghostBtn}>
                    Cancel <span className={kbd}>Esc</span>
                  </button>
                </div>
              ) : (
                <div className="flex min-w-0 items-center gap-2">
                  <button
                    type="button"
                    title="Rewrite with AI (R)"
                    aria-label="Rewrite with AI"
                    onClick={() => {
                      setRemoving(false);
                      setRewriteFor(selected.id);
                    }}
                    className={ghostBtn}
                  >
                    <span aria-hidden="true">✨</span>
                    <span className="hidden sm:inline">Rewrite with AI</span>
                  </button>
                  <MenuButton label={<>{Icon.dots} <span className="hidden sm:inline">More</span></>} ariaLabel="More story actions" disabled={busy} align="start" className={ghostBtn}>
                    {(close) => (
                      <>
                        <div className={menuGroupClass}>Snooze</div>
                        {SNOOZE_DAYS.map((days) => (
                          <button
                            key={days}
                            type="button"
                            role="menuitem"
                            onClick={() => {
                              close();
                              void snooze(selected, days);
                            }}
                            className={`${menuItemClass} pl-5`}
                          >
                            {days} days
                          </button>
                        ))}
                        <div className={menuGroupClass}>Remove</div>
                        {REMOVE_REASONS.map((r, k) => (
                          <button
                            key={r.reason}
                            type="button"
                            role="menuitem"
                            title={`X then ${k + 1}`}
                            onClick={() => {
                              close();
                              void dismiss([selected], r.reason);
                            }}
                            className={`${menuItemClass} pl-5`}
                          >
                            {r.label}
                          </button>
                        ))}
                        <div className="my-1 border-t border-border/60" role="separator" />
                        <button
                          type="button"
                          role="menuitem"
                          title="Delete (D)"
                          onClick={() => {
                            close();
                            setDeleting([selected]);
                          }}
                          className={`${menuItemBase} text-destructive`}
                        >
                          Delete…
                        </button>
                      </>
                    )}
                  </MenuButton>
                  {selected.pushStatus === 'failed' && (
                    <span className="min-w-0 truncate text-xs text-destructive" title={selected.pushError ?? undefined}>
                      Send failed{selected.pushError ? `: ${selected.pushError}` : ''}
                    </span>
                  )}
                  <div className="flex-1" />
                  <Shortcuts />
                  {selected.status !== 'approved' && (
                    <button type="button" disabled={busy} onClick={() => void approve([selected])} className={actionBtn}>
                      Approve
                    </button>
                  )}
                  <button
                    type="button"
                    title={tool ? `Push to ${tool.name} (P)` : 'Push (P): link a work item tool first'}
                    disabled={busy}
                    onClick={() => startPush([selected])}
                    className={primaryBtn}
                  >
                    {Icon.send}
                    Push
                  </button>
                </div>
              )}
            </div>
          )}

          {toast && (
            <div
              role="status"
              className="absolute bottom-20 left-1/2 z-20 flex -translate-x-1/2 items-center gap-3 whitespace-nowrap rounded-lg bg-foreground px-4 py-2 text-sm text-background shadow-lg"
            >
              {toast.message}
              {toast.undo && (
                <button
                  type="button"
                  onClick={() => {
                    const undo = toast.undo;
                    setToast(null);
                    void undo?.();
                  }}
                  className="font-medium underline underline-offset-2"
                >
                  Undo
                </button>
              )}
            </div>
          )}
        </section>
      </div>

      {send && tool && (
        <SendDialog
          projectId={projectId}
          tool={tool}
          items={send}
          keyColor={keyColor}
          onMerge={merge}
          onFix={fix}
          onNeedLink={() => {
            const pending = send;
            setSend(null);
            dispatch(fetchIntegrationAccounts());
            setLinkThenSend(pending);
          }}
          onClose={onSendClosed}
        />
      )}

      {linkThenSend && (
        <LinkTrackerDialog project={projectState} onLinked={onLinked} onCancel={() => setLinkThenSend(null)} returnTo={returnTo} />
      )}

      {deleting && <DeleteStoriesModal items={deleting} onCancel={() => setDeleting(null)} onConfirm={confirmDelete} />}

      {confirmRegenerate && (
        <ModalShell label="Regenerate user stories" onClose={() => setConfirmRegenerate(false)}>
          <div className="text-lg text-zinc-950 dark:text-zinc-50">Regenerate user stories?</div>
          <p className="mt-1 text-sm text-zinc-500">
            This generates a new set of user stories from this analysis and uses one generation from this month&apos;s quota.
            Existing stories (drafts, sent and removed) are kept.
          </p>
          <div className="mt-6 flex justify-end gap-2">
            <button type="button" onClick={() => setConfirmRegenerate(false)} className={actionBtn}>
              Cancel
            </button>
            <button type="button" onClick={() => void generate()} className={primaryBtn}>
              Regenerate
            </button>
          </div>
        </ModalShell>
      )}
    </div>
  );
}
