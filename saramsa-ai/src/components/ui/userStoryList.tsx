"use client";

import { useEffect, useRef, useState } from "react";
import { useAppDispatch, useAppSelector } from "@/store/hooks";
import {
  toggleActionSelection,
  clearSelectedActions,
  deselectActions,
} from "@/store/features/workItems/workItemsSlice";
import { removeWorkItems, upsertWorkItems } from "@/store/features/userStories/userStoriesSlice";
import { DeleteWorkItemsModal } from './DeleteWorkItemsModal';
import { DashboardIntegrationModal } from './dashboard/DashboardIntegrationModal';
import { WorkItemReviewModal } from './WorkItemReviewModal';
import { WorkItemQualityGateModal } from './WorkItemQualityGateModal';
import Link from "next/link";
import { EditActionDrawer } from "./edit-action-drawer";
import { FloatingPanel } from "./floating-panel";
import { Check } from "./dashboard/NewAnalysisPanel";
import apiRequest, { getApiErrorMessage } from "@/lib/apiRequest";
import { endpoints } from "@/lib/endpoints";
import { getProviderLabel, type WorkProvider } from "@/lib/providers";
import * as workItemsApi from "@/lib/workItemsApi";
import { sortWorkItemsByPriority } from "@/lib/workItemPrioritySort";
import type { QualityCheckResult, WorkItem } from "@/types/api";

interface UserStoryListProps {
  /** Work items of the displayed run's generation. */
  workItems: WorkItem[];
  /** The project's linked tracker (label only; the server picks the link). */
  platform?: WorkProvider;
  projectId?: string;
  /** Name of the analysis the items came from. */
  runName?: string;
  /** Feature name by taxonomy key, for each row's subtitle. */
  featureNames?: Record<string, string>;
  /** Link to the project's review queue. */
  reviewHref?: string;
}

/** Sort key: priority first, then the number of feedback comments behind the item. */
type Sortable = WorkItem & { commentCount: number };

const withCommentCount = (items: WorkItem[]): Sortable[] =>
  items.map((item) => ({ ...item, commentCount: item.evidence?.length ?? 0 }));

const isPushed = (item: WorkItem) => item.pushStatus === 'pushed';

/** Why an item can't be selected for a push, or null. */
function selectBlockReason(item: WorkItem): string | null {
  if (isPushed(item)) return 'This work item has already been pushed.';
  if (item.status === 'dismissed') return 'This work item has been dismissed.';
  if (item.status === 'snoozed') return 'This work item is snoozed.';
  if (item.status === 'merged') return 'This work item was merged into another one.';
  return null;
}

export const UserStoryList = ({
  workItems,
  platform,
  projectId,
  runName,
  featureNames = {},
  reviewHref,
}: UserStoryListProps) => {
  const dispatch = useAppDispatch();
  const { selectedActions } = useAppSelector((state) => state.workItems);
  const { user, isAuthenticated } = useAppSelector((state) => state.auth);
  const { projects } = useAppSelector((state) => state.projects);
  const [currentProjectRole, setCurrentProjectRole] = useState<string | null>(null);

  const currentProject = projectId ? projects.find((p) => p.id === projectId) : null;
  const hasLinkedTracker = (currentProject?.externalLinks?.length ?? 0) > 0;
  const canManageAdminActions =
    !!projectId && (
      user?.isPlatformAdmin === true ||
      currentProjectRole === 'owner' ||
      currentProjectRole === 'admin'
    );

  const [editingItem, setEditingItem] = useState<WorkItem | null>(null);
  const [isEditDrawerOpen, setIsEditDrawerOpen] = useState(false);
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  /** When set, the delete modal targets this single row instead of the selection. */
  const [rowDeleteId, setRowDeleteId] = useState<string | null>(null);
  const [deleteLoading, setDeleteLoading] = useState(false);
  const [showIntegrationModal, setShowIntegrationModal] = useState(false);
  const [showReviewModal, setShowReviewModal] = useState(false);
  const [showQualityModal, setShowQualityModal] = useState(false);
  const [qualityReport, setQualityReport] = useState<QualityCheckResult | null>(null);
  const [qualityLoading, setQualityLoading] = useState(false);
  /** Items staged for the review/push flow (header multi-select or per-row push). */
  const [pushQueueItems, setPushQueueItems] = useState<WorkItem[]>([]);
  /** Push failure shown inside the review modal, which stays open until the push resolves. */
  const [pushError, setPushError] = useState<string | null>(null);
  const [pushInFlight, setPushInFlight] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const platformLabel = platform ? getProviderLabel(platform) : 'your tracker';

  // Drop selections of items that are no longer listed (deleted, other run).
  const itemIdsSignature = workItems.map((w) => w.id).join(',');
  useEffect(() => {
    dispatch(clearSelectedActions());
  }, [itemIdsSignature, dispatch]);

  useEffect(() => {
    let active = true;
    const loadCurrentRole = async () => {
      if (!projectId || !isAuthenticated) {
        if (active) setCurrentProjectRole(null);
        return;
      }
      try {
        // The caller's own project role is `role` on the project.
        const response = await apiRequest('get', endpoints.projects.detail(projectId));
        const role = response?.data?.role;
        if (active) setCurrentProjectRole(typeof role === 'string' ? role : null);
      } catch {
        if (active) setCurrentProjectRole(null);
      }
    };
    void loadCurrentRole();
    return () => {
      active = false;
    };
  }, [projectId, isAuthenticated]);

  const getSelectedItems = () => workItems.filter((item) => selectedActions.includes(item.id));

  const handleSelect = (item: WorkItem) => {
    if (selectBlockReason(item)) return;
    dispatch(toggleActionSelection(item.id));
  };

  const handleEdit = (item: WorkItem) => {
    setEditingItem(item);
    setIsEditDrawerOpen(true);
  };

  const handleSave = async (updated: WorkItem) => {
    if (!projectId) return;
    try {
      // Only the fields the drawer edits: PATCH rejects unknown keys.
      const saved = await workItemsApi.updateWorkItem(projectId, updated.id, {
        title: updated.title,
        description: updated.description,
        acceptanceCriteria: updated.acceptanceCriteria,
      });
      dispatch(upsertWorkItems([saved]));
      setIsEditDrawerOpen(false);
      setEditingItem(null);
    } catch (err) {
      alert(getApiErrorMessage(err, 'Failed to update the work item. Please try again.'));
    }
  };

  /** Push the staged items; throws with the reason so the review modal can show it. */
  const pushQueuedItems = async () => {
    const items = pushQueueItems.length > 0 ? pushQueueItems : getSelectedItems();
    if (!projectId || items.length === 0) return;
    let result;
    try {
      result = await workItemsApi.pushWorkItems(projectId, items.map((i) => i.id));
    } catch (err: any) {
      if (err?.apiCode === 'tracker_not_linked') {
        setShowReviewModal(false);
        setShowIntegrationModal(true);
      }
      throw new Error(getApiErrorMessage(err, 'Push failed. Please try again.'));
    }
    dispatch(upsertWorkItems(result.items));
    dispatch(deselectActions(result.items.filter(isPushed).map((i) => i.id)));
    if (result.failed > 0) {
      const firstError = result.items.find((i) => i.pushStatus === 'failed')?.pushError;
      throw new Error(
        `${result.failed} of ${items.length} item${items.length === 1 ? '' : 's'} failed to push` +
          (firstError ? `: ${firstError}` : '.'),
      );
    }
  };

  /** Server-side quality check, then the review modal (or the gate on issues). */
  const runPushPreflight = async (items: WorkItem[]) => {
    if (!projectId) return;
    if (!hasLinkedTracker) {
      setShowIntegrationModal(true);
      return;
    }
    setPushQueueItems(items);
    setQualityLoading(true);
    try {
      const report = await workItemsApi.checkWorkItemQuality(projectId, items.map((i) => i.id));
      setQualityReport(report);
      if (report.itemsWithIssues > 0) {
        setShowQualityModal(true);
        return;
      }
      setShowReviewModal(true);
    } catch (err) {
      setError(getApiErrorMessage(err, 'Quality check failed.'));
      setPushQueueItems([]);
    } finally {
      setQualityLoading(false);
    }
  };

  const handleRowDeleteClick = (item: WorkItem) => {
    setRowDeleteId(item.id);
    setShowDeleteModal(true);
  };

  const handleConfirmDelete = async () => {
    const toDelete = rowDeleteId ? [rowDeleteId] : [...selectedActions];
    if (toDelete.length === 0 || !projectId) {
      setShowDeleteModal(false);
      setRowDeleteId(null);
      return;
    }
    try {
      setDeleteLoading(true);
      const result = await workItemsApi.bulkDeleteWorkItems(projectId, toDelete);
      // Ids the server no longer has are gone either way.
      const gone = [...result.deleted, ...result.notFound];
      dispatch(removeWorkItems(gone));
      dispatch(deselectActions(gone));
      setShowDeleteModal(false);
      setRowDeleteId(null);
    } catch (err) {
      alert(getApiErrorMessage(err, 'Failed to delete work items. Please try again.'));
    } finally {
      setDeleteLoading(false);
    }
  };

  const sorted = sortWorkItemsByPriority(withCommentCount(workItems));
  const selectable = sorted.filter((item) => !selectBlockReason(item));
  const allSelected = selectable.length > 0 && selectable.every((item) => selectedActions.includes(item.id));
  const selectedCount = selectedActions.length;
  const busy = pushInFlight || qualityLoading;
  const sendLabel = busy
    ? qualityLoading
      ? 'Checking…'
      : 'Sending…'
    : selectedCount === 0
      ? 'Select items to send'
      : hasLinkedTracker
        ? `Send ${selectedCount} to ${platformLabel}`
        : `Send ${selectedCount}`;

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="text-[15px] text-zinc-900 dark:text-zinc-100">
          {workItems.length} work {workItems.length === 1 ? 'item' : 'items'}
        </div>
        {runName && <div className="text-xs text-zinc-500">from {runName}</div>}
        <div className="flex-1" />
        {reviewHref && (
          <Link href={reviewHref} className="text-sm text-zinc-500 transition hover:text-zinc-800 dark:hover:text-zinc-200">
            Review queue
          </Link>
        )}
        {canManageAdminActions && selectable.length > 0 && (
          <>
            <button
              type="button"
              onClick={() =>
                allSelected
                  ? dispatch(clearSelectedActions())
                  : selectable.forEach((item) => !selectedActions.includes(item.id) && dispatch(toggleActionSelection(item.id)))
              }
              className="text-sm text-zinc-500 transition hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200"
            >
              {allSelected ? 'Clear selection' : 'Select all'}
            </button>
            <button
              type="button"
              disabled={selectedCount === 0 || busy}
              onClick={() => void runPushPreflight(getSelectedItems())}
              className={`flex h-9 items-center rounded-lg px-4 text-sm font-medium transition ${
                selectedCount > 0 && !busy
                  ? 'bg-orange-500 text-zinc-950 hover:bg-orange-400'
                  : 'bg-zinc-100 text-zinc-400 dark:bg-zinc-800 dark:text-zinc-500'
              }`}
            >
              {sendLabel}
            </button>
          </>
        )}
      </div>

      {error && <p className="mt-3 text-sm text-red-600 dark:text-red-400">{error}</p>}

      <div className="mt-5 overflow-hidden rounded-xl bg-white ring-1 ring-zinc-200 dark:bg-transparent dark:ring-zinc-800">
        {sorted.map((item, i) => (
          <WorkItemRow
            key={item.id}
            item={item}
            first={i === 0}
            feature={(item.featureKey && featureNames[item.featureKey]) || item.category || ''}
            selected={selectedActions.includes(item.id)}
            selectable={canManageAdminActions && !selectBlockReason(item)}
            canManage={canManageAdminActions}
            onToggle={() => handleSelect(item)}
            onEdit={() => handleEdit(item)}
            onDelete={() => handleRowDeleteClick(item)}
          />
        ))}
      </div>

      <EditActionDrawer
        action={editingItem}
        isOpen={isEditDrawerOpen}
        onClose={() => {
          setIsEditDrawerOpen(false);
          setEditingItem(null);
        }}
        onSave={handleSave}
      />

      {showDeleteModal && (
        <DeleteWorkItemsModal
          workItemCount={rowDeleteId ? 1 : selectedActions.length}
          onConfirm={handleConfirmDelete}
          onCancel={() => { setShowDeleteModal(false); setRowDeleteId(null); }}
          loading={deleteLoading}
        />
      )}

      <DashboardIntegrationModal
        isOpen={showIntegrationModal}
        onClose={() => setShowIntegrationModal(false)}
        projectId={projectId || ''}
        initialPlatform={platform ?? null}
      />

      <WorkItemReviewModal
        isOpen={showReviewModal}
        onClose={() => {
          if (pushInFlight) return; // don't let the user walk away mid-push
          setShowReviewModal(false);
          setPushQueueItems([]);
          setPushError(null);
        }}
        onConfirm={async () => {
          setPushError(null);
          setPushInFlight(true);
          try {
            await pushQueuedItems();
            setShowReviewModal(false);
            setPushQueueItems([]);
          } catch (err) {
            setPushError(err instanceof Error ? err.message : String(err));
          } finally {
            setPushInFlight(false);
          }
        }}
        items={pushQueueItems}
        platformLabel={platformLabel}
        isSubmitting={pushInFlight}
        errorMessage={pushError}
      />

      <WorkItemQualityGateModal
        isOpen={showQualityModal}
        onClose={() => {
          setShowQualityModal(false);
          setPushQueueItems([]);
        }}
        onProceed={() => {
          setShowQualityModal(false);
          setShowReviewModal(true);
        }}
        report={qualityReport}
        allowProceed={!!qualityReport?.allowPushWithWarnings}
      />
    </div>
  );
};

const PRIORITY_CLASS: Record<string, string> = {
  critical: 'text-red-600 dark:text-red-400',
  high: 'text-red-600 dark:text-red-400',
  medium: 'text-amber-600 dark:text-amber-400',
  low: 'text-zinc-500',
};

const STATUS_LABEL: Partial<Record<WorkItem['status'], string>> = {
  dismissed: 'Dismissed',
  snoozed: 'Snoozed',
  merged: 'Merged',
};

interface WorkItemRowProps {
  item: WorkItem;
  first: boolean;
  feature: string;
  selected: boolean;
  selectable: boolean;
  canManage: boolean;
  onToggle: () => void;
  onEdit: () => void;
  onDelete: () => void;
}

function WorkItemRow({ item, first, feature, selected, selectable, canManage, onToggle, onEdit, onDelete }: WorkItemRowProps) {
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLButtonElement | null>(null);
  const priority = (item.priority ?? '').toLowerCase();
  const externalKey = item.external?.key || item.external?.id;

  return (
    <div
      className={`group flex items-center gap-4 px-4 py-3.5 transition hover:bg-zinc-50 sm:px-5 dark:hover:bg-[#111113] ${
        first ? '' : 'border-t border-zinc-200 dark:border-zinc-800/70'
      } ${selectable ? 'cursor-pointer' : ''}`}
      onClick={selectable ? onToggle : undefined}
      role={selectable ? 'checkbox' : undefined}
      aria-checked={selectable ? selected : undefined}
      tabIndex={selectable ? 0 : undefined}
      onKeyDown={(e) => {
        if (selectable && (e.key === ' ' || e.key === 'Enter')) {
          e.preventDefault();
          onToggle();
        }
      }}
    >
      <span className={selectable ? '' : 'invisible'}>
        <Check on={selected && selectable} />
      </span>
      <div className="min-w-0 flex-1">
        <div className="text-sm text-zinc-900 dark:text-zinc-100">{item.title}</div>
        {feature && <div className="mt-0.5 truncate text-xs text-zinc-500">{feature}</div>}
      </div>
      <span className={`hidden shrink-0 text-xs capitalize sm:inline ${PRIORITY_CLASS[priority] ?? 'text-zinc-500'}`}>{priority}</span>
      <span className="w-20 shrink-0 text-right sm:w-24">
        {isPushed(item) ? (
          item.external?.url ? (
            <a
              href={item.external.url}
              target="_blank"
              rel="noreferrer"
              onClick={(e) => e.stopPropagation()}
              className="font-mono text-xs text-[#0c66e4] hover:underline dark:text-[#4c9aff]"
            >
              {externalKey || 'Sent'}
            </a>
          ) : (
            <span className="font-mono text-xs text-[#0c66e4] dark:text-[#4c9aff]">{externalKey || 'Sent'}</span>
          )
        ) : item.pushStatus === 'failed' ? (
          <span className="text-xs text-red-600 dark:text-red-400" title={item.pushError ?? undefined}>
            Send failed
          </span>
        ) : (
          <span className="text-xs text-zinc-400 dark:text-zinc-600">{STATUS_LABEL[item.status] ?? 'Not sent'}</span>
        )}
      </span>
      {canManage && (
        <span className="w-6 shrink-0">
          {!isPushed(item) && (
            <button
              ref={menuRef}
              type="button"
              aria-label={`Actions for ${item.title}`}
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              onClick={(e) => {
                e.stopPropagation();
                setMenuOpen((o) => !o);
              }}
              onKeyDown={(e) => e.stopPropagation()}
              className={`grid h-6 w-6 place-items-center rounded-md text-zinc-400 transition hover:bg-zinc-200 hover:text-zinc-700 focus-visible:opacity-100 dark:text-zinc-500 dark:hover:bg-zinc-800 dark:hover:text-zinc-200 ${
                menuOpen ? 'opacity-100' : 'opacity-0 group-hover:opacity-100'
              }`}
            >
              <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
                <circle cx="3" cy="8" r="1.3" fill="currentColor" />
                <circle cx="8" cy="8" r="1.3" fill="currentColor" />
                <circle cx="13" cy="8" r="1.3" fill="currentColor" />
              </svg>
            </button>
          )}
        </span>
      )}
      {menuOpen && (
        <FloatingPanel
          anchorRef={menuRef}
          onClose={() => setMenuOpen(false)}
          role="menu"
          aria-label={`Actions for ${item.title}`}
          className="z-50 w-36 overflow-hidden rounded-lg bg-white py-1 text-sm shadow-[0_12px_32px_-8px_rgba(0,0,0,.18)] ring-1 ring-zinc-200 dark:bg-[#141416] dark:shadow-[0_12px_32px_-8px_rgba(0,0,0,.7)] dark:ring-zinc-800"
        >
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setMenuOpen(false);
              onEdit();
            }}
            className="block w-full px-3 py-1.5 text-left text-zinc-700 transition hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800/80"
          >
            Edit
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setMenuOpen(false);
              onDelete();
            }}
            className="block w-full px-3 py-1.5 text-left text-red-600 transition hover:bg-zinc-100 dark:text-red-400 dark:hover:bg-zinc-800/80"
          >
            Delete
          </button>
        </FloatingPanel>
      )}
    </div>
  );
}
