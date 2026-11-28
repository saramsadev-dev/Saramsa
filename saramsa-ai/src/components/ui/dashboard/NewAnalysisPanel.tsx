'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import type { SlackFeedback } from './useSlackFeedback';
import { countCsvRows } from './fileRows';
import { shortDate } from './ProjectOverview';
import { BillingLink } from '@/components/ui/QuotaNotice';

const ACCEPT = '.csv,.xlsx,.json,.pdf,.txt,.docx';

const channelList = (names: string[]) =>
  names.length <= 1 ? names.map((n) => `#${n}`).join('') : `${names.slice(0, -1).map((n) => `#${n}`).join(', ')} and #${names[names.length - 1]}`;

interface NewAnalysisPanelProps {
  /** Null when Slack isn't connected. */
  slack: SlackFeedback | null;
  file: File | null;
  onFileChange: (file: File | null) => void;
  error: string | null;
  /** `error` is the "monthly AI token budget used up" refusal: shown calmly with a Billing link. */
  errorIsQuota?: boolean;
  isAnalysing: boolean;
  onAnalyseFile: () => void;
  onOpenSettings: () => void;
}

export function NewAnalysisPanel({
  slack,
  file,
  onFileChange,
  error,
  errorIsQuota = false,
  isAnalysing,
  onAnalyseFile,
  onOpenSettings,
}: NewAnalysisPanelProps) {
  const [source, setSource] = useState<'slack' | 'file'>(slack?.sources.length ? 'slack' : 'file');
  const [rows, setRows] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const [search, setSearch] = useState('');
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (slack?.sources.length) setSource('slack');
  }, [slack?.sources.length]);

  useEffect(() => {
    setRows(null);
    if (!file || !file.name.toLowerCase().endsWith('.csv')) return;
    let active = true;
    file
      .text()
      .then((text) => active && setRows(countCsvRows(text)))
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [file]);

  const channels = useMemo(() => {
    const all = slack?.channels ?? [];
    const term = search.trim().toLowerCase();
    return term ? all.filter((c) => c.name.toLowerCase().includes(term)) : all;
  }, [slack?.channels, search]);

  const pick = (f: File | null | undefined) => {
    if (f) onFileChange(f);
    if (inputRef.current) inputRef.current.value = '';
  };

  const slackReady = !!slack && slack.selected.size > 0 && !slack.busy;
  const ready = source === 'slack' ? slackReady : !!file && !isAnalysing;
  const linkedNames = slack?.sources.map((s) => s.channelName) ?? [];
  const lastSynced = slack?.sources
    .map((s) => s.lastSyncedAt)
    .filter((t): t is string => !!t)
    .sort()
    .pop();
  const lastError = slack?.sources.find((s) => s.lastSyncError)?.lastSyncError;

  const option = (key: 'slack' | 'file', title: string, sub: string, first: boolean) => (
    <button
      type="button"
      role="radio"
      aria-checked={source === key}
      onClick={() => setSource(key)}
      className={`flex w-full items-start gap-3 px-5 py-4 text-left transition hover:bg-zinc-50 dark:hover:bg-zinc-900/60 ${
        first ? '' : 'border-t border-zinc-200 dark:border-zinc-800/70'
      }`}
    >
      <span
        className={`mt-0.5 h-4 w-4 shrink-0 rounded-full ${
          source === key ? 'ring-[5px] ring-inset ring-orange-500' : 'ring-1 ring-inset ring-zinc-300 dark:ring-zinc-600'
        }`}
      />
      <span className="min-w-0">
        <span className="block text-sm text-zinc-900 dark:text-zinc-100">{title}</span>
        <span className="mt-0.5 block text-xs text-zinc-500">{sub}</span>
      </span>
    </button>
  );

  return (
    <div className="max-w-3xl">
      <div className="text-[15px] text-zinc-900 dark:text-zinc-100">New analysis</div>
      <div className="mt-1 text-sm text-zinc-500">Choose the feedback to analyse.</div>

      <div role="radiogroup" aria-label="Feedback to analyse" className="mt-5 overflow-hidden rounded-xl bg-white ring-1 ring-zinc-200 dark:bg-transparent dark:ring-zinc-800">
        {slack &&
          option(
            'slack',
            linkedNames.length ? `Slack: ${channelList(linkedNames)}` : 'Slack',
            lastError
              ? `Last sync failed: ${lastError}`
              : lastSynced
                ? `Last synced ${shortDate(lastSynced)}`
                : linkedNames.length
                  ? 'Not synced yet'
                  : 'Choose the channels to analyse',
            true,
          )}
        {slack && source === 'slack' && (
          <div className="border-t border-zinc-200 p-4 dark:border-zinc-800/70">
            {slack.loading ? (
              <div className="h-24 animate-pulse rounded-lg bg-zinc-100 dark:bg-zinc-900" />
            ) : (
              <>
                {(slack.channels.length > 8 || search) && (
                  <input
                    type="search"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Search channels"
                    aria-label="Search channels"
                    className="mb-2 h-8 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm text-zinc-800 outline-none placeholder:text-zinc-400 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100"
                  />
                )}
                <div className="max-h-48 overflow-y-auto">
                  {channels.length === 0 ? (
                    <div className="py-3 text-sm text-zinc-500">{search ? 'No channels found' : 'No channels available'}</div>
                  ) : (
                    channels.map((c) => {
                      const on = slack.selected.has(c.id);
                      return (
                        <button
                          type="button"
                          key={c.id}
                          role="checkbox"
                          aria-checked={on}
                          onClick={() => slack.toggle(c.id, c.name)}
                          className="flex w-full items-center gap-3 rounded-md px-2 py-1.5 text-left text-sm transition hover:bg-zinc-50 dark:hover:bg-zinc-900"
                        >
                          <Check on={on} />
                          <span className="min-w-0 flex-1 truncate text-zinc-800 dark:text-zinc-200">#{c.name}</span>
                          <span className="font-mono text-xs text-zinc-400 dark:text-zinc-600">{c.memberCount}</span>
                        </button>
                      );
                    })
                  )}
                </div>
              </>
            )}
          </div>
        )}

        {option('file', 'Upload a file', 'CSV or Excel, one comment per row', !slack)}
        {source === 'file' &&
          (file ? (
            <div className="flex items-center gap-3 border-t border-zinc-200 px-5 py-3 text-sm dark:border-zinc-800/70">
              <span className="min-w-0 truncate text-zinc-800 dark:text-zinc-200">{file.name}</span>
              <span className="shrink-0 font-mono text-xs text-zinc-500">
                {rows !== null ? `${rows.toLocaleString('en-US')} ${rows === 1 ? 'row' : 'rows'}` : `${Math.max(1, Math.round(file.size / 1024))} KB`}
              </span>
              <div className="flex-1" />
              <button type="button" onClick={() => onFileChange(null)} className="shrink-0 text-zinc-500 transition hover:text-zinc-800 dark:hover:text-zinc-300">
                Remove
              </button>
            </div>
          ) : (
            <div className="border-t border-zinc-200 p-4 dark:border-zinc-800/70">
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  pick(e.dataTransfer.files?.[0]);
                }}
                className={`flex h-28 flex-col items-center justify-center rounded-lg border border-dashed text-center text-sm text-zinc-500 transition ${
                  dragging ? 'border-zinc-400 bg-zinc-50 dark:border-zinc-500 dark:bg-zinc-900' : 'border-zinc-300 dark:border-zinc-700'
                }`}
              >
                Drop a file here
                <button
                  type="button"
                  onClick={() => inputRef.current?.click()}
                  className="mt-2 h-8 rounded-lg px-3 text-zinc-700 ring-1 ring-zinc-300 transition hover:bg-zinc-50 dark:text-zinc-200 dark:ring-zinc-700 dark:hover:bg-zinc-900"
                >
                  Choose file
                </button>
              </div>
            </div>
          ))}
        <input ref={inputRef} type="file" accept={ACCEPT} className="hidden" onChange={(e) => pick(e.target.files?.[0])} />
      </div>

      <div className="mt-3 text-sm text-zinc-500">
        <button type="button" onClick={onOpenSettings} className="text-zinc-800 underline underline-offset-2 hover:text-zinc-950 dark:text-zinc-200 dark:hover:text-white">
          Add a feedback source in Settings
        </button>
      </div>

      <div className="mt-5 flex items-center gap-4">
        <button
          type="button"
          disabled={!ready}
          onClick={() => (source === 'slack' ? void slack?.analyse() : onAnalyseFile())}
          className={`flex h-9 items-center rounded-lg px-4 text-sm font-medium transition ${
            ready ? 'bg-orange-500 text-zinc-950 hover:bg-orange-400' : 'bg-zinc-100 text-zinc-400 dark:bg-zinc-800 dark:text-zinc-500'
          }`}
        >
          {source === 'slack' && slack?.busy ? 'Analysing…' : 'Start analysis'}
        </button>
        {source === 'slack' && slack?.status && (
          <span className="text-sm text-zinc-500">
            {slack.status}
            {slack.quotaExceeded && (
              <>
                {' '}
                <BillingLink />
              </>
            )}
          </span>
        )}
        {source === 'file' && error && (
          <span className={`text-sm ${errorIsQuota ? 'text-zinc-600 dark:text-zinc-400' : 'text-red-600 dark:text-red-400'}`}>
            {error}
            {errorIsQuota && (
              <>
                {' '}
                <BillingLink />
              </>
            )}
          </span>
        )}
      </div>
    </div>
  );
}

export function Check({ on }: { on: boolean }) {
  return (
    <span
      className={`grid h-4 w-4 shrink-0 place-items-center rounded ${on ? 'bg-orange-500' : 'ring-1 ring-zinc-300 dark:ring-zinc-700'}`}
      aria-hidden="true"
    >
      {on && (
        <svg width="10" height="10" viewBox="0 0 10 10">
          <path d="m2 5 2 2 4-4" stroke="#09090b" strokeWidth="1.6" fill="none" />
        </svg>
      )}
    </span>
  );
}
