"use client";

import { useEffect, useRef, useState, useMemo } from "react";
import { useDispatch, useSelector } from "react-redux";
import type { AppDispatch, RootState } from "@/store/store";
import {
  fetchSlackChannels,
  fetchFeedbackSources,
  createFeedbackSource,
  deleteFeedbackSource,
  syncFeedbackSource,
} from "@/store/features/integrations/integrationsSlice";
import {
  fetchAnalysisHistory,
  setSelectedAnalysisId,
} from "@/store/features/analysis/analysisSlice";
import { apiRequest, getApiErrorMessage } from "@/lib/apiRequest";
import { endpoints } from "@/lib/endpoints";
import type { AnalysisRun, FeedbackSource } from "@/types/api";
import {
  MessageSquare,
  Search,
  Hash,
  Lock,
  Users,
  RefreshCw,
  Check,
  Loader2,
  Pencil,
  X,
} from "lucide-react";
import { Button } from "../button";
import { Input } from "../input";

interface SlackChannelPanelProps {
  projectId: string;
  slackAccountId: string;
  slackDisplayName: string | null;
}

const SYNC_POLL_INTERVAL_MS = 2000;
const SYNC_TIMEOUT_MS = 5 * 60 * 1000;

export function SlackChannelPanel({
  projectId,
  slackAccountId,
  slackDisplayName,
}: SlackChannelPanelProps) {
  const dispatch = useDispatch<AppDispatch>();
  const {
    slackChannels,
    feedbackSources,
    fetchingChannels,
    fetchingSources,
    creatingSource,
    syncingSource,
  } = useSelector((state: RootState) => state.integrations);

  const [selectedChannels, setSelectedChannels] = useState<
    Map<string, string>
  >(new Map());
  const [searchTerm, setSearchTerm] = useState("");
  const [isEditing, setIsEditing] = useState(false);
  const [syncTriggered, setSyncTriggered] = useState(false);
  const [syncInProgress, setSyncInProgress] = useState(false);
  const [syncStatusText, setSyncStatusText] = useState<string | null>(null);

  // A source is one Slack channel of this project.
  const slackSources = useMemo(
    () =>
      feedbackSources.filter(
        (s) => s.provider === "slack" && s.integrationAccountId === slackAccountId
      ),
    [feedbackSources, slackAccountId]
  );
  const hasSources = slackSources.length > 0;

  const isSyncing =
    syncInProgress || slackSources.some((s) => syncingSource[s.id]);

  useEffect(() => {
    if (slackAccountId) {
      dispatch(fetchSlackChannels({ accountId: slackAccountId }));
    }
  }, [dispatch, slackAccountId]);

  useEffect(() => {
    if (projectId) {
      dispatch(fetchFeedbackSources({ projectId }));
    }
  }, [dispatch, projectId]);

  // Pre-select the linked channels when editing
  useEffect(() => {
    if (isEditing) {
      const map = new Map<string, string>();
      for (const source of slackSources) {
        map.set(source.channelId, source.channelName);
      }
      setSelectedChannels(map);
    }
  }, [isEditing, slackSources]);

  const filteredChannels = useMemo(() => {
    if (!searchTerm) return slackChannels;
    const term = searchTerm.toLowerCase();
    return slackChannels.filter((ch) => ch.name.toLowerCase().includes(term));
  }, [slackChannels, searchTerm]);

  const toggleChannel = (id: string, name: string) => {
    setSelectedChannels((prev) => {
      const next = new Map(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.set(id, name);
      }
      return next;
    });
  };

  // Guards against running after unmount: the sync poll can loop for minutes.
  const isMountedRef = useRef(true);
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  /**
   * Wait until a queued sync finished: the source's `lastSyncedAt` or
   * `lastSyncError` changes from what it was before the sync started.
   */
  const waitForSync = async (before: FeedbackSource): Promise<FeedbackSource | null> => {
    const startedAt = Date.now();
    while (Date.now() - startedAt < SYNC_TIMEOUT_MS) {
      if (!isMountedRef.current) return null;
      await new Promise((resolve) => setTimeout(resolve, SYNC_POLL_INTERVAL_MS));
      const res = await apiRequest("get", endpoints.feedback.source(projectId, before.id));
      const current = res.data as FeedbackSource;
      if (
        current.lastSyncedAt !== before.lastSyncedAt ||
        (current.lastSyncError && current.lastSyncError !== before.lastSyncError)
      ) {
        return current;
      }
    }
    return null;
  };

  /**
   * Sync each channel's messages into its dataset, then start one analysis
   * run per synced dataset (a sync no longer starts an analysis on its own).
   */
  const startSyncAndTrack = async (sources: FeedbackSource[]) => {
    if (sources.length === 0) return;
    setSyncTriggered(true);
    setSyncInProgress(true);
    setSyncStatusText("Syncing Slack feedback...");
    try {
      const synced: FeedbackSource[] = [];
      const errors: string[] = [];
      for (const source of sources) {
        const syncResult = await dispatch(syncFeedbackSource({ projectId, sourceId: source.id }));
        if (!syncFeedbackSource.fulfilled.match(syncResult)) {
          errors.push(`#${source.channelName}: ${syncResult.payload || "failed to start sync"}`);
          continue;
        }
        const after = await waitForSync(source);
        if (!isMountedRef.current) return;
        if (!after) {
          errors.push(`#${source.channelName}: sync timed out`);
        } else if (after.lastSyncError && after.lastSyncedAt === source.lastSyncedAt) {
          errors.push(`#${source.channelName}: ${after.lastSyncError}`);
        } else {
          synced.push(after);
        }
      }

      dispatch(fetchFeedbackSources({ projectId }));

      if (synced.length === 0) {
        setSyncStatusText(errors.join("; ") || "Slack sync failed.");
        return;
      }

      setSyncStatusText("Sync complete. Starting analysis...");
      let lastRunId: string | null = null;
      for (const source of synced) {
        try {
          const res = await apiRequest("post", endpoints.analysisRuns.create(projectId), {
            datasetId: source.datasetId,
          });
          lastRunId = (res.data as AnalysisRun).id;
        } catch (error) {
          errors.push(`#${source.channelName}: ${getApiErrorMessage(error, "analysis failed to start")}`);
        }
      }

      if (!isMountedRef.current) return;
      await dispatch(fetchAnalysisHistory({ projectId }));
      if (lastRunId) {
        dispatch(setSelectedAnalysisId(lastRunId));
      }
      setSyncStatusText(
        errors.length > 0
          ? `Analysis started. Some channels failed: ${errors.join("; ")}`
          : "Analysis started."
      );
      if (typeof window !== "undefined") {
        const target = document.getElementById("analysis-results-section");
        if (target) {
          target.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      }
    } catch (error) {
      setSyncStatusText(getApiErrorMessage(error, "Slack sync/analysis failed."));
    } finally {
      setSyncInProgress(false);
    }
  };

  const handleSaveAndSync = async () => {
    const selectedIds = new Set(selectedChannels.keys());

    // A source holds one channel: drop deselected channels, add new ones.
    for (const source of slackSources) {
      if (!selectedIds.has(source.channelId)) {
        await dispatch(deleteFeedbackSource({ projectId, sourceId: source.id }));
      }
    }

    const kept = slackSources.filter((s) => selectedIds.has(s.channelId));
    const linkedIds = new Set(kept.map((s) => s.channelId));
    const created: FeedbackSource[] = [];
    for (const [channelId, channelName] of Array.from(selectedChannels.entries())) {
      if (linkedIds.has(channelId)) continue;
      const result = await dispatch(
        createFeedbackSource({
          projectId,
          integrationAccountId: slackAccountId,
          channelId,
          channelName,
        })
      );
      if (createFeedbackSource.fulfilled.match(result)) {
        created.push(result.payload);
      } else {
        setSyncTriggered(true);
        setSyncStatusText(result.payload || `Failed to link #${channelName}.`);
      }
    }

    setIsEditing(false);
    setSelectedChannels(new Map());
    await startSyncAndTrack([...kept, ...created]);
  };

  const handleSyncNow = async () => {
    await startSyncAndTrack(slackSources);
  };

  const isLoading = fetchingChannels || fetchingSources;

  // Loading state
  if (isLoading) {
    return (
      <section id="slack-channel-panel" className="space-y-3 py-2">
        <div className="border rounded-2xl px-4 sm:px-5 py-3 sm:py-3.5 bg-background/40 border-border/60">
          <div className="flex items-center gap-4 animate-pulse">
            <div className="w-9 h-9 rounded-lg bg-muted" />
            <div className="flex-1 space-y-2">
              <div className="h-4 bg-muted rounded w-1/3" />
              <div className="h-3 bg-muted rounded w-1/2" />
            </div>
          </div>
        </div>
      </section>
    );
  }

  // Sources exist — show status
  if (hasSources && !isEditing) {
    const lastSynced = slackSources
      .map((s) => s.lastSyncedAt)
      .filter((t): t is string => !!t)
      .sort()
      .pop();
    const lastError = slackSources.find((s) => s.lastSyncError)?.lastSyncError;
    const channels = slackSources.map((s) => ({ id: s.channelId, name: s.channelName }));

    return (
      <section id="slack-channel-panel" className="space-y-3 py-2">
        <div className="border rounded-2xl px-4 sm:px-5 py-3 sm:py-3.5 bg-background/40 border-border/60">
          <div className="flex items-start gap-4">
            <div className="w-9 h-9 rounded-lg border border-border/60 bg-secondary/50 flex items-center justify-center shrink-0">
              <MessageSquare className="w-4 h-4 text-saramsa-brand" />
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium text-foreground">
                Slack Feedback Channels
                {slackDisplayName && (
                  <span className="text-muted-foreground font-normal">
                    {" "}
                    &middot; {slackDisplayName}
                  </span>
                )}
              </p>
              <div className="flex flex-wrap gap-1.5 mt-2">
                {channels.map((ch) => (
                  <span
                    key={ch.id}
                    className="inline-flex items-center gap-1 px-2 py-0.5 text-xs font-medium rounded-full bg-saramsa-brand/10 text-saramsa-brand border border-saramsa-brand/20"
                  >
                    <Hash className="w-3 h-3" />
                    {ch.name}
                  </span>
                ))}
              </div>
              <p className="text-xs text-muted-foreground mt-2">
                {syncTriggered && syncStatusText
                  ? syncStatusText
                  : lastError
                  ? `Last sync failed: ${lastError}`
                  : lastSynced
                  ? `Last synced: ${new Date(lastSynced).toLocaleString()}`
                  : "Not yet synced"}
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <Button
                variant="outline"
                size="sm"
                className="border-border/60 hover:bg-accent/60"
                onClick={() => setIsEditing(true)}
                title="Edit channels"
              >
                <Pencil className="w-3.5 h-3.5" />
              </Button>
              <Button
                variant="saramsa"
                size="sm"
                onClick={handleSyncNow}
                disabled={isSyncing}
              >
                {isSyncing ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <RefreshCw className="w-4 h-4" />
                )}
                Sync and Analyse
              </Button>
            </div>
          </div>
        </div>
      </section>
    );
  }

  // Channel picker mode (no source yet, or editing)
  return (
    <section id="slack-channel-panel" className="space-y-3 py-2">
      <div className="border rounded-2xl px-4 sm:px-5 py-3 sm:py-3.5 bg-background/40 border-border/60 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg border border-border/60 bg-secondary/50 flex items-center justify-center shrink-0">
              <MessageSquare className="w-4 h-4 text-saramsa-brand" />
            </div>
            <div>
              <p className="text-sm font-medium text-foreground">
                {isEditing ? "Edit Slack Channels" : "Choose Slack Channels"}
              </p>
              <p className="text-xs text-muted-foreground">
                Select channels to sync feedback and analyse
              </p>
            </div>
          </div>
          {isEditing && (
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              onClick={() => {
                setIsEditing(false);
                setSelectedChannels(new Map());
              }}
            >
              <X className="w-4 h-4 text-muted-foreground" />
            </Button>
          )}
        </div>

        {/* Search */}
        <div className="relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <Input
            type="text"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder="Search channels..."
            className="w-full pl-9 pr-3 py-2 text-sm border border-border/60 rounded-xl bg-background/80 text-foreground placeholder:text-muted-foreground"
          />
        </div>

        {/* Channel list */}
        <div className="max-h-48 overflow-y-auto border border-border/60 rounded-xl">
          {filteredChannels.length === 0 ? (
            <div className="text-center py-6">
              <p className="text-sm text-muted-foreground">
                {searchTerm ? "No channels found" : "No channels available"}
              </p>
            </div>
          ) : (
            <div className="divide-y divide-border/40">
              {filteredChannels.map((ch) => {
                const isSelected = selectedChannels.has(ch.id);
                return (
                  <button
                    key={ch.id}
                    type="button"
                    onClick={() => toggleChannel(ch.id, ch.name)}
                    className={`w-full flex items-center gap-3 px-3 py-2 text-left transition-colors hover:bg-accent/60 ${
                      isSelected ? "bg-saramsa-brand/5" : ""
                    }`}
                  >
                    <div
                      className={`w-4 h-4 rounded border flex items-center justify-center shrink-0 transition-colors ${
                        isSelected
                          ? "bg-saramsa-brand border-saramsa-brand"
                          : "border-border/80"
                      }`}
                    >
                      {isSelected && (
                        <Check className="w-3 h-3 text-white" />
                      )}
                    </div>
                    {ch.isPrivate ? (
                      <Lock className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                    ) : (
                      <Hash className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                    )}
                    <span className="text-sm text-foreground flex-1 truncate">
                      {ch.name}
                    </span>
                    <span className="text-xs text-muted-foreground flex items-center gap-1 shrink-0">
                      <Users className="w-3 h-3" />
                      {ch.memberCount}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Selected count + save button */}
        <div className="flex items-center justify-between pt-1">
          <p className="text-xs text-muted-foreground">
            {selectedChannels.size} channel
            {selectedChannels.size !== 1 ? "s" : ""} selected
          </p>
          <Button
            variant="saramsa"
            size="sm"
            onClick={handleSaveAndSync}
            disabled={selectedChannels.size === 0 || creatingSource || syncInProgress}
          >
            {creatingSource || syncInProgress ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <RefreshCw className="w-4 h-4" />
            )}
            Save, Sync and Analyse
          </Button>
        </div>
      </div>
    </section>
  );
}
