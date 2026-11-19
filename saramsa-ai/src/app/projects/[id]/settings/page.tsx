"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiRequest, getApiErrorMessage } from "@/lib/apiRequest";
import { endpoints } from "@/lib/endpoints";
import type { ApiProject, Page, ProjectMember } from "@/types/api";
import { decryptProjectId, isValidEncryptedId, encryptProjectId } from "@/lib/encryption";
import { ArrowLeft, Loader2, Shield } from 'lucide-react';

type AssignableRole = "viewer" | "editor" | "admin";

export default function ProjectSettingsPage() {
  const params = useParams();
  const router = useRouter();
  const [projectId, setProjectId] = useState<string | null>(null);
  const [roles, setRoles] = useState<ProjectMember[]>([]);
  const [currentRole, setCurrentRole] = useState<string | null>(null);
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
    } catch (err) {
      setError(getApiErrorMessage(err, "Failed to load roles."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!projectId) return;
    fetchRoles(projectId);
  }, [projectId]);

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

  return (
    <div className="min-h-screen bg-background text-foreground p-6">
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div className="space-y-1">
            <div className="flex items-center gap-3">
              <span className="inline-flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-saramsa-gradient-from to-saramsa-gradient-to text-white shadow-lg">
                <Shield className="h-6 w-6" />
              </span>
              <div>
                <h1 className="text-3xl font-bold text-foreground">Project Settings</h1>
                <p className="text-sm text-muted-foreground">Manage project roles and permissions</p>
              </div>
            </div>
            {currentRole && (
              <p className="text-xs text-muted-foreground">Your role: {currentRole}</p>
            )}
          </div>
          <Button onClick={backToDashboard} variant="outline" className="gap-2">
            <ArrowLeft className="w-4 h-4" />
            Back to Dashboard
          </Button>
        </div>

        <div className="bg-card rounded-xl border border-border p-6 space-y-6">
          <div>
            <h2 className="text-xl font-semibold text-foreground">Roles</h2>
            <p className="text-sm text-muted-foreground">
              Add team members by user ID and assign a role.
            </p>
          </div>

          {error && (
            <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 p-3 rounded-lg border border-red-200/70 dark:border-red-800/60">
              {error}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="md:col-span-2">
              <label className="block text-sm font-medium text-foreground mb-2">User ID</label>
              <Input
                value={newUserId}
                onChange={(e) => setNewUserId(e.target.value)}
                placeholder="user_123 or uuid"
                className="h-10 bg-background text-foreground"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-foreground mb-2">Role</label>
              <select
                value={newRole}
                onChange={(e) => setNewRole(e.target.value as AssignableRole)}
                className="h-10 w-full rounded-md border border-border bg-background px-3 text-sm text-foreground"
              >
                <option value="viewer">Viewer</option>
                <option value="editor">Editor</option>
                <option value="admin">Admin</option>
              </select>
            </div>
          </div>

          <div className="flex justify-end">
            <Button onClick={handleSaveRole} disabled={saving || loading}>
              {saving ? "Saving..." : "Add / Update Role"}
            </Button>
          </div>

          <div className="border-t border-border pt-4">
            <h3 className="text-sm font-semibold text-foreground mb-3">Current Access</h3>
            {loading ? (
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" />
                Loading roles...
              </div>
            ) : sortedRoles.length === 0 ? (
              <p className="text-sm text-muted-foreground">No role assignments found.</p>
            ) : (
              <div className="space-y-2">
                {sortedRoles.map((entry) => (
                  <div
                    key={entry.userId}
                    className="flex items-center justify-between rounded-lg border border-border bg-secondary/70 px-3 py-2 dark:border-border/60 dark:bg-secondary/40"
                  >
                    <div className="text-sm">
                      <div className="font-medium text-foreground">
                        {[entry.firstName, entry.lastName].filter(Boolean).join(" ") || entry.email}
                      </div>
                      <div className="text-xs text-muted-foreground">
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
          </div>
        </div>
      </div>
    </div>
  );
}

