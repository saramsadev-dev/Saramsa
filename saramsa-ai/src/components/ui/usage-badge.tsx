"use client";

import { useState, useEffect, useCallback } from "react";
import { Zap } from "lucide-react";
import { getUsage, type UsageSummary } from "@/lib/billingService";
import { useVisiblePolling } from "@/lib/useVisiblePolling";

function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}

export function UsageBadge() {
  const [usage, setUsage] = useState<UsageSummary | null>(null);

  const fetchUsage = useCallback(() => {
    getUsage()
      .then((data) => {
        setUsage(data);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    // Refetch right after an analysis completes
    window.addEventListener('usage-updated', fetchUsage);
    return () => window.removeEventListener('usage-updated', fetchUsage);
  }, [fetchUsage]);

  // Fallback refresh; paused in hidden tabs so a forgotten tab doesn't keep the
  // database awake. Usage only changes when an analysis runs, which also fires
  // 'usage-updated'.
  useVisiblePolling(fetchUsage, 5 * 60_000);

  if (!usage) return null;

  const { used: llm_tokens_used, limit: llm_token_limit } = usage.llmTokens;
  const pct = llm_token_limit > 0 ? (llm_tokens_used / llm_token_limit) * 100 : 0;
  const barColor =
    pct >= 90 ? "bg-destructive" : pct >= 70 ? "bg-yellow-500" : "bg-saramsa-brand";

  return (
    <div
      className="hidden sm:flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-secondary/60 dark:bg-secondary/30 border border-border/40 text-xs"
      title={`${llm_tokens_used.toLocaleString()} / ${llm_token_limit.toLocaleString()} tokens used this month`}
    >
      <Zap className="w-3.5 h-3.5 text-saramsa-brand shrink-0" />
      <span className="text-muted-foreground whitespace-nowrap">
        {formatTokens(llm_tokens_used)}
        <span className="mx-0.5 opacity-50">/</span>
        {formatTokens(llm_token_limit)}
      </span>
      <div className="w-12 h-1.5 rounded-full bg-muted/50 overflow-hidden">
        <div
          className={`h-full rounded-full transition-all ${barColor}`}
          style={{ width: `${Math.min(pct, 100)}%` }}
        />
      </div>
    </div>
  );
}
