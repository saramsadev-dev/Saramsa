'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import type { SlackFeedback } from './useSlackFeedback';
import { countCsvRows } from './fileRows';
import { BillingLink } from '@/components/ui/QuotaNotice';

/** File types the upload endpoint accepts (`POST .../feedback-uploads`). */
export const UPLOAD_ACCEPT = '.csv,.xlsx,.json,.pdf,.txt,.docx';
/** The upload endpoint's size limit. */
export const MAX_UPLOAD_SIZE_BYTES = 50 * 1024 * 1024;
/** Where Slack is connected (workspace settings, Feedback sources). */
export const CONNECT_SLACK_HREF = '/settings?tab=sources';

/** Checks a picked file before uploading it: type and size. */
export function validateUploadFile(file: File): string | null {
  const name = file.name.toLowerCase();
  if (!UPLOAD_ACCEPT.split(',').some((ext) => name.endsWith(ext))) {
    return 'Please choose a CSV, Excel (.xlsx), JSON, PDF, TXT or DOCX file.';
  }
  if (file.size <= 0) return 'The selected file is empty.';
  if (file.size > MAX_UPLOAD_SIZE_BYTES) return 'The file is too large. The limit is 50 MB.';
  return null;
}

export function fileSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

const syncedDate = (iso: string) =>
  new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });

interface NewAnalysisPanelProps {
  /** Null when Slack isn't connected to the workspace. */
  slack: SlackFeedback | null;
  /** The connected Slack workspace's name. */
  slackName?: string | null;
  /** The workspace's integrations are still loading. */
  integrationsLoading?: boolean;
  file: File | null;
  onFileChange: (file: File | null) => void;
  error: string | null;
  /** `error` is a "usage limit reached" refusal: shown calmly with a Billing link. */
  errorIsQuota?: boolean;
  isAnalysing: boolean;
  rediscoverFeatures?: boolean;
  onRediscoverFeaturesChange?: (value: boolean) => void;
  onAnalyseFile: () => void;
  /** Project settings › Feedback sources. */
  onOpenSources: () => void;
}

const card = 'rounded-2xl bg-white px-4 py-3.5 ring-1 ring-zinc-200 sm:px-5 dark:bg-transparent dark:ring-zinc-800';
const iconBox =
  'grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-zinc-50 text-orange-600 ring-1 ring-zinc-200 dark:bg-zinc-900 dark:text-orange-400 dark:ring-zinc-800';
const primary =
  'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-orange-500 px-3 text-sm font-medium text-white transition hover:bg-orange-400 disabled:cursor-not-allowed disabled:bg-zinc-100 disabled:text-zinc-500 dark:disabled:bg-zinc-800';
const secondary =
  'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-3 text-sm text-zinc-700 ring-1 ring-zinc-300 transition hover:bg-zinc-50 disabled:opacity-60 dark:text-zinc-200 dark:ring-zinc-700 dark:hover:bg-zinc-900';

/** The "Feedback Upload" panel: a file to upload and analyse, and the project's Slack channels. */
export function NewAnalysisPanel({
  slack,
  slackName = null,
  integrationsLoading = false,
  file,
  onFileChange,
  error,
  errorIsQuota = false,
  isAnalysing,
  rediscoverFeatures = false,
  onRediscoverFeaturesChange,
  onAnalyseFile,
  onOpenSources,
}: NewAnalysisPanelProps) {
  const [rows, setRows] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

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

  const pick = (f: File | null | undefined) => {
    if (f) onFileChange(f);
    if (inputRef.current) inputRef.current.value = '';
  };
  const browse = () => inputRef.current?.click();

  const slackStatus = integrationsLoading
    ? 'Checking integrations…'
    : slack
      ? `Slack connected${slackName ? `: ${slackName}` : ''}`
      : 'Slack not connected';

  return (
    <section className="max-w-4xl space-y-4" aria-labelledby="feedback-upload-title">
      <div>
        <h2 id="feedback-upload-title" className="text-[15px] font-medium text-zinc-900 dark:text-zinc-100">
          Feedback Upload
        </h2>
        <p className="mt-1 text-sm text-zinc-500">Choose a CSV, Excel, JSON, PDF, TXT or DOCX file and run analysis.</p>
      </div>

      <div
        data-testid="upload-card"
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
        className={`${card} transition ${dragging ? 'bg-orange-50/60 ring-orange-300 dark:bg-orange-500/5 dark:ring-orange-500/40' : ''}`}
      >
        {file ? (
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:gap-4">
            <div className="flex min-w-0 flex-1 items-center gap-4">
              <span className={iconBox} aria-hidden="true">
                <FileIcon />
              </span>
              <div className="min-w-0">
                <div className="truncate text-sm text-zinc-900 dark:text-zinc-100">{file.name}</div>
                <div className="mt-0.5 font-mono text-xs text-zinc-500">
                  {rows !== null && `${rows.toLocaleString('en-US')} ${rows === 1 ? 'row' : 'rows'} · `}
                  {fileSize(file.size)}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button type="button" onClick={onAnalyseFile} disabled={isAnalysing} className={primary}>
                {isAnalysing ? 'Analysing…' : 'Analyze'}
              </button>
              <button type="button" onClick={() => onFileChange(null)} className={secondary} aria-label="Remove file">
                Remove
              </button>
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:gap-4">
            <div
              role="button"
              tabIndex={0}
              onClick={browse}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  browse();
                }
              }}
              className="flex min-w-0 flex-1 cursor-pointer items-center gap-4 rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-orange-400"
            >
              <span className={iconBox} aria-hidden="true">
                <UploadIcon />
              </span>
              <span className="min-w-0">
                <span className="block text-sm text-zinc-900 dark:text-zinc-100">No file selected</span>
                <span className="block truncate text-xs text-zinc-500">Drag and drop a file or click Browse</span>
                <span className="mt-1 block text-[11px] text-zinc-500">{slackStatus}</span>
              </span>
            </div>
            <div className="flex items-center gap-2">
              {!slack && (
                <Link href={CONNECT_SLACK_HREF} className={secondary}>
                  <span aria-hidden="true">+</span> Connect Slack
                </Link>
              )}
              <button type="button" onClick={browse} className={primary}>
                Browse
              </button>
            </div>
          </div>
        )}
        <input
          ref={inputRef}
          type="file"
          accept={UPLOAD_ACCEPT}
          aria-label="Feedback file"
          className="hidden"
          onChange={(e) => pick(e.target.files?.[0])}
        />
      </div>

      {error && (
        <div
          role={errorIsQuota ? 'status' : 'alert'}
          className={`text-sm ${errorIsQuota ? 'text-zinc-600 dark:text-zinc-400' : 'text-red-600 dark:text-red-400'}`}
        >
          {error}
          {errorIsQuota && (
            <>
              {' '}
              <BillingLink />
            </>
          )}
        </div>
      )}

      {file && <label className="flex items-start gap-2 text-sm text-zinc-700 dark:text-zinc-300">
        <input type="checkbox" checked={rediscoverFeatures} onChange={(event) => onRediscoverFeaturesChange?.(event.target.checked)} />
        <span>Discover features from this file
          <span className="block text-xs text-zinc-500">Replaces the project's current features for future analyses. Earlier analyses keep their features.</span>
        </span>
      </label>}

      {slack && <SlackChannelsCard slack={slack} slackName={slackName} />}

      <div className="text-xs text-zinc-500">
        <button type="button" onClick={onOpenSources} className="underline underline-offset-2 hover:text-zinc-800 dark:hover:text-zinc-300">
          Add a feedback source in Settings
        </button>
      </div>
    </section>
  );
}

/** The project's Slack channels: linked ones with "Sync and Analyse", or the channel picker. */
function SlackChannelsCard({ slack, slackName }: { slack: SlackFeedback; slackName: string | null }) {
  const [editing, setEditing] = useState(false);
  const [search, setSearch] = useState('');
  const linked = slack.sources;

  const channels = useMemo(() => {
    const term = search.trim().toLowerCase();
    return term ? slack.channels.filter((c) => c.name.toLowerCase().includes(term)) : slack.channels;
  }, [slack.channels, search]);

  const run = async () => {
    await slack.analyse();
    setEditing(false);
  };

  if (slack.loading && linked.length === 0) {
    return <div className={`${card} h-[68px] animate-pulse`} aria-hidden="true" />;
  }

  const status = slack.status && (
    <span>
      {slack.status}
      {slack.quotaExceeded && (
        <>
          {' '}
          <BillingLink />
        </>
      )}
    </span>
  );

  if (linked.length > 0 && !editing) {
    const lastSynced = linked
      .map((s) => s.lastSyncedAt)
      .filter((t): t is string => !!t)
      .sort()
      .pop();
    const lastError = linked.find((s) => s.lastSyncError)?.lastSyncError;
    return (
      <div className={card} data-testid="slack-card">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:gap-4">
          <div className="flex min-w-0 flex-1 items-start gap-4">
            <span className={iconBox} aria-hidden="true">
              <ChatIcon />
            </span>
            <div className="min-w-0">
              <div className="text-sm text-zinc-900 dark:text-zinc-100">
                Slack Feedback Channels
                {slackName && <span className="text-zinc-500"> · {slackName}</span>}
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {linked.map((s) => (
                  <span
                    key={s.id}
                    className="rounded-full bg-orange-500/10 px-2 py-0.5 text-xs text-orange-700 ring-1 ring-orange-500/20 dark:text-orange-300"
                  >
                    #{s.channelName}
                  </span>
                ))}
              </div>
              <div className="mt-2 text-xs text-zinc-500">
                {status ||
                  (lastError
                    ? `Last sync failed: ${lastError}`
                    : lastSynced
                      ? `Last synced ${syncedDate(lastSynced)}`
                      : 'Not synced yet')}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setEditing(true)}
              disabled={slack.busy}
              className={secondary}
              aria-label="Edit channels"
              title="Edit channels"
            >
              <PencilIcon />
            </button>
            <button type="button" onClick={() => void run()} disabled={slack.busy} className={primary}>
              {slack.busy ? 'Syncing…' : 'Sync and Analyse'}
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className={`${card} space-y-3`} data-testid="slack-card">
      <div className="flex items-center gap-4">
        <span className={iconBox} aria-hidden="true">
          <ChatIcon />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-sm text-zinc-900 dark:text-zinc-100">{editing ? 'Edit Slack Channels' : 'Choose Slack Channels'}</div>
          <div className="text-xs text-zinc-500">Select channels to sync feedback and analyse</div>
        </div>
        {editing && (
          <button
            type="button"
            onClick={() => {
              slack.resetSelection();
              setEditing(false);
            }}
            className="grid h-7 w-7 place-items-center rounded-md text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800"
            aria-label="Stop editing channels"
          >
            ×
          </button>
        )}
      </div>
      <input
        type="search"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="Search channels"
        aria-label="Search channels"
        className="h-8 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm text-zinc-800 outline-none placeholder:text-zinc-500 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100"
      />
      <div className="max-h-48 overflow-y-auto rounded-xl ring-1 ring-zinc-200 dark:ring-zinc-800">
        {channels.length === 0 ? (
          <div className="px-3 py-5 text-center text-sm text-zinc-500">{search ? 'No channels found' : 'No channels available'}</div>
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
                className="flex w-full items-center gap-3 px-3 py-2 text-left text-sm transition hover:bg-zinc-50 dark:hover:bg-zinc-900"
              >
                <Check on={on} />
                <span className="min-w-0 flex-1 truncate text-zinc-800 dark:text-zinc-200">#{c.name}</span>
                <span className="font-mono text-xs text-zinc-500">{c.memberCount}</span>
              </button>
            );
          })
        )}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs text-zinc-500">
          {status || `${slack.selected.size} ${slack.selected.size === 1 ? 'channel' : 'channels'} selected`}
        </span>
        <button type="button" onClick={() => void run()} disabled={slack.selected.size === 0 || slack.busy} className={primary}>
          {slack.busy ? 'Syncing…' : 'Save, Sync and Analyse'}
        </button>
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
          <path d="m2 5 2 2 4-4" stroke="#ffffff" strokeWidth="1.6" fill="none" />
        </svg>
      )}
    </span>
  );
}

const svg = { width: 16, height: 16, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };

function UploadIcon() {
  return (
    <svg {...svg}>
      <path d="M12 15V3m0 0-4 4m4-4 4 4M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4" />
    </svg>
  );
}
function FileIcon() {
  return (
    <svg {...svg}>
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <path d="M14 2v6h6M8 13h8M8 17h5" />
    </svg>
  );
}
function ChatIcon() {
  return (
    <svg {...svg}>
      <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
    </svg>
  );
}
function PencilIcon() {
  return (
    <svg {...svg} width={14} height={14}>
      <path d="M17 3a2.85 2.85 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5z" />
    </svg>
  );
}
