"use client";

import { useEffect, useMemo, useState } from "react";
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
import { Button } from '@/components/ui/button';
import {
  Edit,
  Trash2,
  Send,
  ChevronRight,
  Sparkles,
  CheckCircle,
} from 'lucide-react';
import { Badge } from "./badge";
import { Checkbox } from "./checkbox";
import { EditActionDrawer } from "./edit-action-drawer";
import apiRequest, { getApiErrorMessage } from "@/lib/apiRequest";
import { endpoints } from "@/lib/endpoints";
import { getRelatedInsightsForWorkItem } from "@/lib/insightTraceability";
import { getProviderLabel, type WorkProvider } from "@/lib/providers";
import * as workItemsApi from "@/lib/workItemsApi";
import { sortWorkItemsByPriority, workItemPriorityNumber } from "@/lib/workItemPrioritySort";
import type { QualityCheckResult, WorkItem } from "@/types/api";

interface UserStoryListProps {
  /** Work items of the displayed run's generation. */
  workItems: WorkItem[];
  /** The project's linked tracker (label only; the server picks the link). */
  platform?: WorkProvider;
  projectId?: string;
  isAnalyzing?: boolean;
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
}: UserStoryListProps) => {
  const dispatch = useAppDispatch();
  const { selectedActions } = useAppSelector((state) => state.workItems);
  const { analysisData } = useAppSelector((state) => state.analysis);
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
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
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

  const insightsList = useMemo(() => {
    const insights = analysisData?.insights;
    return Array.isArray(insights) ? insights.map(String).filter(Boolean) : [];
  }, [analysisData]);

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

  const relatedInsightsById = useMemo(() => {
    const map = new Map<string, string[]>();
    if (!insightsList.length) return map;
    for (const item of workItems) {
      const matches = getRelatedInsightsForWorkItem(insightsList, {
        id: item.id,
        title: item.title,
        description: item.description,
        tags: item.tags,
        featureArea: item.tags?.[0],
      });
      map.set(item.id, matches.map((match) => match.item));
    }
    return map;
  }, [workItems, insightsList]);

  const toggleExpanded = (id: string) => {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const renderRelatedInsights = (itemId: string) => {
    const related = relatedInsightsById.get(itemId) || [];
    if (related.length === 0) return null;
    return (
      <div className="flex flex-wrap gap-1">
        {related.slice(0, 2).map((insight, idx) => (
          <Badge key={`${itemId}-insight-${idx}`} variant="outline" className="text-xs">
            Insight: {insight}
          </Badge>
        ))}
      </div>
    );
  };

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

  const handleReviewClick = async () => {
    const selected = getSelectedItems();
    if (selected.length === 0) {
      alert("Please select work items to push");
      return;
    }
    await runPushPreflight(selected);
  };

  const handleRowPushClick = async (item: WorkItem) => {
    const reason = selectBlockReason(item);
    if (reason) {
      alert(reason);
      return;
    }
    await runPushPreflight([item]);
  };

  const handleDeleteSelected = () => {
    if (selectedActions.length === 0) {
      alert("Please select work items to delete");
      return;
    }
    setRowDeleteId(null);
    setShowDeleteModal(true);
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

  const getPriorityColor = (priority: string) => {
    switch (priority.toLowerCase()) {
      case "critical":
        return "bg-red-500 text-white";
      case "high":
        return "bg-orange-500 text-white";
      case "medium":
        return "bg-yellow-500 text-black";
      case "low":
        return "bg-green-500 text-white";
      default:
        return "bg-secondary text-secondary-foreground border border-border";
    }
  };

  if (workItems.length === 0) {
    return (
      <div className="text-center py-8">
        <div className="w-16 h-16 mx-auto mb-4 bg-secondary/60 rounded-full flex items-center justify-center">
          <Sparkles className="w-8 h-8 text-muted-foreground" />
        </div>
        <h3 className="text-lg font-medium text-foreground mb-2">No work items</h3>
        <p className="text-muted-foreground">Work items are generated from a finished analysis.</p>
      </div>
    );
  }

  const sortable = withCommentCount(workItems);
  const draftItems = sortWorkItemsByPriority(sortable.filter((item) => !selectBlockReason(item)));
  const pushedItems = sortWorkItemsByPriority(sortable.filter(isPushed));
  const snoozedItems = sortWorkItemsByPriority(sortable.filter((item) => !isPushed(item) && item.status === 'snoozed'));
  const dismissedItems = sortWorkItemsByPriority(sortable.filter((item) => !isPushed(item) && item.status === 'dismissed'));
  const isPushing = pushInFlight;

  const renderAccordionItem = (item: WorkItem, isSubmitted: boolean) => {
    const isExpanded = expandedIds[item.id] === true;
    const isSelected = selectedActions.includes(item.id);
    const blockReason = selectBlockReason(item);

    return (
      <div
        key={item.id}
        className={`rounded-xl border transition-all duration-200 ${
          isSubmitted
            ? 'border-emerald-500/20 bg-emerald-500/5'
            : isSelected
            ? 'border-saramsa-brand/30 bg-saramsa-brand/5'
            : 'border-border/60 bg-card/40'
        }`}
      >
        <div
          className="flex items-center gap-3 px-4 py-3 cursor-pointer select-none"
          onClick={() => toggleExpanded(item.id)}
        >
          {!isSubmitted ? (
            <Checkbox
              checked={isSelected}
              disabled={!!blockReason}
              title={blockReason ?? undefined}
              onCheckedChange={() => handleSelect(item)}
              onClick={(e) => e.stopPropagation()}
              className="shrink-0"
            />
          ) : (
            <CheckCircle className="w-4 h-4 text-emerald-500 shrink-0" />
          )}

          <ChevronRight
            className={`w-4 h-4 text-muted-foreground shrink-0 transition-transform duration-200 ${
              isExpanded ? 'rotate-90' : ''
            }`}
          />

          <span className="text-sm font-medium text-foreground truncate flex-1 min-w-0">
            {item.title}
          </span>

          {workItemPriorityNumber(item.priority) !== null && (
            <Badge
              className={`text-[10px] px-1.5 py-0 shrink-0 tabular-nums ${getPriorityColor(item.priority)}`}
              title={`Priority ${workItemPriorityNumber(item.priority)} (${item.priority}) — 1 is most urgent`}
            >
              {workItemPriorityNumber(item.priority)}
            </Badge>
          )}
          {item.type && (
            <Badge variant="outline" className="text-[10px] px-1.5 py-0 shrink-0">
              {item.type}
            </Badge>
          )}
          {isSubmitted && (
            <Badge className="text-[10px] px-1.5 py-0 bg-emerald-100 text-emerald-800 dark:bg-emerald-900 dark:text-emerald-300 shrink-0">
              Pushed
            </Badge>
          )}
          {item.pushStatus === 'failed' && (
            <Badge variant="destructive" className="text-[10px] px-1.5 py-0 shrink-0" title={item.pushError ?? undefined}>
              Push failed
            </Badge>
          )}

          {!isSubmitted && canManageAdminActions && (
            <div className="flex items-center gap-0.5 shrink-0" onClick={(e) => e.stopPropagation()}>
              <Button
                variant="ghost"
                size="sm"
                onClick={(e) => {
                  e.stopPropagation();
                  void handleRowPushClick(item);
                }}
                disabled={isPushing || qualityLoading}
                className="h-6 w-6 p-0 text-muted-foreground hover:text-saramsa-brand shrink-0"
                title="Push this work item"
              >
                <Send className="w-3.5 h-3.5" />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={(e) => {
                  e.stopPropagation();
                  handleEdit(item);
                }}
                className="h-6 w-6 p-0 text-muted-foreground hover:text-foreground shrink-0"
                title="Edit"
              >
                <Edit className="w-3.5 h-3.5" />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={(e) => {
                  e.stopPropagation();
                  handleRowDeleteClick(item);
                }}
                className="h-6 w-6 p-0 text-muted-foreground hover:text-destructive shrink-0"
                title="Delete this work item"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </Button>
            </div>
          )}
        </div>

        {isExpanded && (
          <div className="px-4 pb-4 pt-1 border-t border-border/40 space-y-3">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <p className="text-xs font-semibold text-muted-foreground mb-1">Description</p>
                <p className="text-sm text-foreground/80 leading-relaxed">
                  {item.description || 'No description.'}
                </p>
              </div>
              <div>
                <p className="text-xs font-semibold text-muted-foreground mb-1">Acceptance Criteria</p>
                <p className="text-sm text-foreground/80 leading-relaxed whitespace-pre-line">
                  {item.acceptanceCriteria || 'Not defined.'}
                </p>
              </div>
            </div>

            {item.tags && item.tags.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {item.tags.map((tag, i) => (
                  <span key={i} className="inline-flex items-center px-2 py-0.5 rounded-full text-xs bg-secondary/70 text-foreground">
                    {tag}
                  </span>
                ))}
              </div>
            )}

            {item.evidence?.length > 0 && (
              <div>
                <p className="text-xs font-semibold text-muted-foreground mb-1">
                  Evidence ({item.evidence.length})
                </p>
                <ul className="space-y-1">
                  {item.evidence.slice(0, 3).map((e) => (
                    <li key={e.feedbackItemId} className="text-xs text-foreground/70 italic">
                      &ldquo;{e.quote}&rdquo;
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {renderRelatedInsights(item.id)}

            {item.pushStatus === 'failed' && item.pushError && (
              <p className="text-xs text-destructive">Last push failed: {item.pushError}</p>
            )}

            {isSubmitted && (
              <div className="flex items-center gap-4 text-xs text-muted-foreground pt-1">
                {item.pushedAt && (
                  <span>Pushed {new Date(item.pushedAt).toLocaleDateString()}</span>
                )}
                {item.external?.key || item.external?.id ? (
                  <span>ID: {item.external.key || item.external.id}</span>
                ) : null}
                {item.external?.url && (
                  <Button
                    variant="link"
                    size="sm"
                    onClick={() => window.open(item.external!.url!, '_blank')}
                    className="text-xs text-emerald-600 dark:text-emerald-400 h-auto p-0"
                  >
                    <Send className="w-3 h-3 mr-1" />
                    View in {item.external.provider ? getProviderLabel(item.external.provider as WorkProvider) : platformLabel}
                  </Button>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-4">
      {error && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-xl p-3">
          <p className="text-red-600 dark:text-red-400 text-sm">{error}</p>
        </div>
      )}

      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <h3 className="text-lg font-semibold text-foreground">Work Items</h3>
          <span className="text-xs text-muted-foreground">
            {draftItems.length} draft
            {pushedItems.length > 0 ? `, ${pushedItems.length} pushed` : ''}
            {dismissedItems.length > 0 ? `, ${dismissedItems.length} dismissed` : ''}
            {snoozedItems.length > 0 ? `, ${snoozedItems.length} snoozed` : ''}
          </span>
        </div>
        <div className="flex items-center gap-2">
          {selectedActions.length > 0 && (
            <span className="text-xs text-muted-foreground mr-1">{selectedActions.length} selected</span>
          )}
          {canManageAdminActions && (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={handleDeleteSelected}
                disabled={selectedActions.length === 0}
                className="text-red-600 border-red-200 hover:bg-red-50 dark:text-red-400 dark:border-red-800 dark:hover:bg-red-900/20 h-8 text-xs"
              >
                <Trash2 className="w-3.5 h-3.5 mr-1" />
                Delete selected
              </Button>
              <Button
                size="sm"
                onClick={handleReviewClick}
                disabled={selectedActions.length === 0 || isPushing || qualityLoading}
                className="bg-gradient-to-r from-saramsa-gradient-from to-saramsa-gradient-to hover:from-saramsa-brand-hover hover:to-saramsa-gradient-to text-white h-8 text-xs px-3"
              >
                {isPushing || qualityLoading ? (
                  <div className="flex items-center gap-1.5">
                    <div className="w-3 h-3 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    <span>{qualityLoading ? 'Checking...' : 'Pushing...'}</span>
                  </div>
                ) : (
                  <div className="flex items-center gap-1.5">
                    <Send className="w-3.5 h-3.5" />
                    <span>{hasLinkedTracker ? 'Review & Push' : 'Configure & Push'}</span>
                  </div>
                )}
              </Button>
            </>
          )}
        </div>
      </div>

      {draftItems.length > 0 && (
        <div className="space-y-1.5">
          {draftItems.map((item) => renderAccordionItem(item, false))}
        </div>
      )}

      {pushedItems.length > 0 && (
        <div className="space-y-1.5 pt-2">
          <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
            Pushed to {platformLabel}
          </p>
          {pushedItems.map((item) => renderAccordionItem(item, true))}
        </div>
      )}

      {snoozedItems.length > 0 && (
        <div className="space-y-1.5 pt-2 opacity-60">
          <p className="text-xs font-semibold text-amber-500 uppercase tracking-wider">
            Snoozed ({snoozedItems.length})
          </p>
          {snoozedItems.map((item) => renderAccordionItem(item, true))}
        </div>
      )}

      {dismissedItems.length > 0 && (
        <div className="space-y-1.5 pt-2 opacity-40">
          <p className="text-xs font-semibold text-red-400 uppercase tracking-wider">
            Dismissed ({dismissedItems.length})
          </p>
          {dismissedItems.map((item) => renderAccordionItem(item, true))}
        </div>
      )}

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
