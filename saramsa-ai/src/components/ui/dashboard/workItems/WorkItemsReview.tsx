'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import * as workItemsApi from '@/lib/workItemsApi';
import type { QualityCheckResult, WorkItem, WorkItemUpdate } from '@/types/api';
import {
  REMOVE_REASONS,
  loadOpened,
  reasonLabel,
  saveOpened,
  splitBuckets,
  type Bucket,
} from './workItemBuckets';
import { PRIORITY_TEXT, WorkItemDetail, actionBtn, cap, chip, kbd } from './WorkItemDetail';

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
  { key: 'removed', label: 'Removed' },
];

const EDIT_ROLES = ['editor', 'admin', 'owner'];

type Toast = { id: number; message: string; undo?: () => void };
type Confirm = {
  ids: string[];
  quality: 'checking' | QualityCheckResult | { error: string };
  sending: boolean;
  error: string | null;
};

export interface WorkItemsReviewProps {
  projectId: string;
  items: WorkItem[];
  loading: boolean;
  error: string | null;
  merge: (items: WorkItem[]) => void;
  /** The linked work item tool, or null. */
  tool: { provider: string; name: string; key: string | null } | null;
  onLinkTool: () => void;
  isPlatformAdmin: boolean;
  isGenerating: boolean;
  /** A finished analysis run work items can be generated from, when the project has none. */
  generateRunId: string | null;
  onGenerate: (runId: string) => void;
  featureNames: Record<string, string>;
}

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
          <path d="m2 5 2 2 4-4" stroke="#140a02" strokeWidth="1.7" fill="none" />
        </svg>
      )}
      {state === 'mixed' && <span className="h-[1.5px] w-2 bg-[#140a02]" />}
    </span>
  );
}

const isTyping = (target: EventTarget | null) => {
  const el = target as HTMLElement | null;
  return (
    !!el &&
    (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) || !!el.closest?.('[data-pick-menu]'))
  );
};

export function WorkItemsReview(props: WorkItemsReviewProps) {
  const { projectId, items, loading, error, merge, tool, onLinkTool, isPlatformAdmin, isGenerating, generateRunId, onGenerate, featureNames } = props;

  const [filter, setFilter] = useState<Bucket>('todo');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [excluded, setExcluded] = useState<Set<string>>(() => new Set());
  const [opened, setOpened] = useState<Set<string>>(() => new Set());
  const [edited, setEdited] = useState<Set<string>>(() => new Set());
  const [removing, setRemoving] = useState(false);
  const [rewriteFor, setRewriteFor] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<Toast | null>(null);
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [role, setRole] = useState<string | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);

  const canEdit = isPlatformAdmin || EDIT_ROLES.includes(role ?? '');

  useEffect(() => {
    setOpened(loadOpened(projectId));
    let active = true;
    apiRequest('get', endpoints.projects.detail(projectId))
      .then((res) => active && setRole(typeof res?.data?.role === 'string' ? res.data.role : null))
      .catch(() => active && setRole(null));
    return () => {
      active = false;
    };
  }, [projectId]);

  useEffect(() => () => {
    if (toastTimer.current) clearTimeout(toastTimer.current);
  }, []);

  const buckets = useMemo(() => splitBuckets(items), [items]);
  const visible = buckets[filter];
  const selected = visible.find((i) => i.id === selectedId) ?? null;
  const ticked = buckets.todo.filter((i) => !excluded.has(i.id));
  const allState: 'on' | 'off' | 'mixed' = ticked.length === 0 ? 'off' : ticked.length === buckets.todo.length ? 'on' : 'mixed';

  // Keep a selection inside the visible list.
  useEffect(() => {
    if (!visible.some((i) => i.id === selectedId)) setSelectedId(visible[0]?.id ?? null);
  }, [visible, selectedId]);

  // An item shown in "To send" counts as opened.
  useEffect(() => {
    if (filter !== 'todo' || !selectedId || opened.has(selectedId)) return;
    const next = new Set(opened).add(selectedId);
    setOpened(next);
    saveOpened(projectId, next);
  }, [filter, selectedId, opened, projectId]);

  useEffect(() => {
    listRef.current?.querySelector(`[data-wi="${selectedId}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [selectedId]);

  const showToast = useCallback((message: string, undo?: () => void) => {
    if (toastTimer.current) clearTimeout(toastTimer.current);
    const id = Date.now();
    setToast({ id, message, undo });
    toastTimer.current = setTimeout(() => setToast((t) => (t?.id === id ? null : t)), 6000);
  }, []);

  const select = (id: string | null) => {
    setSelectedId(id);
    setRemoving(false);
    setRewriteFor(null);
  };

  const switchTab = (bucket: Bucket) => {
    setFilter(bucket);
    select(buckets[bucket][0]?.id ?? null);
  };

  const toggleTick = (id: string) =>
    setExcluded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const toggleAll = () => setExcluded(allState === 'on' ? new Set(buckets.todo.map((i) => i.id)) : new Set());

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

  /** Back to "To send": approving is the only status change that leaves "dismissed". */
  const putBack = useCallback(
    async (id: string) => {
      try {
        merge([await workItemsApi.approveWorkItem(projectId, id)]);
        return true;
      } catch (err) {
        showToast(getApiErrorMessage(err, 'Could not put it back.'));
        return false;
      }
    },
    [projectId, merge, showToast],
  );

  const remove = async (reasonIndex: number) => {
    const item = selected;
    const option = REMOVE_REASONS[reasonIndex];
    if (!item || !option || busy) return;
    const index = visible.findIndex((i) => i.id === item.id);
    const next = visible[index + 1] ?? visible[index - 1] ?? null;
    setBusy(true);
    try {
      merge([await workItemsApi.dismissWorkItem(projectId, item.id, option.reason)]);
      select(next?.id ?? null);
      showToast(`Removed: ${option.label}`, async () => {
        if (await putBack(item.id)) {
          setFilter('todo');
          select(item.id);
        }
      });
    } catch (err) {
      showToast(getApiErrorMessage(err, 'Could not remove it.'));
    } finally {
      setBusy(false);
      setRemoving(false);
    }
  };

  const restoreSelected = async () => {
    const item = selected;
    if (!item || busy) return;
    const index = visible.findIndex((i) => i.id === item.id);
    const next = visible[index + 1] ?? visible[index - 1] ?? null;
    setBusy(true);
    if (await putBack(item.id)) {
      select(next?.id ?? null);
      showToast('Put back in To send');
    }
    setBusy(false);
  };

  const openSend = async () => {
    if (!tool) return onLinkTool();
    const ids = ticked.map((i) => i.id);
    if (ids.length === 0) return;
    setConfirm({ ids, quality: 'checking', sending: false, error: null });
    try {
      const report = await workItemsApi.checkWorkItemQuality(projectId, ids);
      setConfirm((c) => (c && c.ids === ids ? { ...c, quality: report } : c));
    } catch (err) {
      setConfirm((c) => (c && c.ids === ids ? { ...c, quality: { error: getApiErrorMessage(err, 'The quality check failed.') } } : c));
    }
  };

  const send = async () => {
    if (!confirm || !tool) return;
    const ids = confirm.ids;
    setConfirm({ ...confirm, sending: true, error: null });
    try {
      const approved = await workItemsApi.bulkApproveWorkItems(projectId, ids);
      merge(approved.items);
      const result = await workItemsApi.pushWorkItems(projectId, ids);
      merge(result.items);
      setConfirm(null);
      const failed = result.items.filter((i) => i.pushStatus === 'failed').length;
      if (result.pushed > 0) {
        setFilter('sent');
        select(result.items.find((i) => i.pushStatus === 'pushed')?.id ?? null);
      }
      showToast(
        failed > 0
          ? `Created ${result.pushed} in ${tool.name} · ${failed} failed (marked in To send)`
          : `Created ${result.pushed} ${result.pushed === 1 ? 'item' : 'items'} in ${tool.name}`,
      );
    } catch (err) {
      if ((err as { apiCode?: string } | null)?.apiCode === 'tracker_not_linked') {
        setConfirm(null);
        onLinkTool();
        return;
      }
      setConfirm((c) => c && { ...c, sending: false, error: getApiErrorMessage(err, 'Sending failed. Please try again.') });
    }
  };

  // Keyboard: ↑/↓ move, X remove, R rewrite, Space tick, 1–4 reason, Esc cancel.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (isTyping(e.target)) {
        if (e.key === 'Escape') (e.target as HTMLElement).blur();
        return;
      }
      if (e.key === 'Escape') {
        if (confirm && !confirm.sending) setConfirm(null);
        setRemoving(false);
        setRewriteFor(null);
        return;
      }
      if (confirm) return;
      const index = visible.findIndex((i) => i.id === selectedId);
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        const next = visible[index + (e.key === 'ArrowDown' ? 1 : -1)];
        if (next) select(next.id);
        e.preventDefault();
        return;
      }
      if (!canEdit || !selected || filter !== 'todo') return;
      const key = e.key.toLowerCase();
      if (removing && ['1', '2', '3', '4'].includes(key)) {
        e.preventDefault();
        void remove(Number(key) - 1);
      } else if (key === 'x') {
        setRewriteFor(null);
        setRemoving(true);
      } else if (key === 'r') {
        e.preventDefault();
        setRemoving(false);
        setRewriteFor(selected.id);
      } else if (e.key === ' ') {
        e.preventDefault();
        toggleTick(selected.id);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const featureOf = (item: WorkItem) =>
    (item.featureKey && featureNames[item.featureKey]) || (item.featureKey ? item.tags?.[0] : '') || item.category || '';
  const keyColor = TOOL_KEY_COLOR[tool?.provider ?? ''] ?? TOOL_KEY_COLOR.jira;
  const externalKey = (item: WorkItem) => item.external?.key || item.external?.id || 'Sent';
  const toolName = tool?.name ?? 'your tool';
  const sentToolName = (item: WorkItem) => (item.external?.provider ? cap(item.external.provider) : toolName);

  const empty = !loading && items.length === 0;

  return (
    <div className="relative flex min-h-0 flex-1 flex-col md:flex-row">
      <aside className="flex h-[45%] w-full shrink-0 flex-col border-b border-zinc-200 bg-zinc-50 md:h-auto md:w-[380px] md:border-b-0 md:border-r dark:border-zinc-800 dark:bg-[#0d0d0f]">
        <div className="p-3">
          <div role="tablist" className="grid grid-cols-3 rounded-lg bg-zinc-200/70 p-1 text-[13px] dark:bg-zinc-900">
            {TABS.map((t) => {
              const on = filter === t.key;
              return (
                <button
                  key={t.key}
                  type="button"
                  role="tab"
                  aria-selected={on}
                  onClick={() => switchTab(t.key)}
                  className={`rounded-md py-1.5 transition ${
                    on
                      ? 'bg-white text-zinc-900 shadow-sm dark:bg-zinc-700 dark:text-zinc-50'
                      : 'text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200'
                  }`}
                >
                  {t.label}{' '}
                  <span className={`font-mono text-[11px] ${on ? 'text-zinc-500 dark:text-zinc-300' : 'text-zinc-400 dark:text-zinc-600'}`}>
                    {buckets[t.key].length}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <div ref={listRef} role="listbox" aria-label="Work items" className="min-h-0 flex-1 overflow-y-auto border-t border-zinc-200 dark:border-zinc-800">
          {loading ? (
            <div className="space-y-px">
              {[0, 1, 2, 3].map((i) => (
                <div key={i} className="h-[64px] animate-pulse bg-zinc-100 dark:bg-zinc-900/60" />
              ))}
            </div>
          ) : visible.length === 0 ? (
            <div className="p-8 text-center text-sm text-zinc-500">
              {filter === 'todo' ? (items.length ? 'Nothing left to send' : 'No work items yet') : 'Nothing here'}
            </div>
          ) : (
            <>
              {filter === 'todo' && canEdit && (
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
                const isTicked = !excluded.has(item.id);
                return (
                  <div
                    key={item.id}
                    data-wi={item.id}
                    role="option"
                    aria-selected={on}
                    onClick={() => select(item.id)}
                    className={`flex cursor-pointer items-start gap-3 border-b border-zinc-200 px-4 py-3 dark:border-zinc-800/70 ${
                      on ? 'bg-zinc-200/60 dark:bg-zinc-800/60' : 'hover:bg-zinc-100 dark:hover:bg-zinc-900'
                    }`}
                  >
                    {filter === 'todo' && canEdit && (
                      <button
                        type="button"
                        role="checkbox"
                        aria-checked={isTicked}
                        aria-label={`Send ${item.title}`}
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
                      <div
                        className={`text-sm leading-snug ${
                          on
                            ? 'text-zinc-950 dark:text-zinc-50'
                            : filter !== 'todo' || isTicked || !canEdit
                              ? 'text-zinc-800 dark:text-zinc-200'
                              : 'text-zinc-400 dark:text-zinc-500'
                        }`}
                      >
                        {item.title}
                      </div>
                      <div className="mt-1 flex items-center gap-2 text-xs">
                        <span className={PRIORITY_TEXT[item.priority]}>{cap(item.priority)}</span>
                        <span className="truncate text-zinc-500">{featureOf(item)}</span>
                        {filter === 'todo' && item.pushStatus === 'failed' ? (
                          <span className="ml-auto shrink-0 text-red-600 dark:text-red-400" title={item.pushError ?? undefined}>
                            Send failed
                          </span>
                        ) : filter === 'todo' && !opened.has(item.id) ? (
                          <span className="ml-auto flex shrink-0 items-center gap-1 text-zinc-500">
                            <span className="h-1.5 w-1.5 rounded-full bg-sky-500 dark:bg-sky-400" />
                            Not opened
                          </span>
                        ) : null}
                        {filter === 'sent' && <span className={`ml-auto shrink-0 font-mono ${keyColor}`}>{externalKey(item)}</span>}
                        {filter === 'removed' && <span className="ml-auto shrink-0 text-zinc-500">{reasonLabel(item.dismissReason)}</span>}
                      </div>
                    </div>
                  </div>
                );
              })}
            </>
          )}
        </div>

        {canEdit && !loading && (
          <div className="border-t border-zinc-200 p-3 dark:border-zinc-800">
            {filter === 'todo' && buckets.todo.length > 0 ? (
              !tool ? (
                <button
                  type="button"
                  onClick={onLinkTool}
                  className="h-10 w-full rounded-lg bg-orange-500 text-sm font-medium text-zinc-950 transition hover:bg-orange-400"
                >
                  Link a work item tool
                </button>
              ) : (
                <button
                  type="button"
                  disabled={ticked.length === 0 || !!confirm}
                  onClick={() => void openSend()}
                  className="h-10 w-full rounded-lg bg-orange-500 text-sm font-medium text-zinc-950 transition hover:bg-orange-400 disabled:bg-zinc-200 disabled:text-zinc-400 dark:disabled:bg-zinc-800 dark:disabled:text-zinc-500"
                >
                  {ticked.length ? `Send ${ticked.length} to ${tool.name}` : 'Tick items to send'}
                </button>
              )
            ) : filter !== 'todo' ? (
              <div className="py-2 text-center text-xs text-zinc-500">
                {filter === 'sent' ? `Created in ${toolName}` : 'Removed items can be put back'}
              </div>
            ) : null}
          </div>
        )}
      </aside>

      <section className="relative flex min-h-0 min-w-0 flex-1 flex-col">
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-10">
          <div className="max-w-[760px]">
            {error && <p className="mb-4 text-sm text-red-600 dark:text-red-400">{error}</p>}
            {loading ? (
              <div className="space-y-4">
                <div className="h-5 w-40 animate-pulse rounded bg-zinc-100 dark:bg-zinc-900" />
                <div className="h-8 w-3/4 animate-pulse rounded bg-zinc-100 dark:bg-zinc-900" />
                <div className="h-24 animate-pulse rounded bg-zinc-100 dark:bg-zinc-900" />
              </div>
            ) : empty ? (
              <div className="pt-16 text-center">
                <div className="text-[15px] text-zinc-900 dark:text-zinc-100">{isGenerating ? 'Generating work items…' : 'No work items yet'}</div>
                {!isGenerating && (
                  <div className="mt-1 text-sm text-zinc-500">Work items are generated from a finished analysis.</div>
                )}
                {!isGenerating && generateRunId && canEdit && (
                  <button
                    type="button"
                    onClick={() => onGenerate(generateRunId)}
                    className="mt-5 h-9 rounded-lg bg-orange-500 px-4 text-sm font-medium text-zinc-950 transition hover:bg-orange-400"
                  >
                    Generate work items
                  </button>
                )}
              </div>
            ) : selected ? (
              <WorkItemDetail
                key={selected.id}
                projectId={projectId}
                item={selected}
                feature={featureOf(selected)}
                canEdit={canEdit}
                edited={edited.has(selected.id)}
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
          </div>
        </div>

        {selected && (
          <div className="border-t border-zinc-200 px-4 py-3 sm:px-10 dark:border-zinc-800">
            {filter === 'sent' ? (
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
            ) : filter === 'removed' ? (
              <div className="flex items-center gap-3">
                <span className="text-sm text-zinc-500">Removed: {reasonLabel(selected.dismissReason)}.</span>
                <div className="flex-1" />
                {canEdit && (
                  <button type="button" disabled={busy} onClick={() => void restoreSelected()} className={actionBtn}>
                    Put back
                  </button>
                )}
              </div>
            ) : !canEdit ? (
              <span className="text-sm text-zinc-500">You can view work items in this project.</span>
            ) : removing ? (
              <div className="flex flex-wrap items-center gap-2">
                <span className="mr-1 text-sm text-zinc-600 dark:text-zinc-400">Remove because</span>
                {REMOVE_REASONS.map((r, k) => (
                  <button key={r.reason} type="button" disabled={busy} onClick={() => void remove(k)} className={`${chip} inline-flex items-center gap-1.5`}>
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
                {selected.pushStatus === 'failed' && (
                  <span className="min-w-0 truncate text-xs text-red-600 dark:text-red-400" title={selected.pushError ?? undefined}>
                    Send failed{selected.pushError ? `: ${selected.pushError}` : ''}
                  </span>
                )}
                <div className="flex-1" />
                <span className="hidden text-xs text-zinc-500 lg:inline">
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

      {confirm && tool && (
        <SendDialog
          confirm={confirm}
          items={confirm.ids.map((id) => items.find((i) => i.id === id)).filter((i): i is WorkItem => !!i)}
          opened={opened}
          tool={tool}
          onCancel={() => !confirm.sending && setConfirm(null)}
          onSend={() => void send()}
        />
      )}
    </div>
  );
}

function SendDialog({
  confirm,
  items,
  opened,
  tool,
  onCancel,
  onSend,
}: {
  confirm: Confirm;
  items: WorkItem[];
  opened: Set<string>;
  tool: NonNullable<WorkItemsReviewProps['tool']>;
  onCancel: () => void;
  onSend: () => void;
}) {
  const notOpened = items.filter((i) => !opened.has(i.id)).length;
  const quality = confirm.quality;
  const report = typeof quality === 'object' && 'issues' in quality ? quality : null;
  const issuesById = new Map((report?.issues ?? []).map((i) => [i.id, i.issues]));
  const blocked = quality === 'checking' || 'error' in (quality as object) || (!!report && report.itemsWithIssues > 0 && !report.allowPushWithWarnings);

  return (
    <div className="absolute inset-0 z-30 grid place-items-center bg-black/40 p-4" onClick={onCancel}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`Send ${items.length} work items to ${tool.name}`}
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-[460px] rounded-2xl bg-white p-6 shadow-xl ring-1 ring-zinc-200 dark:bg-[#111113] dark:ring-zinc-800"
      >
        <div className="text-lg text-zinc-950 dark:text-zinc-50">
          Send {items.length} work {items.length === 1 ? 'item' : 'items'} to {tool.name}
        </div>
        <div className="mt-1 text-sm text-zinc-500">
          {tool.key ? <>They&apos;ll be created in the {tool.key} project.</> : <>They&apos;ll be created in {tool.name}.</>}
          {notOpened > 0 && <span className="text-sky-600 dark:text-sky-300"> {notOpened} you haven&apos;t opened.</span>}
        </div>
        <div className="mt-4 max-h-56 space-y-1 overflow-y-auto">
          {items.map((i) => (
            <div key={i.id}>
              <div className="flex items-center gap-2 text-sm">
                <span className={`w-14 shrink-0 text-xs ${PRIORITY_TEXT[i.priority]}`}>{cap(i.priority)}</span>
                <span className="truncate text-zinc-800 dark:text-zinc-200">{i.title}</span>
                {!opened.has(i.id) && <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-sky-500 dark:bg-sky-400" />}
              </div>
              {issuesById.get(i.id)?.map((issue) => (
                <div key={issue.code} className="pl-16 text-xs text-amber-700 dark:text-amber-400">
                  {issue.message}
                </div>
              ))}
            </div>
          ))}
        </div>
        {quality === 'checking' && <div className="mt-3 text-xs text-zinc-500">Checking the items…</div>}
        {report && report.itemsWithIssues > 0 && (
          <div className="mt-3 text-xs text-amber-700 dark:text-amber-400">
            {report.allowPushWithWarnings
              ? `${report.itemsWithIssues} with quality warnings.`
              : `Fix the ${report.itemsWithIssues === 1 ? 'issue' : 'issues'} above before sending, or untick ${report.itemsWithIssues === 1 ? 'that item' : 'those items'}.`}
          </div>
        )}
        {typeof quality === 'object' && 'error' in quality && (
          <div className="mt-3 text-xs text-red-600 dark:text-red-400">{quality.error}</div>
        )}
        {confirm.error && <div className="mt-3 text-sm text-red-600 dark:text-red-400">{confirm.error}</div>}
        <div className="mt-6 flex justify-end gap-2">
          <button type="button" disabled={confirm.sending} onClick={onCancel} className={actionBtn}>
            Cancel
          </button>
          <button
            type="button"
            disabled={blocked || confirm.sending}
            onClick={onSend}
            className="h-9 rounded-lg bg-orange-500 px-4 text-sm font-medium text-zinc-950 transition hover:bg-orange-400 disabled:opacity-50"
          >
            {confirm.sending ? 'Sending…' : `Send ${items.length}`}
          </button>
        </div>
      </div>
    </div>
  );
}
