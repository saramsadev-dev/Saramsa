'use client';

import { useEffect, useState } from 'react';
import { cn } from '@/components/ui/utils';
import {
  createStripeBillingPortalSession,
  createStripeCheckoutSession,
  getStripeSubscriptionStatus,
  type Subscription,
} from '@/lib/billingService';
import { useAuth } from '@/lib/useAuth';
import { formatTokens, usageBarColor, usageLevel, usagePercent, useUsage } from '../nav/usage-ring';
import { Row, SectionTitle, btn, btnPrimary, errorText, subText } from './ui';

/** "2026-11" -> "Dec 1": quotas reset at the start of the next UTC month. */
export function resetDate(period: string): string | null {
  const match = /^(\d{4})-(\d{2})$/.exec(period);
  if (!match) return null;
  const next = new Date(Date.UTC(Number(match[1]), Number(match[2]), 1));
  return next.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
}

export function BillingSection() {
  const { activeWorkspace } = useAuth();
  const canManage = activeWorkspace?.role === 'owner' || activeWorkspace?.role === 'admin';
  const usage = useUsage(true);
  const [status, setStatus] = useState<Subscription | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<'checkout' | 'portal' | null>(null);

  useEffect(() => {
    getStripeSubscriptionStatus()
      .then(setStatus)
      .catch((e: any) => setError(e?.message || 'Failed to load billing status.'))
      .finally(() => setLoading(false));
  }, []);

  const go = async (kind: 'checkout' | 'portal') => {
    setBusy(kind);
    setError(null);
    try {
      const url =
        kind === 'checkout' ? (await createStripeCheckoutSession())?.checkoutUrl : (await createStripeBillingPortalSession())?.portalUrl;
      if (url) window.location.href = url;
    } catch (e: any) {
      setError(e?.message || (kind === 'checkout' ? 'Failed to start checkout.' : 'Failed to open billing portal.'));
    } finally {
      setBusy(null);
    }
  };

  const active = !!status?.isActive;
  const pct = usage ? usagePercent(usage) : 0;
  const resets = usage ? resetDate(usage.period) : null;

  return (
    <div>
      <SectionTitle>Billing</SectionTitle>
      <div className="mt-6">
        <Row label="Plan">
          <div className="text-sm text-zinc-900 dark:text-zinc-100">{loading ? '…' : active ? 'Subscribed' : 'Free'}</div>
          <div className="flex-1" />
          {canManage && !loading && !active && (
            <button type="button" onClick={() => go('checkout')} disabled={busy !== null} className={btnPrimary}>
              {busy === 'checkout' ? 'Opening…' : 'Upgrade'}
            </button>
          )}
        </Row>
        <Row label="Tokens this month" className="items-start">
          <div className="min-w-0 flex-1">
            {usage ? (
              <>
                <div className="flex text-sm">
                  <span className="font-mono tabular-nums text-zinc-900 dark:text-zinc-100">{formatTokens(usage.llmTokens.used)}</span>
                  <span className="ml-1 font-mono tabular-nums text-zinc-500">/ {formatTokens(usage.llmTokens.limit)}</span>
                  {usageLevel(pct) === 'over' && (
                    <span className="ml-2 font-medium text-red-700 dark:text-red-400" data-testid="billing-over-limit">
                      Over limit
                    </span>
                  )}
                  {resets && <span className={cn(subText, 'ml-auto')}>Resets {resets}</span>}
                </div>
                <div className="mt-2 h-1.5 rounded-full bg-zinc-200 dark:bg-zinc-800">
                  <div className={cn('h-1.5 rounded-full', usageBarColor[usageLevel(pct)])} style={{ width: `${Math.min(pct, 100)}%` }} />
                </div>
              </>
            ) : (
              <div className={subText}>…</div>
            )}
          </div>
        </Row>
        {canManage && status?.hasSubscription && (
          <Row label="Invoices">
            <div className="flex-1" />
            <button type="button" onClick={() => go('portal')} disabled={busy !== null} className={btn}>
              {busy === 'portal' ? 'Opening…' : 'Open billing portal'}
            </button>
          </Row>
        )}
      </div>
      {error && (
        <p role="alert" className={cn(errorText, 'mt-3')}>
          {error}
        </p>
      )}
    </div>
  );
}
