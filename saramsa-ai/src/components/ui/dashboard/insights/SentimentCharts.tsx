'use client';

import { useMemo } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { FeatureSentiment } from '@/types/analysis';
import { plural } from '@/lib/plural';
import type { InsightTotals } from './SummaryCards';
import { card, cardTitle, fmt, mono, shareOf, TONE_COLOR, TONE_LABEL, type Tone } from './insightsUi';

const TONES: Tone[] = ['positive', 'negative', 'neutral', 'mixed', 'none'];

type Counts = Record<Tone, number>;

export type FeatureBarDatum = {
  id: string;
  name: string;
  /** Shares of the feature's comments, in percent. */
  positive: number;
  neutral: number;
  negative: number;
  mixed: number;
  none: number;
  counts: Counts;
};

export function featureBarData(features: FeatureSentiment[], nameOf: (f: FeatureSentiment) => string): FeatureBarDatum[] {
  return features.map((f) => {
    const c = f.sentiment_counts;
    const total = c.positive + c.neutral + c.negative + (c.mixed ?? 0) + (c.none ?? 0);
    return {
      id: f.featureId,
      name: nameOf(f),
      positive: shareOf(c.positive, total),
      neutral: shareOf(c.neutral, total),
      negative: shareOf(c.negative, total),
      mixed: shareOf(c.mixed ?? 0, total),
      none: shareOf(c.none ?? 0, total),
      counts: { positive: c.positive, neutral: c.neutral, negative: c.negative, mixed: c.mixed ?? 0, none: c.none ?? 0 },
    };
  });
}

/**
 * What the donut shows: the run's sentiment counts, or, with features
 * selected, the sum of their counts (a comment about two selected features counts for both).
 */
export function donutData(features: FeatureSentiment[], selected: string[], totals: InsightTotals) {
  const picked = features.filter((f) => selected.includes(f.featureId));
  if (picked.length === 0) {
    return {
      counts: { positive: totals.positive, neutral: totals.neutral, negative: totals.negative, mixed: totals.mixed ?? 0, none: totals.none ?? 0 },
      comments: totals.items,
      selectedCount: 0,
    };
  }
  const counts: Counts = { positive: 0, neutral: 0, negative: 0, mixed: 0, none: 0 };
  for (const f of picked) for (const t of TONES) counts[t] += f.sentiment_counts[t] ?? 0;
  return { counts, comments: picked.reduce((s, f) => s + f.comment_count, 0), selectedCount: picked.length };
}

type BarTooltipProps = {
  active?: boolean;
  label?: string | number;
  payload?: ReadonlyArray<{ payload?: FeatureBarDatum }>;
};

/** Hover card of one feature's bars: each sentiment's share and comment count. */
export function FeatureBarTooltip({ active, payload, label }: BarTooltipProps) {
  const datum = payload?.[0]?.payload;
  if (!active || !datum) return null;
  return (
    <div className="rounded-xl border border-border/70 bg-background/95 px-3 py-2 text-xs shadow-md">
      <div className="mb-1 font-medium text-foreground">{label ?? datum.name}</div>
      {TONES.map((t) => (
        <div key={t} className="flex items-center gap-2 text-muted-foreground">
          <i className="h-2.5 w-2.5 rounded-sm" style={{ background: TONE_COLOR[t] }} />
          <span>{TONE_LABEL[t]}</span>
          <span className={`${mono} ml-auto pl-3 text-foreground`}>
            {datum[t]}% ({fmt(datum.counts[t])})
          </span>
        </div>
      ))}
    </div>
  );
}

type SliceTooltipProps = {
  active?: boolean;
  payload?: ReadonlyArray<{ payload?: { tone: Tone; value: number; share: number } }>;
};

function SliceTooltip({ active, payload }: SliceTooltipProps) {
  const slice = payload?.[0]?.payload;
  if (!active || !slice) return null;
  return (
    <div className="rounded-xl border border-border/70 bg-background/95 px-3 py-2 text-xs shadow-md">
      <span className="text-muted-foreground">{TONE_LABEL[slice.tone]}</span>{' '}
      <span className={`${mono} text-foreground`}>
        {slice.share}% ({fmt(slice.value)})
      </span>
    </div>
  );
}

function Legend() {
  return (
    <div className="ml-auto flex gap-3 text-xs text-muted-foreground sm:gap-4">
      {TONES.map((t) => (
        <span key={t} className="flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm" style={{ background: TONE_COLOR[t] }} />
          {TONE_LABEL[t]}
        </span>
      ))}
    </div>
  );
}

const shortLabel = (name: string) => (name.length > 16 ? `${name.slice(0, 15)}…` : name);

interface SentimentChartsProps {
  /** Sorted by comment count. */
  features: FeatureSentiment[];
  featureNames: Record<string, string>;
  selected: string[];
  totals: InsightTotals;
}

/** Grouped sentiment-share bars per feature and the sentiment donut, which follows the selected features. */
export function SentimentCharts({ features, featureNames, selected, totals }: SentimentChartsProps) {
  const bars = useMemo(
    () => featureBarData(features, (f) => f.name || featureNames[f.featureId] || f.featureId),
    [features, featureNames],
  );
  const donut = donutData(features, selected, totals);
  const sum = TONES.reduce((sum, tone) => sum + donut.counts[tone], 0);
  const slices = TONES.map((tone) => ({ tone, value: donut.counts[tone], share: shareOf(donut.counts[tone], sum) }));
  const tilted = bars.length > 4;
  const title =
    donut.selectedCount > 0
      ? `Sentiment Distribution (${donut.selectedCount} ${donut.selectedCount === 1 ? 'Feature' : 'Features'})`
      : 'Overall Sentiment Distribution';

  return (
    <div className="grid grid-cols-1 items-stretch gap-6 lg:grid-cols-3">
      <section aria-labelledby="feature-bars-title" className={`min-w-0 p-4 sm:p-6 lg:col-span-2 ${card}`}>
        <div className="flex flex-wrap items-center gap-y-2">
          <h3 id="feature-bars-title" className={cardTitle}>
            Feature Sentiment Distribution
          </h3>
          <Legend />
        </div>
        {bars.length === 0 ? (
          <p className="grid h-[240px] place-items-center text-sm text-muted-foreground">No features in this analysis</p>
        ) : (
          <div className="-mx-1 mt-4 overflow-x-auto px-1">
            <div
              className="h-[280px]"
              style={{ minWidth: `max(100%, ${bars.length * 64}px)` }}
              role="img"
              aria-label={`Sentiment shares for ${bars.length} ${plural(bars.length, 'feature')}`}
            >
              <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 600, height: 280 }}>
                <BarChart data={bars} margin={{ top: 8, right: 8, left: 0, bottom: tilted ? 8 : 0 }} barGap={2}>
                  <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis
                    dataKey="name"
                    interval={0}
                    tickFormatter={shortLabel}
                    tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }}
                    tickLine={false}
                    axisLine={false}
                    angle={tilted ? -32 : 0}
                    textAnchor={tilted ? 'end' : 'middle'}
                    height={tilted ? 72 : 28}
                  />
                  <YAxis
                    domain={[0, 100]}
                    ticks={[0, 25, 50, 75, 100]}
                    tickFormatter={(v: number) => `${v}%`}
                    tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }}
                    tickLine={false}
                    axisLine={false}
                    width={40}
                  />
                  <Tooltip content={<FeatureBarTooltip />} cursor={{ fill: 'rgba(113,113,122,0.08)' }} />
                  {TONES.map((t) => (
                    <Bar key={t} dataKey={t} name={TONE_LABEL[t]} fill={TONE_COLOR[t]} radius={[3, 3, 0, 0]} maxBarSize={16}>
                      {bars.map((b) => (
                        <Cell
                          key={b.id}
                          fill={TONE_COLOR[t]}
                          fillOpacity={selected.length === 0 || selected.includes(b.id) ? 1 : 0.25}
                        />
                      ))}
                    </Bar>
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
      </section>

      <section aria-labelledby="sentiment-donut-title" className={`p-4 sm:p-6 ${card}`}>
        <h3 id="sentiment-donut-title" className={cardTitle}>
          {title}
        </h3>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-5 lg:flex-col xl:flex-row">
          {/* One image for assistive tech: the name carries the count and the mix; the centre text stays its visible content. */}
          <div
            role="img"
            aria-label={`${title}: ${fmt(donut.comments)} ${plural(donut.comments, 'comment')}, ${slices
              .map((s) => `${s.share}% ${TONE_LABEL[s.tone].toLowerCase()}`)
              .join(', ')}`}
            className="relative h-[150px] w-[150px] shrink-0"
          >
            <PieChart width={150} height={150}>
              <Pie
                data={sum > 0 ? slices : [{ tone: 'neutral', value: 1, share: 0 }]}
                dataKey="value"
                nameKey="tone"
                innerRadius={52}
                outerRadius={70}
                paddingAngle={sum > 0 && slices.filter((s) => s.value > 0).length > 1 ? 2 : 0}
                stroke="none"
                startAngle={90}
                endAngle={-270}
                isAnimationActive={false}
              >
                {(sum > 0 ? slices : [{ tone: 'neutral' as Tone }]).map((s) => (
                  <Cell key={s.tone} fill={sum > 0 ? TONE_COLOR[s.tone] : 'rgba(113,113,122,0.15)'} />
                ))}
              </Pie>
              {sum > 0 && <Tooltip content={<SliceTooltip />} />}
            </PieChart>
            <div className="pointer-events-none absolute inset-0 grid place-content-center text-center" data-testid="donut-centre">
              <span className="text-2xl font-bold text-foreground tabular-nums">{fmt(donut.comments)}</span>
              <span className="text-xs text-muted-foreground">{plural(donut.comments, 'comment')}</span>
            </div>
          </div>
          <ul className="space-y-2 text-sm" aria-label={`${title} breakdown`}>
            {slices.map((s) => (
              <li key={s.tone} className="flex items-center gap-2">
                <i className="h-3 w-3 rounded-sm" style={{ background: TONE_COLOR[s.tone] }} />
                <span className="text-muted-foreground">{TONE_LABEL[s.tone]}</span>
                <span className={`${mono} ml-auto pl-3 text-foreground`}>{s.share}%</span>
                <span className={`${mono} w-12 text-right text-xs text-muted-foreground`}>{fmt(s.value)}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>
    </div>
  );
}
