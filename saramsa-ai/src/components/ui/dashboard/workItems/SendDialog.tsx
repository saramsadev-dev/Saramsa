'use client';

import { useCallback, useEffect, useState } from 'react';
import { getApiErrorMessage } from '@/lib/apiRequest';
import * as workItemsApi from '@/lib/workItemsApi';
import type { QualityCheckResult, WorkItem } from '@/types/api';
import { actionBtn } from './WorkItemDetail';
import { ModalShell, primaryBtn } from './ModalShell';
import { PriorityBadge } from './PriorityBadge';
import { TypeBadge } from './TypeBadge';

export type SendTool = { provider: string; name: string; key: string | null };

type Quality = 'checking' | QualityCheckResult | { error: string };

export type SendOutcome = { created: WorkItem[]; failed: WorkItem[]; skipped: number };

const apiCode = (err: unknown) => (err as { apiCode?: string } | null)?.apiCode;

/**
 * Send user stories to the linked work item tool: review (with the server's quality check), send
 * (`POST /work-items/push {ids}`, or `POST /work-items/{id}/push` for one; no approve step: a
 * story that is created is approved by the server), then the results with ticket links and a
 * retry for the ones that failed.
 */
export function SendDialog({
  projectId,
  tool,
  items,
  keyColor,
  onMerge,
  onFix,
  onNeedLink,
  onClose,
}: {
  projectId: string;
  tool: SendTool;
  items: WorkItem[];
  keyColor: string;
  /** The server's copies of pushed / failed items. */
  onMerge: (items: WorkItem[]) => void;
  /** Close and open that story to fix its quality issues. */
  onFix: (id: string) => void;
  /** The project turned out to have no linked tool (422 tracker_not_linked). */
  onNeedLink: () => void;
  /** `outcome` is null when nothing was sent. */
  onClose: (outcome: SendOutcome | null) => void;
}) {
  const [quality, setQuality] = useState<Quality>('checking');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<SendOutcome | null>(null);
  const ids = items.map((i) => i.id).join(',');

  useEffect(() => {
    let active = true;
    setQuality('checking');
    workItemsApi
      .checkWorkItemQuality(projectId, ids.split(','))
      .then((report) => active && setQuality(report))
      .catch((err) => active && setQuality({ error: getApiErrorMessage(err, 'The quality check failed.') }));
    return () => {
      active = false;
    };
  }, [projectId, ids]);

  const report = typeof quality === 'object' && 'issues' in quality ? quality : null;
  const issuesById = new Map((report?.issues ?? []).map((i) => [i.id, i.issues]));
  const withIssues = report?.itemsWithIssues ?? 0;
  const blocked = quality === 'checking' || 'error' in (quality as object) || (withIssues > 0 && !report?.allowPushWithWarnings);
  const n = items.length;
  const noun = n === 1 ? 'user story' : 'user stories';

  const push = useCallback(
    async (toSend: WorkItem[]): Promise<SendOutcome> => {
      if (toSend.length === 1 && n === 1) {
        const [item] = toSend;
        try {
          const saved = await workItemsApi.pushWorkItem(projectId, item.id);
          onMerge([saved]);
          return { created: [saved], failed: [], skipped: 0 };
        } catch (err) {
          if (apiCode(err) === 'tracker_not_linked' || apiCode(err) === 'conflict' || apiCode(err) === 'validation_failed') throw err;
          // The provider failed: the server stored the failure on the item.
          const failed = { ...item, pushStatus: 'failed' as const, pushError: getApiErrorMessage(err, 'The tool refused it.') };
          onMerge([failed]);
          return { created: [], failed: [failed], skipped: 0 };
        }
      }
      const result = await workItemsApi.pushWorkItems(projectId, toSend.map((i) => i.id));
      onMerge(result.items);
      const before = new Map(toSend.map((i) => [i.id, i]));
      return {
        created: result.items.filter((i) => i.pushStatus === 'pushed' && before.get(i.id)?.pushStatus !== 'pushed'),
        failed: result.items.filter((i) => i.pushStatus === 'failed'),
        skipped: result.skipped,
      };
    },
    [n, projectId, onMerge],
  );

  const run = async (toSend: WorkItem[], previous: SendOutcome | null) => {
    setSending(true);
    setError(null);
    try {
      const next = await push(toSend);
      setOutcome(
        previous
          ? { created: [...previous.created, ...next.created], failed: next.failed, skipped: previous.skipped + next.skipped }
          : next,
      );
    } catch (err) {
      if (apiCode(err) === 'tracker_not_linked') {
        onNeedLink();
        return;
      }
      setError(getApiErrorMessage(err, 'Sending failed. Please try again.'));
    } finally {
      setSending(false);
    }
  };

  const destination = tool.key ? (
    <>
      They&apos;ll be created in <span className="font-medium text-zinc-800 dark:text-zinc-200">{tool.key}</span> ({tool.name}).
    </>
  ) : (
    <>They&apos;ll be created in {tool.name}.</>
  );

  if (outcome) {
    const { created, failed, skipped } = outcome;
    return (
      <ModalShell label="Send results" onClose={() => !sending && onClose(outcome)} dismissable={!sending} width="max-w-[520px]">
        <div className="text-lg text-zinc-950 dark:text-zinc-50">
          {failed.length === 0 && created.length > 0 ? `Sent to ${tool.name}` : 'Send results'}
        </div>
        <div className="mt-1 text-sm text-zinc-500" data-send-summary>
          Created {created.length}
          {failed.length > 0 && <> · <span className="text-red-600 dark:text-red-400">{failed.length} failed</span></>}
          {skipped > 0 && <> · {skipped} skipped</>}
        </div>
        <div className="mt-4 max-h-72 space-y-1.5 overflow-y-auto">
          {created.map((i) => {
            const key = i.external?.key || i.external?.id || 'Created';
            return (
              <div key={i.id} className="flex items-center gap-2 text-sm">
                {i.external?.url ? (
                  <a href={i.external.url} target="_blank" rel="noreferrer" className={`w-20 shrink-0 truncate font-mono hover:underline ${keyColor}`}>
                    {key}
                  </a>
                ) : (
                  <span className={`w-20 shrink-0 truncate font-mono ${keyColor}`}>{key}</span>
                )}
                <span className="truncate text-zinc-800 dark:text-zinc-200">{i.title}</span>
              </div>
            );
          })}
          {failed.map((i) => (
            <div key={i.id} data-failed-row>
              <div className="flex items-center gap-2 text-sm">
                <span className="w-20 shrink-0 text-xs text-red-600 dark:text-red-400">Failed</span>
                <span className="truncate text-zinc-800 dark:text-zinc-200">{i.title}</span>
              </div>
              {i.pushError && <div className="pl-[88px] text-xs text-red-600 dark:text-red-400">{i.pushError}</div>}
            </div>
          ))}
          {skipped > 0 && (
            <div className="text-xs text-zinc-500">
              {skipped} skipped: already sent, removed or merged.
            </div>
          )}
        </div>
        {error && <div className="mt-3 text-sm text-red-600 dark:text-red-400">{error}</div>}
        <div className="mt-6 flex justify-end gap-2">
          {failed.length > 0 && (
            <button type="button" disabled={sending} onClick={() => void run(failed, outcome)} className={actionBtn}>
              {sending ? 'Retrying…' : `Retry failed (${failed.length})`}
            </button>
          )}
          <button type="button" disabled={sending} onClick={() => onClose(outcome)} className={primaryBtn}>
            Close
          </button>
        </div>
      </ModalShell>
    );
  }

  return (
    <ModalShell
      label={`Send ${n} ${noun} to ${tool.name}`}
      onClose={() => !sending && onClose(null)}
      dismissable={!sending}
      width="max-w-[520px]"
    >
      <div className="text-lg text-zinc-950 dark:text-zinc-50">
        Send {n} {noun} to {tool.name}
      </div>
      <div className="mt-1 text-sm text-zinc-500">{destination}</div>
      <div className="mt-4 max-h-72 space-y-1.5 overflow-y-auto">
        {items.map((i) => {
          const issues = issuesById.get(i.id);
          return (
            <div key={i.id}>
              <div className="flex items-center gap-2 text-sm">
                <PriorityBadge priority={i.priority} />
                <TypeBadge type={i.type} />
                <span className="truncate text-zinc-800 dark:text-zinc-200">{i.title}</span>
                {issues && (
                  <button
                    type="button"
                    onClick={() => onFix(i.id)}
                    className="ml-auto shrink-0 text-xs text-zinc-600 underline underline-offset-2 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
                  >
                    Fix
                  </button>
                )}
              </div>
              {issues?.map((issue, k) => (
                <div key={`${issue.code}-${k}`} className="pl-[52px] text-xs text-amber-700 dark:text-amber-400">
                  {issue.message}
                </div>
              ))}
            </div>
          );
        })}
      </div>
      {quality === 'checking' && <div className="mt-3 text-xs text-zinc-500">Checking the stories…</div>}
      {withIssues > 0 && (
        <div className="mt-3 text-xs text-amber-700 dark:text-amber-400">
          {report?.allowPushWithWarnings
            ? `${withIssues} with warnings — you can send anyway.`
            : `Fix the ${withIssues === 1 ? 'issue' : 'issues'} above before sending, or leave ${withIssues === 1 ? 'that story' : 'those stories'} out.`}
        </div>
      )}
      {typeof quality === 'object' && 'error' in quality && (
        <div className="mt-3 text-xs text-red-600 dark:text-red-400">{quality.error}</div>
      )}
      {error && <div className="mt-3 text-sm text-red-600 dark:text-red-400">{error}</div>}
      <div className="mt-6 flex justify-end gap-2">
        <button type="button" disabled={sending} onClick={() => onClose(null)} className={actionBtn}>
          Cancel
        </button>
        <button type="button" disabled={blocked || sending} onClick={() => void run(items, null)} className={primaryBtn}>
          {sending ? 'Sending…' : withIssues > 0 && report?.allowPushWithWarnings ? `Send anyway (${n})` : `Send ${n}`}
        </button>
      </div>
    </ModalShell>
  );
}
