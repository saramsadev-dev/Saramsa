'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useDispatch, useSelector } from 'react-redux';
import { Loader2 } from 'lucide-react';
import type { AppDispatch, RootState } from '@/store/store';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import type { ApiProject, Page, ProjectExternalLink, ProjectMember } from '@/types/api';
import { fetchFeedbackSources, fetchIntegrationAccounts } from '@/store/features/integrations/integrationsSlice';
import { TRACKERS, isTracker } from '@/components/projects/trackers';
import { shortDate } from './ProjectOverview';

type AssignableRole = 'viewer' | 'editor' | 'admin';

const WORKSPACE_INTEGRATIONS_HREF = '/settings?tab=integrations';
const sectionTitle = 'text-sm font-medium text-zinc-900 dark:text-zinc-100';
const rows = 'mt-3 divide-y divide-zinc-200 border-y border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800';
const row = 'flex items-center gap-4 py-3';
const rowTitle = 'text-sm text-zinc-900 dark:text-zinc-100';
const rowSub = 'mt-0.5 text-xs text-zinc-500';
const textLink =
  'shrink-0 text-sm text-zinc-700 underline underline-offset-2 hover:text-zinc-950 dark:text-zinc-300 dark:hover:text-white';

interface ProjectSettingsProps {
  projectId: string;
}

export function ProjectSettings({ projectId }: ProjectSettingsProps) {
  const dispatch = useDispatch<AppDispatch>();
  const { accounts, feedbackSources } = useSelector((state: RootState) => state.integrations);
  const [roles, setRoles] = useState<ProjectMember[]>([]);
  const [currentRole, setCurrentRole] = useState<string | null>(null);
  const [externalLinks, setExternalLinks] = useState<ProjectExternalLink[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newUserId, setNewUserId] = useState('');
  const [newRole, setNewRole] = useState<AssignableRole>('viewer');

  const fetchRoles = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [membersRes, projectRes] = await Promise.all([
        apiRequest('get', endpoints.projects.members(projectId)),
        apiRequest('get', endpoints.projects.detail(projectId)),
      ]);
      setRoles((membersRes.data as Page<ProjectMember>).items);
      setCurrentRole((projectRes.data as ApiProject).role || null);
      setExternalLinks((projectRes.data as ApiProject).externalLinks ?? []);
    } catch (err) {
      setError(getApiErrorMessage(err, 'Failed to load roles.'));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void fetchRoles();
    dispatch(fetchIntegrationAccounts());
    dispatch(fetchFeedbackSources({ projectId }));
  }, [fetchRoles, projectId, dispatch]);

  const handleSaveRole = async () => {
    if (!newUserId.trim()) {
      setError('User ID is required.');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await apiRequest('put', endpoints.projects.member(projectId, newUserId.trim()), { role: newRole });
      setNewUserId('');
      await fetchRoles();
    } catch (err) {
      setError(getApiErrorMessage(err, 'Failed to update role.'));
    } finally {
      setSaving(false);
    }
  };

  const handleRemoveRole = async (userId: string) => {
    setSaving(true);
    setError(null);
    try {
      await apiRequest('delete', endpoints.projects.member(projectId, userId));
      await fetchRoles();
    } catch (err) {
      setError(getApiErrorMessage(err, 'Failed to remove role.'));
    } finally {
      setSaving(false);
    }
  };

  const slackConnected = accounts.some((a) => a.provider === 'slack');
  const slackChannels = feedbackSources.filter((s) => s.provider === 'slack' && s.projectId === projectId);
  const lastSynced = slackChannels
    .map((s) => s.lastSyncedAt)
    .filter((t): t is string => !!t)
    .sort()
    .pop();
  const toolLink = externalLinks.find((l) => isTracker(l.provider)) ?? null;

  return (
    <div className="grid grid-cols-1 gap-10 lg:h-full lg:grid-cols-2 lg:gap-12">
      <div className="space-y-10 lg:min-h-0 lg:overflow-y-auto">
        <section>
          <h2 className={sectionTitle}>Feedback sources</h2>
          <p className={rowSub}>Where the feedback you analyse comes from.</p>
          <div className={rows}>
            <div className={row}>
              <div className="min-w-0 flex-1">
                <div className={rowTitle}>Slack</div>
                <div className={rowSub}>
                  {!slackConnected
                    ? 'Not connected'
                    : slackChannels.length
                      ? `${slackChannels.map((s) => `#${s.channelName}`).join(', ')}${lastSynced ? ` · Last synced ${shortDate(lastSynced)}` : ''}`
                      : 'Connected. Choose channels when you start a new analysis.'}
                </div>
              </div>
              <Link href={WORKSPACE_INTEGRATIONS_HREF} className={textLink}>
                {slackConnected ? 'Manage' : 'Connect'}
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
                      Work items go to{' '}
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
                {toolLink ? 'Change' : 'Link'}
              </Link>
            </div>
          </div>
        </section>
      </div>

      <section className="flex flex-col lg:min-h-0">
        <h2 className={sectionTitle}>Members</h2>
        <p className={rowSub}>
          Add team members by user ID and assign a role.
          {currentRole && <> Your role: {currentRole}</>}
        </p>

        <form
          className="mt-3 flex flex-col gap-2 sm:flex-row"
          onSubmit={(e) => {
            e.preventDefault();
            void handleSaveRole();
          }}
        >
          <Input
            value={newUserId}
            onChange={(e) => setNewUserId(e.target.value)}
            placeholder="User ID (user_123 or uuid)"
            aria-label="User ID"
            className="h-9 min-w-0 flex-1 bg-background text-foreground"
          />
          <select
            value={newRole}
            onChange={(e) => setNewRole(e.target.value as AssignableRole)}
            aria-label="Role"
            className="h-9 rounded-md border border-border bg-background px-3 text-sm text-foreground sm:w-28"
          >
            <option value="viewer">Viewer</option>
            <option value="editor">Editor</option>
            <option value="admin">Admin</option>
          </select>
          <Button type="submit" size="sm" className="h-9 shrink-0" disabled={saving || loading}>
            {saving ? 'Saving...' : 'Add / Update Role'}
          </Button>
        </form>

        {error && <div className="mt-3 text-sm text-red-600 dark:text-red-400">{error}</div>}

        {loading ? (
          <div className="mt-4 flex items-center gap-2 text-sm text-zinc-500">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading members...
          </div>
        ) : roles.length === 0 ? (
          <p className="mt-4 text-sm text-zinc-500">No role assignments found.</p>
        ) : (
          <div className={`${rows} lg:min-h-0 lg:overflow-y-auto`}>
            {roles.map((entry) => (
              <div key={entry.userId} className={row}>
                <div className="min-w-0 flex-1">
                  <div className={rowTitle}>{[entry.firstName, entry.lastName].filter(Boolean).join(' ') || entry.email}</div>
                  <div className={rowSub}>
                    {entry.email} · {entry.role === 'owner' ? 'Owner' : entry.role}
                  </div>
                </div>
                {entry.role !== 'owner' && (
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
  );
}
