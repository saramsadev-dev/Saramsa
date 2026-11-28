'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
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
import { REMOVE_REASONS, bucketOf, commentCount, reasonLabel, splitBuckets, type Bucket } from './workItemBuckets';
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

const SNOOZE_DAYS = [7, 14, 30];

type Toast = { id: number; message: string; undo?: () => void };

const toolDisplayName = (provider: string) =>
  isTracker(provider) ? TRACKERS[provider].name : getProviderLabel(provider as WorkProvider);

function Box({ state }: { state: 'on' | 'off' | 'mixed' }) {
  return (
    <span
      aria-hidden="true"
      className={`grid h-4 w-4 shrink-0 place-items-center rounded ${
        state === 'off' ? 'ring-1 ring-zinc-300 dark:ring-zinc-600' : 'bg-orange-500'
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
  'grid h-7 w-7 place-items-center rounded-md text-zinc-500 transition hover:bg-zinc-200 hover:text-zinc-900 dark:hover:bg-zinc-800 dark:hover:text-zinc-100';
const menuClass =
  'z-50 min-w-40 rounded-lg bg-white py-1 text-sm shadow-[0_12px_32px_-8px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 dark:bg-card dark:shadow-[0_12px_32px_-8px_rgba(0,0,0,.7)] dark:ring-zinc-800';
const menuItemClass =
  'flex w-full items-center gap-2 px-3 py-1.5 text-left text-zinc-700 transition hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800/80';

/** A button with a small menu under it. */
function MenuButton({
  label,
  className,
  disabled,
  ariaLabel,
  children,
}: {
  label: React.ReactNode;
  className: string;
  disabled?: boolean;
  ariaLabel?: string;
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
        <FloatingPanel anchorRef={ref} onClose={close} align="end" role="menu" className={menuClass}>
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
  const visible = buckets[filter];
  const selected = visible.find((i) => i.id === selectedId) ?? null;
  const tickable = filter !== 'sent' && canEdit;
  const tickedItems = visible.filter((i) => ticked.has(i.id));
  const allState: 'on' | 'off' | 'mixed' =
    tickedItems.length === 0 ? 'off' : tickedItems.length === visible.length ? 'on' : 'mixed';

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

  const pushLabel = !tool
    ? 'Configure & Push'
    : pushableTicked.length
      ? `Push ${pushableTicked.length} to ${tool.name}`
      : `Push to ${tool.name}`;

  return (
    <div className="relative flex min-h-0 flex-1 flex-col" data-user-stories-tab>
      {/* ── header ── */}
      <header className="shrink-0 border-b border-zinc-200 px-4 pt-4 pb-3 sm:px-6 dark:border-zinc-800">
        <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
          <div className="min-w-0">
            <h2 className="text-[17px] font-medium text-zinc-950 dark:text-zinc-50">
              User stories
              <span className="ml-2 text-sm font-normal text-zinc-500" data-story-counts>
                · {counts.draft} draft
                {counts.sent > 0 && ` · ${counts.sent} sent`}
                {counts.removed > 0 && ` · ${counts.removed} removed`}
                {counts.snoozed > 0 && ` · ${counts.snoozed} snoozed`}
              </span>
            </h2>
            <div className="mt-0.5 text-[13px] text-zinc-500" data-destination>
              {tool ? (
                <>
                  Sent to {tool.key ? <span className={`font-mono ${keyColor}`}>{tool.key}</span> : 'your project'} in {tool.name}
                </>
              ) : (
                <>
                  No work item tool linked
                  {canEdit && (
                    <>
                      {' · '}
                      <button
                        type="button"
                        onClick={() => startPush([])}
                        className="text-zinc-700 underline underline-offset-2 hover:text-zinc-950 dark:text-zinc-300 dark:hover:text-white"
                      >
                        Link one
                      </button>
                    </>
                  )}
                </>
              )}
            </div>
          </div>
          <div className="flex-1" />
          <div role="tablist" aria-label="Scope" className="grid grid-cols-2 rounded-xl bg-secondary/60 p-1 text-[13px]">
            {(
              [
                ['analysis', 'This analysis'],
                ['all', 'All analyses'],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={scope === key}
                disabled={key === 'analysis' && !analysisRunId}
                onClick={() => switchScope(key)}
                className={`rounded-lg px-3 py-1 font-medium transition-all duration-200 disabled:opacity-50 ${
                  scope === key ? 'bg-background/90 text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          {canEdit && scope === 'analysis' && analysisRunId && (
            <MenuButton label={Icon.dots} ariaLabel="More actions" className={`${iconBtn} mt-0.5`}>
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
        </div>

        {canEdit && !list.loading && items.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-2" data-bulk-actions>
            <span className="mr-1 text-[13px] text-zinc-500">{tickedItems.length} selected</span>
            <button
              type="button"
              disabled={tickedItems.length === 0 || busy}
              onClick={() => setDeleting(tickedItems)}
              className={`${actionBtn} h-8 text-red-600 dark:text-red-400`}
            >
              Delete selected
            </button>
            {filter === 'todo' && (
              <>
                <MenuButton
                  label={<>Remove selected… {Icon.chevron}</>}
                  disabled={tickedItems.length === 0 || busy}
                  className={`${actionBtn} h-8`}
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
                <button
                  type="button"
                  disabled={!tickedItems.some((i) => i.status !== 'approved') || busy}
                  onClick={() => void approve(tickedItems)}
                  className={`${actionBtn} h-8`}
                >
                  Approve selected
                </button>
              </>
            )}
            {(filter === 'snoozed' || filter === 'removed') && (
              <button
                type="button"
                disabled={tickedItems.length === 0 || busy}
                onClick={async () => {
                  setBusy(true);
                  if (await putBack(tickedItems.map((i) => i.id))) {
                    showToast(`Put back ${tickedItems.length} in To send`);
                    setTicked(new Set());
                  }
                  setBusy(false);
                }}
                className={`${actionBtn} h-8`}
              >
                Put back selected
              </button>
            )}
            <div className="flex-1" />
            {filter === 'todo' && buckets.todo.length > 0 && (
              <button
                type="button"
                disabled={(!!tool && pushableTicked.length === 0) || busy}
                onClick={() => startPush(pushableTicked)}
                className={`${primaryBtn} h-8`}
              >
                {Icon.send}
                {pushLabel}
              </button>
            )}
          </div>
        )}
      </header>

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
        <aside className="flex h-[45%] w-full shrink-0 flex-col border-b border-zinc-200 bg-zinc-50 md:h-auto md:w-[400px] md:border-b-0 md:border-r dark:border-zinc-800 dark:bg-card">
          <div className="p-3">
            <div role="tablist" aria-label="User story lists" className="grid grid-cols-4 rounded-lg bg-zinc-200/70 p-1 text-[13px] dark:bg-zinc-900">
              {TABS.map((t) => {
                const on = filter === t.key;
                return (
                  <button
                    key={t.key}
                    type="button"
                    role="tab"
                    aria-selected={on}
                    onClick={() => switchTab(t.key)}
                    className={`rounded-md px-1 py-1.5 whitespace-nowrap transition ${
                      on
                        ? 'bg-white text-zinc-900 shadow-sm dark:bg-zinc-700 dark:text-zinc-50'
                        : 'text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200'
                    }`}
                  >
                    {t.label}{' '}
                    <span className={`font-mono text-[11px] ${on ? 'text-zinc-500 dark:text-zinc-300' : 'text-zinc-500'}`}>
                      {buckets[t.key].length}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div
            ref={listRef}
            role="listbox"
            aria-label="User stories"
            className="min-h-0 flex-1 overflow-y-auto border-t border-zinc-200 dark:border-zinc-800"
          >
            {list.loading || (generating && items.length === 0) ? (
              <div className="space-y-px">
                {[0, 1, 2, 3, 4].map((i) => (
                  <div key={i} className="h-[64px] animate-pulse bg-zinc-100 dark:bg-zinc-900/60" />
                ))}
              </div>
            ) : visible.length === 0 ? (
              <div className="p-8 text-center text-sm text-zinc-500">
                {filter === 'todo' ? (items.length ? 'Nothing left to send' : 'No user stories yet') : 'Nothing here'}
              </div>
            ) : (
              <>
                {tickable && (
                  <button
                    type="button"
                    onClick={toggleAll}
                    aria-label={allState === 'on' ? 'Untick all' : 'Tick all'}
                    className="flex w-full items-center gap-3 border-b border-zinc-200 px-4 py-2.5 text-left text-xs text-zinc-500 transition hover:bg-zinc-100 dark:border-zinc-800/70 dark:hover:bg-zinc-900"
                  >
                    <Box state={allState} />
                    Select all
                  </button>
                )}
                {visible.map((item) => {
                  const on = item.id === selectedId;
                  const isTicked = ticked.has(item.id);
                  return (
                    <div
                      key={item.id}
                      data-wi={item.id}
                      role="option"
                      aria-selected={on}
                      onClick={() => select(item.id)}
                      className={`group relative flex cursor-pointer items-start gap-3 border-b border-zinc-200 px-4 py-3 dark:border-zinc-800/70 ${
                        on ? 'bg-zinc-200/60 dark:bg-zinc-800/60' : 'hover:bg-zinc-100 dark:hover:bg-zinc-900'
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
                          className="mt-0.5"
                        >
                          <Box state={isTicked ? 'on' : 'off'} />
                        </button>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className={`text-sm leading-snug ${on ? 'text-zinc-950 dark:text-zinc-50' : 'text-zinc-800 dark:text-zinc-200'}`}>
                          {item.title}
                        </div>
                        <div className="mt-1.5 flex items-center gap-1.5 text-xs">
                          <PriorityBadge priority={item.priority} />
                          <TypeBadge type={item.type} />
                          <span className="ml-0.5 truncate text-zinc-500">{featureOf(item)}</span>
                          {filter === 'todo' && item.pushStatus === 'failed' ? (
                            <span className="ml-auto shrink-0 text-red-600 dark:text-red-400" title={item.pushError ?? undefined}>
                              Send failed
                            </span>
                          ) : filter === 'todo' && item.status === 'approved' ? (
                            <span className="ml-auto shrink-0 text-green-700 dark:text-green-400">Approved</span>
                          ) : null}
                          {filter === 'sent' && <span className={`ml-auto shrink-0 font-mono ${keyColor}`}>{externalKey(item)}</span>}
                          {filter === 'snoozed' && (
                            <span className="ml-auto shrink-0 text-zinc-500">until {shortDate(item.snoozedUntil)}</span>
                          )}
                          {filter === 'removed' && <span className="ml-auto shrink-0 text-zinc-500">{reasonLabel(item.dismissReason)}</span>}
                        </div>
                      </div>
                      {canEdit && (
                        <div
                          className="absolute top-2 right-2 hidden items-center gap-0.5 rounded-md bg-white/95 p-0.5 shadow-sm ring-1 ring-zinc-200 group-focus-within:flex group-hover:flex dark:bg-zinc-900/95 dark:ring-zinc-800"
                          data-row-actions
                        >
                          {filter === 'todo' && (
                            <button
                              type="button"
                              aria-label={`Push ${item.title}`}
                              title={tool ? `Push to ${tool.name}` : 'Push (link a work item tool first)'}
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
                            title="Delete"
                            onClick={(e) => {
                              e.stopPropagation();
                              setDeleting([item]);
                            }}
                            className={`${iconBtn} hover:text-red-600 dark:hover:text-red-400`}
                          >
                            {Icon.trash}
                          </button>
                        </div>
                      )}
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
            )}
          </div>
        </aside>

        <section className="relative flex min-h-0 min-w-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-10">
            <div className="max-w-[760px]">
              {list.error && <p className="mb-4 text-sm text-red-600 dark:text-red-400">{list.error}</p>}
              {list.loading ? (
                <div className="space-y-4">
                  <div className="h-5 w-40 animate-pulse rounded bg-zinc-100 dark:bg-zinc-900" />
                  <div className="h-8 w-3/4 animate-pulse rounded bg-zinc-100 dark:bg-zinc-900" />
                  <div className="h-24 animate-pulse rounded bg-zinc-100 dark:bg-zinc-900" />
                </div>
              ) : empty ? (
                <div className="pt-16 text-center" data-empty-state="user-stories">
                  <div className="text-[15px] text-zinc-900 dark:text-zinc-100">
                    {generating ? 'Generating user stories…' : 'No user stories yet'}
                  </div>
                  {!generating && (
                    <div className="mt-1 text-sm text-zinc-500">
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
                <div className="pt-24 text-center text-sm text-zinc-500">{filter === 'todo' ? 'All sent.' : 'Nothing here'}</div>
              )}
              {selected && !list.loading && (
                <div className="mt-2 text-xs text-zinc-500" data-comment-count>
                  {commentCount(selected)} {commentCount(selected) === 1 ? 'comment' : 'comments'} in total
                  {selected.createdAt ? ` · generated ${shortDate(selected.createdAt)}` : ''}
                </div>
              )}
            </div>
          </div>

          {selected && (
            <div className="border-t border-zinc-200 px-4 py-3 sm:px-10 dark:border-zinc-800" data-detail-footer>
              {filter === 'sent' ? (
                <div className="flex items-center gap-3">
                  <span className="text-sm text-zinc-500">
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
                    <button type="button" onClick={() => setDeleting([selected])} className={actionBtn}>
                      Delete <span className={kbd}>D</span>
                    </button>
                  )}
                </div>
              ) : filter === 'removed' || filter === 'snoozed' ? (
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-sm text-zinc-500">
                    {filter === 'removed'
                      ? `Removed: ${reasonLabel(selected.dismissReason)}.`
                      : `Snoozed until ${shortDate(selected.snoozedUntil)}; it comes back to To send then.`}
                  </span>
                  <div className="flex-1" />
                  {canEdit && (
                    <>
                      <button type="button" disabled={busy} onClick={() => void restoreSelected()} className={actionBtn}>
                        Put back
                      </button>
                      <button type="button" disabled={busy} onClick={() => setDeleting([selected])} className={actionBtn}>
                        Delete <span className={kbd}>D</span>
                      </button>
                    </>
                  )}
                </div>
              ) : !canEdit ? (
                <span className="text-sm text-zinc-500">You can view user stories in this project.</span>
              ) : removing ? (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="mr-1 text-sm text-zinc-600 dark:text-zinc-400">Remove because</span>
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
                  <button
                    type="button"
                    onClick={() => setRemoving(false)}
                    className="inline-flex h-9 items-center gap-2 px-2 text-sm text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200"
                  >
                    Cancel <span className={kbd}>Esc</span>
                  </button>
                </div>
              ) : (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setRemoving(false);
                      setRewriteFor(selected.id);
                    }}
                    className={actionBtn}
                  >
                    Rewrite with AI <span className={kbd}>R</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setRewriteFor(null);
                      setRemoving(true);
                    }}
                    className={actionBtn}
                  >
                    Remove <span className={kbd}>X</span>
                  </button>
                  <MenuButton label={<>Snooze {Icon.chevron}</>} disabled={busy} className={actionBtn}>
                    {(close) =>
                      SNOOZE_DAYS.map((days) => (
                        <button
                          key={days}
                          type="button"
                          role="menuitem"
                          onClick={() => {
                            close();
                            void snooze(selected, days);
                          }}
                          className={menuItemClass}
                        >
                          {days} days
                        </button>
                      ))
                    }
                  </MenuButton>
                  {selected.status !== 'approved' && (
                    <button type="button" disabled={busy} onClick={() => void approve([selected])} className={actionBtn}>
                      Approve
                    </button>
                  )}
                  <button type="button" disabled={busy} onClick={() => startPush([selected])} className={actionBtn}>
                    Push <span className={kbd}>P</span>
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setDeleting([selected])}
                    className={`${actionBtn} text-red-600 dark:text-red-400`}
                  >
                    Delete <span className={kbd}>D</span>
                  </button>
                  {selected.pushStatus === 'failed' && (
                    <span className="min-w-0 truncate text-xs text-red-600 dark:text-red-400" title={selected.pushError ?? undefined}>
                      Send failed{selected.pushError ? `: ${selected.pushError}` : ''}
                    </span>
                  )}
                  <div className="flex-1" />
                  <span className="hidden text-xs text-zinc-500 xl:inline pointer-coarse:hidden!">
                    Click any text to edit · <span className={kbd}>↑</span> <span className={kbd}>↓</span> next
                  </span>
                </div>
              )}
            </div>
          )}

          {toast && (
            <div
              role="status"
              className="absolute bottom-20 left-1/2 z-20 flex -translate-x-1/2 items-center gap-3 whitespace-nowrap rounded-lg bg-zinc-900 px-4 py-2 text-sm text-zinc-50 shadow-lg dark:bg-zinc-100 dark:text-zinc-900"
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
