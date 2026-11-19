"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useDispatch, useSelector } from "react-redux";
import type { AppDispatch, RootState } from "@/store/store";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiRequest, getApiErrorMessage } from "@/lib/apiRequest";
import { endpoints } from "@/lib/endpoints";
import type { ApiProject, Page, ProjectExternalLink, ProjectMember } from "@/types/api";
import { decryptProjectId, isValidEncryptedId, encryptProjectId } from "@/lib/encryption";
import { fetchFeedbackSources, fetchIntegrationAccounts } from "@/store/features/integrations/integrationsSlice";
import { TRACKERS, isTracker } from "@/components/projects/trackers";
import { shortDate } from "@/components/ui/dashboard/ProjectOverview";
import { ArrowLeft, Loader2 } from 'lucide-react';

type AssignableRole = "viewer" | "editor" | "admin";

const WORKSPACE_INTEGRATIONS_HREF = "/settings?tab=integrations";
const sectionTitle = "text-sm font-medium text-zinc-900 dark:text-zinc-100";
const rows = "mt-3 divide-y divide-zinc-200 border-y border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800";
const row = "flex items-center gap-4 py-3";
const rowTitle = "text-sm text-zinc-900 dark:text-zinc-100";
const rowSub = "mt-0.5 text-xs text-zinc-500";
const textLink =
  "shrink-0 text-sm text-zinc-700 underline underline-offset-2 hover:text-zinc-950 dark:text-zinc-300 dark:hover:text-white";

export default function ProjectSettingsPage() {
  const params = useParams();
  const router = useRouter();
  const dispatch = useDispatch<AppDispatch>();
  const { accounts, feedbackSources } = useSelector((state: RootState) => state.integrations);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [roles, setRoles] = useState<ProjectMember[]>([]);
  const [currentRole, setCurrentRole] = useState<string | null>(null);
  const [externalLinks, setExternalLinks] = useState<ProjectExternalLink[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newUserId, setNewUserId] = useState("");
  const [newRole, setNewRole] = useState<AssignableRole>("viewer");

  useEffect(() => {
    const encryptedId = params.id as string;
    if (!encryptedId) {
      setError("No project ID provided");
      setLoading(false);
      return;
    }

    try {
      if (isValidEncryptedId(encryptedId)) {
        setProjectId(decryptProjectId(encryptedId));
      } else {
        setProjectId(encryptedId);
      }
    } catch (err) {
      console.error("Failed to decrypt project ID:", err);
      setError("Invalid project ID");
      setLoading(false);
    }
  }, [params.id]);

  const fetchRoles = async (resolvedProjectId: string) => {
    setLoading(true);
    setError(null);
    try {
      const [membersRes, projectRes] = await Promise.all([
        apiRequest("get", endpoints.projects.members(resolvedProjectId)),
        apiRequest("get", endpoints.projects.detail(resolvedProjectId)),
      ]);
      setRoles((membersRes.data as Page<ProjectMember>).items);
      setCurrentRole((projectRes.data as ApiProject).role || null);
      setExternalLinks((projectRes.data as ApiProject).externalLinks ?? []);
    } catch (err) {
      setError(getApiErrorMessage(err, "Failed to load roles."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!projectId) return;
    fetchRoles(projectId);
    dispatch(fetchIntegrationAccounts());
    dispatch(fetchFeedbackSources({ projectId }));
  }, [projectId, dispatch]);

  const handleSaveRole = async () => {
    if (!projectId) return;
    if (!newUserId.trim()) {
      setError("User ID is required.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await apiRequest("put", endpoints.projects.member(projectId, newUserId.trim()), { role: newRole });
      setNewUserId("");
      await fetchRoles(projectId);
    } catch (err: any) {
      setError(getApiErrorMessage(err, "Failed to update role."));
    } finally {
      setSaving(false);
    }
  };

  const handleRemoveRole = async (userId: string) => {
    if (!projectId) return;
    setSaving(true);
    setError(null);
    try {
      await apiRequest("delete", endpoints.projects.member(projectId, userId));
      await fetchRoles(projectId);
    } catch (err: any) {
      setError(getApiErrorMessage(err, "Failed to remove role."));
    } finally {
      setSaving(false);
    }
  };

  const backToDashboard = () => {
    if (!projectId) {
      router.push("/projects/");
      return;
    }
    try {
      const encrypted = encryptProjectId(projectId);
      router.push(`/projects/${encrypted}/dashboard/`);
    } catch (err) {
      router.push(`/projects/${projectId}/dashboard/`);
    }
  };

  // The API lists the owner first.
  const sortedRoles = useMemo(() => roles, [roles]);

  const slackConnected = accounts.some((a) => a.provider === "slack");
  const slackChannels = feedbackSources.filter((s) => s.provider === "slack" && s.projectId === projectId);
  const lastSynced = slackChannels
    .map((s) => s.lastSyncedAt)
    .filter((t): t is string => !!t)
    .sort()
    .pop();
  const toolLink = externalLinks.find((l) => isTracker(l.provider)) ?? null;

  return (
    <div className="min-h-full bg-background px-4 py-8 text-foreground sm:px-10">
      <div className="mx-auto max-w-3xl space-y-10">
        <div className="flex items-center gap-4">
          <div className="min-w-0 flex-1">
            <h1 className="text-lg font-medium text-zinc-900 dark:text-zinc-50">Project settings</h1>
            {currentRole && <p className="mt-0.5 text-xs text-zinc-500">Your role: {currentRole}</p>}
          </div>
          <Button onClick={backToDashboard} variant="outline" size="sm" className="gap-2">
            <ArrowLeft className="h-4 w-4" />
            Back to project
          </Button>
        </div>

        <section>
          <h2 className={sectionTitle}>Feedback sources</h2>
          <p className={rowSub}>Where the feedback you analyse comes from.</p>
          <div className={rows}>
            <div className={row}>
              <div className="min-w-0 flex-1">
                <div className={rowTitle}>Slack</div>
                <div className={rowSub}>
                  {!slackConnected
                    ? "Not connected"
                    : slackChannels.length
                      ? `${slackChannels.map((s) => `#${s.channelName}`).join(", ")}${lastSynced ? ` · Last synced ${shortDate(lastSynced)}` : ""}`
                      : "Connected. Choose channels when you start a new analysis."}
                </div>
              </div>
              <Link href={WORKSPACE_INTEGRATIONS_HREF} className={textLink}>
                {slackConnected ? "Manage" : "Connect"}
              </Link>
            </div>
            <div className={row}>
              <div className="min-w-0 flex-1">
                <div className={rowTitle}>File upload</div>
                <div className={rowSub}>CSV or Excel, one comment per row. Always available in New analysis.</div>
              </div>
            </div>
          </div>
        </section>

        <section>
          <h2 className={sectionTitle}>Work item tools</h2>
          <p className={rowSub}>Where this project&apos;s work items go.</p>
          <div className={rows}>
            <div className={row}>
              <div className="min-w-0 flex-1">
                {toolLink && isTracker(toolLink.provider) ? (
                  <>
                    <div className={rowTitle}>{TRACKERS[toolLink.provider].name}</div>
                    <div className={rowSub}>
                      Work items go to{" "}
                      <span className="font-mono text-zinc-700 dark:text-zinc-400">{toolLink.externalKey || toolLink.externalId}</span>
                    </div>
                  </>
                ) : (
                  <>
                    <div className={rowTitle}>No work item tool linked</div>
                    <div className={rowSub}>Link one from the project&apos;s menu on the Projects page.</div>
                  </>
                )}
              </div>
              <Link href="/projects/" className={textLink}>
                {toolLink ? "Change" : "Link"}
              </Link>
            </div>
          </div>
        </section>

        <section className="space-y-4">
          <div>
            <h2 className={sectionTitle}>Members</h2>
            <p className={rowSub}>Add team members by user ID and assign a role.</p>
          </div>

          {error && <div className="text-sm text-red-600 dark:text-red-400">{error}</div>}

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <div className="md:col-span-2">
              <label className="mb-2 block text-xs text-zinc-500">User ID</label>
              <Input
                value={newUserId}
                onChange={(e) => setNewUserId(e.target.value)}
                placeholder="user_123 or uuid"
                className="h-9 bg-background text-foreground"
              />
            </div>
            <div>
              <label className="mb-2 block text-xs text-zinc-500">Role</label>
              <select
                value={newRole}
                onChange={(e) => setNewRole(e.target.value as AssignableRole)}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm text-foreground"
              >
                <option value="viewer">Viewer</option>
                <option value="editor">Editor</option>
                <option value="admin">Admin</option>
              </select>
            </div>
          </div>

          <div className="flex justify-end">
            <Button size="sm" onClick={handleSaveRole} disabled={saving || loading}>
              {saving ? "Saving..." : "Add / Update Role"}
            </Button>
          </div>

          {loading ? (
            <div className="flex items-center gap-2 text-sm text-zinc-500">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading members...
            </div>
          ) : sortedRoles.length === 0 ? (
            <p className="text-sm text-zinc-500">No role assignments found.</p>
          ) : (
            <div className={rows}>
              {sortedRoles.map((entry) => (
                <div key={entry.userId} className={row}>
                  <div className="min-w-0 flex-1">
                    <div className={rowTitle}>
                      {[entry.firstName, entry.lastName].filter(Boolean).join(" ") || entry.email}
                    </div>
                    <div className={rowSub}>
                      {entry.email} · {entry.role === "owner" ? "Owner" : entry.role}
                    </div>
                  </div>
                  {entry.role !== "owner" && (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={saving}
                      onClick={() => handleRemoveRole(entry.userId)}
                      className="text-red-600 hover:text-red-700"
                    >
                      Remove
                    </Button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
