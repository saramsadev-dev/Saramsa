'use client';

import { useEffect, useRef } from 'react';
import { useDialogFocus } from '@/lib/useDialogFocus';
import { plural } from '@/lib/plural';
import { motion, useReducedMotion } from 'framer-motion';
import type { FeatureSentiment, SampleComment } from '@/types/analysis';
import type { WorkItem } from '@/types/api';
import { SentimentBar } from './ProjectOverview';

const EASE_OUT = [0.22, 1, 0.36, 1] as const;
const EASE_IN = [0.4, 0, 1, 1] as const;
const INSTANT = { duration: 0 };

type Tone = 'negative' | 'positive' | 'neutral';
const TONE_LABEL: Record<Tone, string> = { negative: 'Negative', positive: 'Positive', neutral: 'Neutral' };
const TONE_CLASS: Record<Tone, string> = {
  negative: 'text-red-600 dark:text-red-400',
  positive: 'text-green-700 dark:text-green-400',
  neutral: 'text-zinc-500',
};

const quoteText = (c: SampleComment) => (typeof c === 'string' ? c : c.text);

interface FeaturePanelProps {
  feature: FeatureSentiment;
  workItems: WorkItem[];
  onClose: () => void;
}

/** Slide-in detail of one feature of the selected analysis. */
export function FeaturePanel({ feature, workItems, onClose }: FeaturePanelProps) {
  const reduceMotion = useReducedMotion();
  const counts = feature.sentiment_counts;
  const quotes = (['negative', 'positive', 'neutral'] as Tone[]).flatMap((tone) =>
    (feature.sample_comments?.[tone] ?? []).map((c) => ({ tone, text: quoteText(c) })),
  );
  const items = workItems.filter((w) => w.featureKey === feature.featureId);
  const panelRef = useRef<HTMLElement | null>(null);
  // Move focus into the panel, keep Tab inside it, and return it to the feature row on close.
  useDialogFocus(panelRef);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <>
      <motion.div
        aria-hidden="true"
        onClick={onClose}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1, transition: reduceMotion ? INSTANT : { duration: 0.3, ease: EASE_OUT } }}
        exit={{ opacity: 0, transition: reduceMotion ? INSTANT : { duration: 0.28, ease: EASE_IN } }}
        className="absolute inset-0 z-30 bg-zinc-900/20 dark:bg-black/40"
      />
      <motion.aside
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        aria-labelledby="feature-panel-title"
        initial={{ x: '100%' }}
        animate={{ x: 0, transition: reduceMotion ? INSTANT : { duration: 0.45, ease: EASE_OUT } }}
        exit={{ x: '100%', transition: reduceMotion ? INSTANT : { duration: 0.28, ease: EASE_IN } }}
        className="absolute inset-y-0 right-0 z-40 w-full overflow-y-auto border-l border-zinc-200 bg-white p-6 shadow-[-30px_0_80px_-20px_rgba(0,0,0,.18)] sm:w-[520px] dark:border-zinc-800 dark:bg-card dark:shadow-[-30px_0_80px_-20px_rgba(0,0,0,.8)]"
      >
        <div className="flex items-center">
          <h2 id="feature-panel-title" className="text-lg font-medium text-zinc-900 dark:text-zinc-50">
            {feature.name}
          </h2>
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="ml-auto grid h-8 w-8 place-items-center rounded-md text-zinc-500 transition hover:bg-zinc-100 hover:text-zinc-700 dark:text-zinc-500 dark:hover:bg-zinc-800 dark:hover:text-zinc-200"
          >
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
              <path d="m3 3 8 8M11 3l-8 8" stroke="currentColor" strokeWidth="1.5" />
            </svg>
          </button>
        </div>
        <div className="mt-1 text-sm text-zinc-500">
          <span className="font-mono">{feature.comment_count}</span> {plural(feature.comment_count, 'mention')} ·{' '}
          <span className="font-mono text-red-600 dark:text-red-400">{counts.negative}</span> negative ·{' '}
          <span className="font-mono text-green-700 dark:text-green-400">{counts.positive}</span> positive
        </div>
        <div className="mt-4">
          <SentimentBar shares={feature.sentiment} />
        </div>

        <div className="mt-6 text-xs text-zinc-500">What people say</div>
        {quotes.length === 0 ? (
          <div className="mt-2 text-sm text-zinc-500">No comments</div>
        ) : (
          <div className="mt-2 space-y-2 text-sm">
            {quotes.map((q, i) => (
              <div key={i} className="rounded-lg bg-zinc-50 p-3 text-zinc-700 dark:bg-zinc-900/70 dark:text-zinc-300">
                &ldquo;{q.text}&rdquo;
                <div className={`mt-1.5 text-xs ${TONE_CLASS[q.tone]}`}>{TONE_LABEL[q.tone]}</div>
              </div>
            ))}
          </div>
        )}

        {feature.keywords.length > 0 && (
          <>
            <div className="mt-6 text-xs text-zinc-500">Keywords</div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {feature.keywords.map((k, i) => (
                <span key={`${k}-${i}`} className="rounded-md bg-zinc-100 px-2 py-0.5 text-xs text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                  {k}
                </span>
              ))}
            </div>
          </>
        )}

        <div className="mt-6 text-xs text-zinc-500">Work items from this feature</div>
        {items.length === 0 ? (
          <div className="mt-2 text-sm text-zinc-500">None yet</div>
        ) : (
          items.map((w) => (
            <div key={w.id} className="mt-2 flex items-baseline gap-2 rounded-lg p-3 text-sm text-zinc-800 ring-1 ring-zinc-200 dark:text-zinc-200 dark:ring-zinc-800">
              <span className="min-w-0 flex-1">{w.title}</span>
              {w.pushStatus === 'pushed' ? (
                <span className="shrink-0 font-mono text-xs text-[#0c66e4] dark:text-[#4c9aff]">
                  {w.external?.key || w.external?.id || 'Sent'}
                </span>
              ) : (
                <span className="shrink-0 text-xs text-zinc-500">Not sent</span>
              )}
            </div>
          ))
        )}
      </motion.aside>
    </>
  );
}
