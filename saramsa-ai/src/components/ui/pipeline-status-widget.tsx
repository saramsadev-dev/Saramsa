"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSelector } from "react-redux";
import type { RootState } from "@/store/rootReducer";
import { apiRequest } from "@/lib/apiRequest";
import { getValidAccessToken } from "@/lib/auth";
import { endpoints } from "@/lib/endpoints";
import type { AnalysisRunStatus, AnalysisRunSummary, Page } from "@/types/api";
import { usePathname, useRouter } from "next/navigation";
import { AlertCircle, CheckCircle2, ChevronDown, GitBranch, Loader2 } from 'lucide-react';
import { cn } from "./utils";
import { useVisiblePolling } from "@/lib/useVisiblePolling";

type StageStatus = "idle" | "pending" | "running" | "success" | "error" | "partial" | "cancelled";

type TaskItem = {
  id: string;
  // The analysis run id the tile navigates to.
  analysisId?: string | null;
  label: string;
  detail: string;
  status: StageStatus;
  statusLabel?: string;
  statusTone?: string;
  project_id?: string | null;
  pipelineHealth?: {
    status?: string;
    errors?: Record<string, string>;
  };
  commentCount?: number | null;
  durationSeconds?: number | null;
  updatedAt: number;
};

const statusCopy: Record<StageStatus, { label: string; tone: string }> = {
  idle: { label: "Idle", tone: "text-muted-foreground" },
  pending: { label: "Queued", tone: "text-amber-600" },
  running: { label: "Processing", tone: "text-sky-600" },
  success: { label: "Done", tone: "text-emerald-600" },
  error: { label: "Failed", tone: "text-rose-600" },
  partial: { label: "Partial", tone: "text-amber-600" },
  cancelled: { label: "Cancelled", tone: "text-muted-foreground" },
};

const activeRank: Record<StageStatus, number> = {
  running: 4,
  pending: 3,
  error: 2,
  partial: 1,
  success: 1,
  cancelled: 1,
  idle: 0,
};

const dedupeTasks = (items: TaskItem[]) => {
  const byId = new Map<string, TaskItem>();
  for (const item of items) {
    const existing = byId.get(item.id);
    if (
      !existing ||
      activeRank[item.status] > activeRank[existing.status] ||
      (activeRank[item.status] === activeRank[existing.status] && item.updatedAt >= existing.updatedAt)
    ) {
      byId.set(item.id, item);
    }
  }
  return Array.from(byId.values());
};

export function PipelineStatusWidget() {
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const projectId = useSelector(
    (state: RootState) => state.analysis.projectId
  );
  const currentProject = useSelector(
    (state: RootState) => state.projects.currentProject
  );
  const [apiTasks, setApiTasks] = useState<TaskItem[]>([]);
  const activeProjectId = currentProject?.id ?? projectId ?? null;

  const projectRef = useRef(activeProjectId);

  const refreshRuns = useCallback(async () => {
    if (!activeProjectId) return;
    const projectAtStart = activeProjectId;

    const STATUS_MAP: Record<AnalysisRunStatus, StageStatus> = {
      queued: "pending",
      running: "running",
      completed: "success",
      partial: "partial",
      failed: "error",
      cancelled: "cancelled",
    };

    const mapRun = (run: AnalysisRunSummary): TaskItem => {
      const durationSeconds =
        run.startedAt && run.completedAt
          ? (new Date(run.completedAt).getTime() - new Date(run.startedAt).getTime()) / 1000
          : null;
      return {
        id: run.id,
        analysisId: run.id,
        label: run.name || `Analysis #${run.displayNumber}`,
        detail: "Sentiment + synthesis pipeline",
        status: STATUS_MAP[run.status] ?? "pending",
        project_id: run.projectId,
        pipelineHealth: run.error ? { status: run.status, errors: { error: run.error } } : undefined,
        commentCount: run.progress?.itemsTotal ?? null,
        durationSeconds,
        updatedAt: new Date(run.updatedAt).getTime() || Date.now(),
      };
    };

    const fetchTasks = async () => {
      try {
        if (!getValidAccessToken()) return;
        const response = await apiRequest(
          "get",
          endpoints.analysisRuns.list(activeProjectId),
          { limit: 15 },
        );
        const page = response.data as Page<AnalysisRunSummary> | undefined;
        if (projectRef.current !== projectAtStart || !Array.isArray(page?.items)) return;
        setApiTasks(dedupeTasks(page.items.map(mapRun)));
      } catch {
        // Keep the last known list
      }
    };

    await fetchTasks();
  }, [activeProjectId]);

  useEffect(() => {
    projectRef.current = activeProjectId;
    if (!activeProjectId) setApiTasks([]);
  }, [activeProjectId]);

  // Poll quickly only while a run is queued or running; never in a hidden tab
  // (every request wakes the database, which otherwise scales to zero).
  const hasActiveRuns = apiTasks.some((t) => t.status === "running" || t.status === "pending");
  useVisiblePolling(refreshRuns, hasActiveRuns ? 30_000 : 5 * 60_000, Boolean(activeProjectId));

  useEffect(() => {
    if (typeof document === "undefined") return;

    const syncDrawerState = () => {
      setIsDrawerOpen(document.body.getAttribute("data-edit-drawer-open") === "true");
    };

    syncDrawerState();
    const observer = new MutationObserver(syncDrawerState);
    observer.observe(document.body, {
      attributes: true,
      attributeFilter: ["data-edit-drawer-open"],
    });

    return () => observer.disconnect();
  }, []);
  
  const filteredApiTasks = activeProjectId
    ? apiTasks.filter((t: TaskItem) => t.project_id === activeProjectId)
    : apiTasks;
  const taskSource = filteredApiTasks;
  const dedupedTaskSource = dedupeTasks(taskSource);
  const activeTasks = dedupedTaskSource.filter(
    (task) => task.status === "pending" || task.status === "running"
  );
  const historyTasks = dedupedTaskSource.filter(
    (task) => task.status !== "pending" && task.status !== "running"
  );
  const visibleHistoryTasks = historyTasks.slice(0, 3);
  const visibleTasks = [...activeTasks, ...visibleHistoryTasks];

  const buildHealthTooltip = (task: TaskItem) => {
    const errors = task.pipelineHealth?.errors;
    if (!errors) return undefined;
    const entries = Object.entries(errors);
    if (!entries.length) return undefined;
    return entries.map(([key, value]) => `${key}: ${value}`).join(" | ");
  };

  const statusLabelForTask = (task: TaskItem) =>
    task.statusLabel ?? statusCopy[task.status].label;
  const statusToneForTask = (task: TaskItem) =>
    task.statusTone ?? statusCopy[task.status].tone;
  const statusIconForTask = (task: TaskItem) => {
    if (task.status === "running") return <Loader2 className="h-4 w-4 animate-spin text-sky-600" />;
    if (task.status === "pending") return <Loader2 className="h-4 w-4 text-amber-600" />;
    if (task.status === "success") return <CheckCircle2 className="h-4 w-4 text-emerald-600" />;
    if (task.status === "partial") return <AlertCircle className="h-4 w-4 text-amber-600" />;
    if (task.status === "error") return <AlertCircle className="h-4 w-4 text-rose-600" />;
    return <div className="h-2.5 w-2.5 rounded-full bg-muted-foreground/50" />;
  };
  const handleTaskClick = (task: TaskItem) => {
    // No result to open yet (still running / only a Celery task_id). Routing to a
    // non-fetchable id would 404, so just leave the tile non-navigable.
    if (!pathname || !task.analysisId) return;
    const segments = pathname.split("/").filter(Boolean);
    if (segments[0] !== "projects" || !segments[1]) return;
    const projectIdSegment = segments[1];
    setOpen(false);
    router.push(`/projects/${projectIdSegment}/dashboard/?analysisId=${encodeURIComponent(task.analysisId)}`);
  };
  const formatTaskMeta = (task: TaskItem) => {
    const parts: string[] = [];
    if (typeof task.commentCount === "number") {
      parts.push(`${task.commentCount} comments`);
    }
    if (typeof task.durationSeconds === "number") {
      const minutes = Math.max(1, Math.round(task.durationSeconds / 60));
      parts.push(`${minutes} min`);
    }
    return parts.join(" · ");
  };

  if (isDrawerOpen) {
    return null;
  }

  return (
    <div className="pipeline-status-widget-fab fixed bottom-6 right-6 z-[100]">
      {open && (
        <div className="absolute bottom-20 right-0 w-[380px] rounded-2xl border border-border/70 bg-background/95 p-4 shadow-[0_24px_60px_-30px_rgba(15,23,42,0.6)] backdrop-blur">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-xs uppercase tracking-[0.3em] text-muted-foreground">
                Pipeline Status
              </p>
            </div>
            <button
              className="rounded-full border border-border/60 p-1 text-muted-foreground transition hover:text-foreground"
              onClick={() => setOpen(false)}
              aria-label="Collapse pipeline status"
            >
              <ChevronDown className="h-4 w-4" />
            </button>
          </div>

          <div className="mt-2">
            <div className="mt-2 flex flex-wrap items-center gap-3 text-muted-foreground">
            </div>
          </div>

          <div className="mt-3">
            <div className="flex items-center justify-between text-xs uppercase tracking-[0.3em] text-muted-foreground">
              <span>Tasks</span>
              <span>{visibleTasks.length}</span>
            </div>

            <div className="mt-3 space-y-2">
              {visibleTasks.length === 0 ? (
                <div className="rounded-xl border border-dashed border-border/60 px-3 py-3 text-xs text-muted-foreground">
                  No tasks yet.
                </div>
              ) : (
                visibleTasks.map((task) => (
                  <div
                    key={task.id}
                    className={cn(
                      "flex items-center gap-3 rounded-xl border border-border/50 bg-muted/30 px-3 py-2 transition",
                      task.analysisId ? "cursor-pointer hover:bg-muted/50" : "cursor-default"
                    )}
                    onClick={() => handleTaskClick(task)}
                  >
                    <div className="flex-shrink-0">
                      {statusIconForTask(task)}
                    </div>
                    <div className="flex-1">
                      <p className="text-sm font-semibold text-foreground">
                        {task.label}
                      </p>
                    </div>
                    <div className="text-right">
                      <p className={cn("text-[11px] font-medium", statusToneForTask(task))}>
                        {statusLabelForTask(task)}
                      </p>
                      {formatTaskMeta(task) && (
                        <p className="text-[11px] text-muted-foreground" title={buildHealthTooltip(task)}>
                          {formatTaskMeta(task)}
                        </p>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      <div className="flex flex-col items-end">
        <button
          onClick={() => setOpen((value) => !value)}
          className={cn(
            "group relative flex h-14 w-14 cursor-pointer items-center justify-center rounded-full",
            "bg-saramsa-brand text-white hover:bg-saramsa-brand-hover",
            "shadow-[0_18px_40px_-20px_rgba(255,137,33,0.55)]",
            "transition hover:-translate-y-0.5 hover:shadow-[0_24px_55px_-24px_rgba(15,23,42,0.8)]"
          )}
          aria-label="Toggle pipeline status"
        >
          <GitBranch className="h-5 w-5" />
        </button>
      </div>
    </div>
  );
}
