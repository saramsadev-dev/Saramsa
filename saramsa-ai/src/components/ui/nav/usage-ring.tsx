'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { getUsage, type UsageSummary } from '@/lib/billingService';
import { useVisiblePolling } from '@/lib/useVisiblePolling';
import { cn } from '@/components/ui/utils';
import { BILLING_HREF } from '@/lib/quota';

export function formatTokens(n: number): string {
  const short = (value: number, unit: string) => `${value >= 10 ? Math.round(value) : Number(value.toFixed(1))}${unit}`;
  if (n >= 1_000_000) return short(n / 1_000_000, 'M');
  if (n >= 1_000) return short(n / 1_000, 'K');
  return String(n);
}

export type UsageLevel = 'normal' | 'warning' | 'over';

export function usageLevel(pct: number): UsageLevel {
  if (pct >= 100) return 'over';
  if (pct >= 80) return 'warning';
  return 'normal';
}

export const usageTextColor: Record<UsageLevel, string> = {
  normal: 'text-muted-foreground',
  warning: 'text-saramsa-brand',
  over: 'text-destructive',
};

export const usageBarColor: Record<UsageLevel, string> = {
  normal: 'bg-saramsa-brand/70',
  warning: 'bg-saramsa-brand',
  over: 'bg-destructive',
};

export function usagePercent(usage: UsageSummary): number {
  const { used, limit } = usage.llmTokens;
  return limit > 0 ? (used / limit) * 100 : 0;
}

/** This month's token usage; refetched after an analysis finishes ('usage-updated') and every 5 minutes while visible. */
export function useUsage(enabled: boolean): UsageSummary | null {
  const [usage, setUsage] = useState<UsageSummary | null>(null);

  const fetchUsage = useCallback(() => {
    getUsage()
      .then(setUsage)
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!enabled) return;
    window.addEventListener('usage-updated', fetchUsage);
    return () => window.removeEventListener('usage-updated', fetchUsage);
  }, [enabled, fetchUsage]);

  useVisiblePolling(fetchUsage, 5 * 60_000, enabled);

  return usage;
}

const count = (n: number) => n.toLocaleString('en-US');

/** "Analyses 3 / 10 · User stories 2 / 5" for the tooltip; a part is left out when the API omits it. */
export function quotaDetail(usage: UsageSummary): string {
  const parts: string[] = [];
  if (usage.analysis) parts.push(`Analyses ${count(usage.analysis.used)} / ${count(usage.analysis.limit)}`);
  if (usage.workItemGeneration) {
    parts.push(`User stories ${count(usage.workItemGeneration.used)} / ${count(usage.workItemGeneration.limit)}`);
  }
  return parts.join(' · ');
}

const RADIUS = 6;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

/**
 * Navbar token meter, linking to Billing. Past the limit the ring stays full
 * and reads "Over limit" rather than a four-digit percentage; the tooltip has
 * the exact numbers plus the analysis and user-story generation quotas. Wide
 * screens also show compact "used / limit".
 */
export function UsageRing({ usage }: { usage: UsageSummary }) {
  const { used, limit } = usage.llmTokens;
  const pct = usagePercent(usage);
  const level = usageLevel(pct);
  const filled = Math.min(pct, 100) / 100;
  const detail = `${count(used)} / ${count(limit)} tokens this month`;
  const quotas = quotaDetail(usage);
  const label = level === 'over' ? 'Over limit' : `${Math.round(pct)}%`;
  const tokenLine = level === 'over' ? `Over limit: ${detail}` : detail;
  // Native tooltip: tokens on the first line, the analysis/generation quotas on the second.
  const title = quotas ? `${tokenLine}\n${quotas}` : tokenLine;

  return (
    <Link
      href={BILLING_HREF}
      data-testid="usage-ring"
      data-level={level}
      title={title}
      aria-label={`Token usage: ${level === 'over' ? 'over limit, ' : ''}${detail}.${quotas ? ` ${quotas}.` : ''} Open Billing.`}
      className={cn(
        'flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md px-1.5 py-1 text-xs transition hover:bg-zinc-100 sm:gap-2 sm:px-2 dark:hover:bg-zinc-900',
        usageTextColor[level],
      )}
    >
      <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" className="shrink-0">
        <circle cx="8" cy="8" r={RADIUS} strokeWidth="2" fill="none" className="stroke-border" />
        <circle
          cx="8"
          cy="8"
          r={RADIUS}
          strokeWidth="2"
          fill="none"
          className={level === 'over' ? 'stroke-destructive' : 'stroke-saramsa-brand'}
          strokeLinecap="round"
          strokeDasharray={CIRCUMFERENCE}
          strokeDashoffset={CIRCUMFERENCE * (1 - filled)}
          transform="rotate(-90 8 8)"
        />
      </svg>
      {/* "Over limit" doesn't fit a phone header next to the breadcrumb: the full ring and the
          tooltip/aria-label carry it there. */}
      <span className={cn('font-mono tabular-nums', level === 'over' && 'hidden sm:inline')}>{label}</span>
      <span className="hidden font-mono tabular-nums text-muted-foreground lg:inline">
        {formatTokens(used)} / {formatTokens(limit)}
      </span>
    </Link>
  );
}
