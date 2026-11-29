'use client';

import { useId, useState, type ReactNode } from 'react';
import type { FeatureSentiment, SampleComment } from '@/types/analysis';
import { useFeatureExtractions } from './useFeatureExtractions';
import { storyStatusLabel, useFeatureUserStories, type StoryStatusLabel } from './useFeatureUserStories';
import {
  chip,
  fmt,
  linkButton,
  mono,
  shareOf,
  TONE_LABEL,
  TONE_TEXT,
  type Tone,
} from './insightsUi';

/** Sample comments shown per sentiment before "Show all". */
const SAMPLE_LIMIT = 10;

const sampleText = (c: SampleComment) => (typeof c === 'string' ? c : c.text);

/** A hover / focus bubble anchored to its trigger. The text is also the trigger's accessible description. */
function HoverTip({ id, children, content }: { id: string; children: ReactNode; content: ReactNode }) {
  return (
    <span className="group/tip relative inline-flex">
      {children}
      <span
        id={id}
        role="tooltip"
        className="pointer-events-none invisible absolute right-0 bottom-full z-20 mb-2 w-max max-w-[min(18rem,80vw)] rounded-lg border border-border/70 bg-background/95 px-2.5 py-1.5 text-left text-xs leading-relaxed whitespace-pre-line text-foreground opacity-0 shadow-md transition group-focus-within/tip:visible group-focus-within/tip:opacity-100 group-hover/tip:visible group-hover/tip:opacity-100"
      >
        {content}
      </span>
    </span>
  );
}

/** The original capsule: brand orange / brand red at 70%, neutral as muted text at 50%. */
const BAR_SEGMENT: Record<Tone, string> = {
  positive: 'bg-saramsa-brand/70',
  negative: 'bg-saramsa-gradient-to/70',
  neutral: 'bg-muted-foreground/50',
  mixed: 'bg-violet-500/70',
  none: 'bg-slate-500/50',
};
const BAR_DOT: Record<Tone, string> = {
  positive: 'bg-saramsa-brand',
  negative: 'bg-saramsa-gradient-to',
  neutral: 'bg-muted-foreground/60',
  mixed: 'bg-violet-500',
  none: 'bg-slate-500',
};

/** Three-colour bar of a feature's sentiment counts, with the percentages on hover and for screen readers. */
export function CompactSentimentBar({ counts }: { counts: FeatureSentiment['sentiment_counts'] }) {
  const tipId = useId();
  const total = counts.positive + counts.neutral + counts.negative + (counts.mixed ?? 0) + (counts.none ?? 0);
  const shares = (['positive', 'negative', 'neutral', 'mixed', 'none'] as Tone[]).map((tone) => ({
    tone,
    share: shareOf(counts[tone] ?? 0, total),
    width: total > 0 ? ((counts[tone] ?? 0) / total) * 100 : 0,
  }));
  const label = shares.map((s) => `${s.share}% ${s.tone}`).join(', ');
  return (
    <HoverTip
      id={tipId}
      content={
        <span className="flex gap-3">
          {shares.map((s) => (
            <span key={s.tone} className="flex items-center gap-1">
              <i className={`h-2 w-2 rounded-full ${BAR_DOT[s.tone]}`} />
              {s.share}%
            </span>
          ))}
        </span>
      }
    >
      <span
        role="img"
        tabIndex={0}
        aria-label={label}
        className="flex h-6 w-20 cursor-help items-center overflow-hidden rounded-full border border-border/60 bg-secondary/60 outline-none focus-visible:ring-2 focus-visible:ring-saramsa-brand/50"
      >
        {shares.map((s) => (
          <span
            key={s.tone}
            className={`h-full ${BAR_SEGMENT[s.tone]}`}
            style={{ width: `${s.width}%`, minWidth: s.width > 0 ? 2 : 0 }}
          />
        ))}
      </span>
    </HoverTip>
  );
}

/** One sentiment's comments: the run's samples, then every comment page by page on request. */
function SentimentComments({
  projectId,
  runId,
  feature,
  tone,
}: {
  projectId: string;
  runId: string;
  feature: FeatureSentiment;
  tone: Tone;
}) {
  const count = feature.sentiment_counts[tone] ?? 0;
  const samples = (feature.sample_comments?.[tone] ?? []).slice(0, SAMPLE_LIMIT).map(sampleText);
  const all = useFeatureExtractions(projectId, runId, feature.featureId, tone);
  const texts = all.loaded ? all.items.map((e) => e.text ?? '') : samples;

  return (
    <div>
      {texts.length === 0 && !all.loading ? (
        <p className="text-xs text-muted-foreground">{count > 0 ? 'No sample comments kept.' : 'None'}</p>
      ) : (
        <ul className="max-h-[240px] space-y-1.5 overflow-y-auto pr-1">
          {texts.map((text, i) => (
            <li
              key={`${tone}-${i}`}
              className="rounded-lg bg-secondary/40 px-2.5 py-1.5 text-xs leading-relaxed whitespace-pre-line text-foreground/80"
            >
              {text || <span className="text-muted-foreground">(no text)</span>}
            </li>
          ))}
        </ul>
      )}
      {all.error && (
        <p role="alert" className="mt-1.5 text-xs text-saramsa-gradient-to">
          {all.error}
        </p>
      )}
      {!all.loaded && count > samples.length && (
        <button type="button" className={`mt-2 ${linkButton}`} disabled={all.loading} onClick={() => void all.loadMore()}>
          {all.loading ? 'Loading…' : `Show all ${fmt(count)} comments`}
        </button>
      )}
      {all.loaded && all.hasMore && (
        <button type="button" className={`mt-2 ${linkButton}`} disabled={all.loading} onClick={() => void all.loadMore()}>
          {all.loading ? 'Loading…' : `Show more (${fmt(all.items.length)} of ${fmt(all.total ?? count)})`}
        </button>
      )}
    </div>
  );
}

const STATUS_CLASS: Record<StoryStatusLabel, string> = {
  Draft: 'bg-secondary/70 text-muted-foreground',
  Sent: 'bg-saramsa-brand/10 text-saramsa-brand',
  Snoozed: 'bg-secondary/70 text-muted-foreground',
  Removed: 'bg-secondary/70 text-muted-foreground line-through',
};

function FeatureUserStories({
  projectId,
  runId,
  featureKey,
  onOpenUserStory,
}: {
  projectId: string;
  runId: string;
  featureKey: string;
  onOpenUserStory: (workItemId: string) => void;
}) {
  const { items, loading, error } = useFeatureUserStories(projectId, runId, featureKey, true);
  return (
    <div>
      <h4 className="text-xs font-semibold text-muted-foreground">User stories from this feature</h4>
      {loading ? (
        <p className="mt-2 text-xs text-muted-foreground">Loading…</p>
      ) : error ? (
        <p role="alert" className="mt-2 text-xs text-saramsa-gradient-to">
          {error}
        </p>
      ) : items.length === 0 ? (
        <p className="mt-2 text-xs text-muted-foreground">None yet</p>
      ) : (
        <ul className="mt-2 space-y-1.5">
          {items.map((w) => {
            const status = storyStatusLabel(w) ?? 'Draft';
            const key = w.external?.key || w.external?.id;
            return (
              <li
                key={w.id}
                className="flex items-center gap-2 rounded-lg border border-border/60 bg-card/60 px-3 py-2 text-sm"
              >
                <button
                  type="button"
                  onClick={() => onOpenUserStory(w.id)}
                  className="min-w-0 flex-1 truncate text-left text-foreground underline-offset-2 hover:underline"
                >
                  {w.title}
                </button>
                <span className={`shrink-0 rounded px-1.5 py-0.5 text-[11px] ${STATUS_CLASS[status]}`}>{status}</span>
                {key &&
                  (w.external?.url ? (
                    <a
                      href={w.external.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className={`${mono} shrink-0 text-xs text-[#0c66e4] underline-offset-2 hover:underline dark:text-[#4c9aff]`}
                    >
                      {key}
                    </a>
                  ) : (
                    <span className={`${mono} shrink-0 text-xs text-muted-foreground`}>{key}</span>
                  ))}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export interface FeatureSentimentRowProps {
  projectId: string;
  runId: string;
  feature: FeatureSentiment;
  name: string;
  expanded: boolean;
  selected: boolean;
  onToggleExpanded: () => void;
  onToggleSelected: () => void;
  onOpenUserStory: (workItemId: string) => void;
}

/** One feature of the run: a collapsed summary line that opens into its description, keywords, comments and user stories. */
export function FeatureSentimentRow({
  projectId,
  runId,
  feature,
  name,
  expanded,
  selected,
  onToggleExpanded,
  onToggleSelected,
  onOpenUserStory,
}: FeatureSentimentRowProps) {
  const panelId = useId();
  const tipId = useId();
  const [neutralOpen, setNeutralOpen] = useState(false);
  const counts = feature.sentiment_counts;

  return (
    <li
      className={`rounded-xl border transition-all duration-200 ${
        selected ? 'border-saramsa-brand/30 bg-saramsa-brand/5' : 'border-border/60 bg-card/40'
      }`}
    >
      {/* The whole line toggles for pointer users; the chevron button is the keyboard / screen-reader control. */}
      <div
        className="flex cursor-pointer items-center gap-2.5 px-3 py-3 select-none sm:gap-3 sm:px-4"
        onClick={onToggleExpanded}
      >
        <button
          type="button"
          aria-expanded={expanded}
          aria-controls={panelId}
          aria-label={`${expanded ? 'Hide' : 'Show'} details of ${name}`}
          onClick={(e) => {
            e.stopPropagation();
            onToggleExpanded();
          }}
          className="grid h-6 w-6 shrink-0 place-items-center rounded text-muted-foreground transition hover:text-foreground"
        >
          <svg
            width="14"
            height="14"
            viewBox="0 0 14 14"
            aria-hidden="true"
            className={`transition-transform ${expanded ? 'rotate-90' : ''}`}
          >
            <path d="m5 3 4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.5" />
          </svg>
        </button>
        <button
          type="button"
          aria-pressed={selected}
          aria-label={`Select ${name} for the charts`}
          onClick={(e) => {
            e.stopPropagation();
            onToggleSelected();
          }}
          className={`grid h-4 w-4 shrink-0 place-items-center rounded-full border-2 transition-all duration-200 ${
            selected ? 'border-foreground bg-foreground' : 'border-border/70 hover:border-saramsa-brand/50'
          }`}
        >
          {selected && (
            <svg width="8" height="8" viewBox="0 0 8 8" aria-hidden="true" className="text-background">
              <path d="m1.5 4 1.8 1.8L6.5 2.4" fill="none" stroke="currentColor" strokeWidth="1.4" />
            </svg>
          )}
        </button>
        <div className="min-w-0 flex-1 truncate text-sm">
          <span className="font-medium text-foreground">{name}</span>
          <span className="ml-1.5 text-xs text-muted-foreground">({fmt(feature.comment_count)})</span>
        </div>
        {feature.description && !expanded && (
          <span onClick={(e) => e.stopPropagation()} className="hidden shrink-0 sm:inline-flex">
            <HoverTip id={tipId} content={feature.description}>
              <button
                type="button"
                aria-label={`About ${name}`}
                aria-describedby={tipId}
                className="grid h-6 w-6 place-items-center rounded text-muted-foreground/50 transition hover:text-muted-foreground"
              >
                <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
                  <path
                    d="M2 3.5A1.5 1.5 0 0 1 3.5 2h7A1.5 1.5 0 0 1 12 3.5v5A1.5 1.5 0 0 1 10.5 10H6l-3 2.2V10h0.5A1.5 1.5 0 0 1 2 8.5Z"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.2"
                    strokeLinejoin="round"
                  />
                </svg>
              </button>
            </HoverTip>
          </span>
        )}
        <span onClick={(e) => e.stopPropagation()} className="shrink-0">
          <CompactSentimentBar counts={counts} />
        </span>
      </div>

      {expanded && (
        <div id={panelId} className="space-y-4 border-t border-border/40 px-3 pt-3 pb-4 sm:px-4">
          {feature.description && (
            <p className="text-sm leading-relaxed whitespace-pre-line text-muted-foreground">
              {feature.description}
            </p>
          )}
          {feature.keywords.length > 0 && (
            <ul className="flex flex-wrap gap-1.5" aria-label="Keywords">
              {feature.keywords.map((k, i) => (
                <li key={`${k}-${i}`} className={chip}>
                  {k}
                </li>
              ))}
            </ul>
          )}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {(['positive', 'negative'] as const).map((tone) => (
              <section key={tone} aria-label={`${TONE_LABEL[tone]} comments on ${name}`}>
                <h4 className={`mb-2 text-xs font-semibold ${TONE_TEXT[tone]}`}>
                  {TONE_LABEL[tone]} ({fmt(counts[tone])})
                </h4>
                <SentimentComments projectId={projectId} runId={runId} feature={feature} tone={tone} />
              </section>
            ))}
          </div>
          {counts.neutral > 0 && (
            <section aria-label={`Neutral comments on ${name}`}>
              <button
                type="button"
                aria-expanded={neutralOpen}
                onClick={() => setNeutralOpen((v) => !v)}
                className="flex items-center gap-1.5 text-xs font-semibold text-muted-foreground transition hover:text-foreground"
              >
                <svg
                  width="10"
                  height="10"
                  viewBox="0 0 14 14"
                  aria-hidden="true"
                  className={`transition-transform ${neutralOpen ? 'rotate-90' : ''}`}
                >
                  <path d="m5 3 4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.8" />
                </svg>
                Neutral ({fmt(counts.neutral)})
              </button>
              {neutralOpen && (
                <div className="mt-2">
                  <SentimentComments projectId={projectId} runId={runId} feature={feature} tone="neutral" />
                </div>
              )}
            </section>
          )}
          {(['mixed', 'none'] as const).map((tone) => (counts[tone] ?? 0) > 0 && (
            <section key={tone} aria-label={`${TONE_LABEL[tone]} comments on ${name}`}>
              <h4 className={`mb-2 text-xs font-semibold ${TONE_TEXT[tone]}`}>{TONE_LABEL[tone]} ({fmt(counts[tone] ?? 0)})</h4>
              <SentimentComments projectId={projectId} runId={runId} feature={feature} tone={tone} />
            </section>
          ))}
          <FeatureUserStories
            projectId={projectId}
            runId={runId}
            featureKey={feature.featureId}
            onOpenUserStory={onOpenUserStory}
          />
        </div>
      )}
    </li>
  );
}
