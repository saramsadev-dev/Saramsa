'use client';

import { useMemo } from 'react';
import type { AnalysisData, FeatureSentiment, SentimentBreakdown } from '@/types/analysis';
import type { WorkItem } from '@/types/api';
import { buildCloudWords, sortFeaturesByPain } from './overviewData';
import { countOf } from '@/lib/plural';

const POS = '#22c55e';
const NEG = '#ef4444';
const NEU_CLASS = 'bg-zinc-300 dark:bg-zinc-600';

export const card = 'rounded-xl bg-white ring-1 ring-zinc-200 dark:bg-transparent dark:ring-zinc-800';
const mono = 'font-mono tabular-nums';
const fmt = (n: number) => n.toLocaleString('en-US');
const pct = (n: number) => `${Math.round(n)}%`;
export const shortDate = (iso: string) =>
  new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });

/** Horizontal positive / neutral / negative bar. */
export function SentimentBar({ shares }: { shares: SentimentBreakdown }) {
  return (
    <div className="flex h-1.5 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800">
      <span style={{ width: `${shares.positive}%`, background: POS }} />
      <span className={NEU_CLASS} style={{ width: `${shares.neutral}%` }} />
      <span style={{ width: `${shares.negative}%`, background: NEG }} />
    </div>
  );
}

function Legend({ items }: { items: Array<[string, string]> }) {
  return (
    <div className="ml-auto flex gap-4 text-xs text-zinc-500">
      {items.map(([label, color]) => (
        <span key={label} className="flex items-center gap-1.5">
          <i className={`h-2 w-2 rounded-sm ${color.startsWith('#') ? '' : color}`} style={color.startsWith('#') ? { background: color } : undefined} />
          {label}
        </span>
      ))}
    </div>
  );
}

interface ProjectOverviewProps {
  analysis: AnalysisData;
  workItems: WorkItem[];
  comments: string[] | null;
  onFeatureClick: (feature: FeatureSentiment) => void;
}

export function ProjectOverview({ analysis, workItems, comments, onFeatureClick }: ProjectOverviewProps) {
  const data = analysis.analysisData;
  const features = useMemo(() => sortFeaturesByPain(data.features), [data.features]);
  const sent = workItems.filter((w) => w.pushStatus === 'pushed').length;

  const skipped = data.counts.notFeedback;
  const stats: Array<{ label: string; value: React.ReactNode; tone?: string; note?: string }> = [
    {
      label: 'Comments',
      value: fmt(data.counts.total),
      // Bot lines, auto-replies and bare thanks are left out of every number on the page.
      note: skipped > 0 ? `${fmt(skipped)} skipped as not feedback` : undefined,
    },
    { label: 'Negative', value: pct(data.overall.negative), tone: 'text-red-600 dark:text-red-400' },
    { label: 'Features found', value: fmt(data.features.length) },
    {
      label: 'Work items',
      value: (
        <>
          {workItems.length} <span className="text-sm text-zinc-500">· {sent} sent</span>
        </>
      ),
    },
  ];

  return (
    <div>
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl bg-zinc-200 ring-1 ring-zinc-200 md:grid-cols-4 dark:bg-zinc-800 dark:ring-zinc-800">
        {stats.map((s) => (
          <div key={s.label} className="bg-white p-4 dark:bg-zinc-950">
            <div className="text-xs text-zinc-500">{s.label}</div>
            <div className={`${mono} mt-1 text-2xl ${s.tone ?? 'text-zinc-900 dark:text-zinc-50'}`}>{s.value}</div>
            {s.note && <div className="mt-1 text-xs text-zinc-500">{s.note}</div>}
          </div>
        ))}
      </div>

      <div className={`mt-4 overflow-hidden ${card}`}>
        <div className="grid grid-cols-[1fr_70px_56px] gap-4 bg-zinc-50 px-4 py-2.5 text-xs text-zinc-500 sm:px-5 md:grid-cols-[1fr_90px_minmax(120px,260px)_70px] dark:bg-card">
          <div>Feature</div>
          <div className="text-right">Mentions</div>
          <div className="hidden md:block">Sentiment</div>
          <div className="text-right">Neg.</div>
        </div>
        {features.length === 0 ? (
          <div className="border-t border-zinc-200 px-5 py-4 text-sm text-zinc-500 dark:border-zinc-800/70">
            No comment matched a feature.
          </div>
        ) : (
          features.map((f) => (
            <button
              type="button"
              key={f.featureId}
              onClick={() => onFeatureClick(f)}
              className="grid w-full grid-cols-[1fr_70px_56px] items-center gap-4 border-t border-zinc-200 px-4 py-3 text-left transition hover:bg-zinc-50 sm:px-5 md:grid-cols-[1fr_90px_minmax(120px,260px)_70px] dark:border-zinc-800/70 dark:hover:bg-zinc-900"
            >
              <span className="truncate text-sm text-zinc-900 dark:text-zinc-100">{f.name}</span>
              <span className={`${mono} text-right text-sm text-zinc-600 dark:text-zinc-300`}>{fmt(f.comment_count)}</span>
              <span className="hidden md:block">
                <SentimentBar shares={f.sentiment} />
              </span>
              <span
                className={`${mono} text-right text-xs ${
                  f.sentiment.negative > 0 ? 'text-red-700 dark:text-red-400' : 'text-zinc-500'
                }`}
              >
                {pct(f.sentiment.negative)}
              </span>
            </button>
          ))
        )}
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <FeatureBars features={features} />
        <OverallDonut overall={data.overall} total={data.counts.total} />
        <WordCloud negative={data.negative_keywords} positive={data.positive_keywords} comments={comments} />
      </div>
    </div>
  );
}

function FeatureBars({ features }: { features: FeatureSentiment[] }) {
  const max = Math.max(1, ...features.map((f) => f.comment_count));
  return (
    <div className={`p-5 lg:col-span-2 ${card}`}>
      <div className="flex items-center">
        <div className="text-sm text-zinc-800 dark:text-zinc-200">Sentiment by feature</div>
        <Legend items={[['Positive', POS], ['Neutral', NEU_CLASS], ['Negative', NEG]]} />
      </div>
      <div className="mt-5 flex items-end gap-3">
        {features.map((f) => {
          const c = f.sentiment_counts;
          return (
            <div
              key={f.featureId}
              className="flex min-w-0 flex-1 flex-col items-center gap-2"
              title={`${f.name}: ${c.negative} negative, ${c.neutral} neutral, ${c.positive} positive`}
            >
              <div className="flex h-40 w-full max-w-[44px] flex-col justify-end">
                <div className="rounded-t-[3px]" style={{ height: `${(c.negative / max) * 100}%`, background: NEG }} />
                <div className={NEU_CLASS} style={{ height: `${(c.neutral / max) * 100}%` }} />
                <div style={{ height: `${(c.positive / max) * 100}%`, background: POS }} />
              </div>
              <div className="w-full truncate text-center text-[11px] text-zinc-500">{f.name}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function OverallDonut({ overall, total }: { overall: SentimentBreakdown; total: number }) {
  const split: Array<[number, string, string]> = [
    [overall.positive, POS, 'Positive'],
    [overall.neutral, 'var(--neutral-slice)', 'Neutral'],
    [overall.negative, NEG, 'Negative'],
  ];
  const C = 2 * Math.PI * 42;
  let offset = 0;
  return (
    <div className={`p-5 [--neutral-slice:#d4d4d8] dark:[--neutral-slice:#52525b] ${card}`}>
      <div className="text-sm text-zinc-800 dark:text-zinc-200">Overall sentiment</div>
      <div className="mt-4 flex items-center gap-5">
        <svg width="120" height="120" viewBox="0 0 120 120" className="shrink-0" role="img" aria-label="Overall sentiment">
          {split.map(([v, color, label]) => {
            const arc = (
              <circle
                key={label}
                cx="60"
                cy="60"
                r="42"
                fill="none"
                stroke={color}
                strokeWidth="14"
                strokeDasharray={`${Math.max(0, (v / 100) * C - (v > 0 ? 2 : 0))} ${C}`}
                strokeDashoffset={(-offset / 100) * C}
                transform="rotate(-90 60 60)"
              />
            );
            offset += v;
            return arc;
          })}
          <text x="60" y="58" textAnchor="middle" className="fill-zinc-900 font-mono dark:fill-zinc-50" fontSize="20">
            {fmt(total)}
          </text>
          <text x="60" y="76" textAnchor="middle" className="fill-zinc-500" fontSize="11">
            comments
          </text>
        </svg>
        <div className="space-y-2 text-sm">
          {split.map(([v, color, label]) => (
            <div key={label} className="flex items-center gap-2">
              <i className="h-2 w-2 rounded-sm" style={{ background: color }} />
              <span className="text-zinc-500 dark:text-zinc-400">{label}</span>
              <span className={`${mono} ml-2 text-zinc-900 dark:text-zinc-100`}>{pct(v)}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function WordCloud({ negative, positive, comments }: { negative: string[]; positive: string[]; comments: string[] | null }) {
  const words = useMemo(() => buildCloudWords(negative, positive, comments ?? []), [negative, positive, comments]);
  const counts = words.map((w) => w.count);
  const max = Math.max(1, ...counts);
  // Size by count relative to the most mentioned keyword; when the counts don't
  // differ (small datasets) every mentioned keyword gets the same middle size.
  const varied = new Set(counts.filter((c) => c > 0)).size > 1;
  const weight = (count: number) => (varied ? count / max : count > 0 ? 0.3 : 0);
  return (
    <div className={`p-5 lg:col-span-3 ${card}`}>
      <div className="flex items-center">
        <div className="text-sm text-zinc-800 dark:text-zinc-200">Word cloud</div>
        <Legend items={[['Complaints', NEG], ['Praise', POS]]} />
      </div>
      {words.length === 0 ? (
        <div className="grid min-h-[150px] place-items-center text-sm text-zinc-500">No keywords in this analysis</div>
      ) : (
        <div className="mt-4 flex min-h-[150px] flex-wrap content-center items-baseline justify-center gap-x-5 gap-y-2 px-4 text-center leading-none">
          {words.map((w) => (
            <span
              key={`${w.tone}-${w.text}`}
              title={w.count > 0 ? `${w.text}: ${countOf(w.count, 'mention')}` : w.text}
              className={w.tone === 'negative' ? 'text-red-700 dark:text-red-400' : 'text-green-800 dark:text-green-400'}
              style={{
                // At least 13px and 85% opacity: the smallest words stay above 4.5:1.
                fontSize: `${(13 + weight(w.count) * 19).toFixed(1)}px`,
                opacity: 0.85 + weight(w.count) * 0.15,
                fontWeight: weight(w.count) > 0.5 ? 500 : 400,
                letterSpacing: '-0.01em',
              }}
            >
              {w.text}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
