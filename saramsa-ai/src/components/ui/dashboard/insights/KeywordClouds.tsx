'use client';

import type { FeatureSentiment } from '@/types/analysis';
import type { RecurringPattern } from '@/types/api';
import { card, cardTitle } from './insightsUi';

export type WordCount = { text: string; count: number };
export type CloudWord = WordCount & { weight: number };
export const CLOUD_SIZE = 9;

export function cloudWords(keywords: WordCount[], limit = CLOUD_SIZE): CloudWord[] {
  const seen = new Set<string>();
  const top = [...keywords].filter((k) => k.text.trim() && k.count > 0)
    .sort((a, b) => b.count - a.count || a.text.localeCompare(b.text))
    .filter((k) => { const key = k.text.trim().toLowerCase(); if (seen.has(key)) return false; seen.add(key); return true; }).slice(0, limit);
  const ordered: CloudWord[] = [];
  const max = top[0]?.count ?? 1;
  top.forEach((item, i) => {
    const word = { ...item, text: item.text.trim(), weight: item.count / max };
    if (i % 2 === 0) ordered.push(word); else ordered.unshift(word);
  });
  return ordered;
}

function Cloud({ title, keywords, tone }: { title: string; keywords: WordCount[]; tone: 'positive' | 'negative' | 'mixed' }) {
  const words = cloudWords(keywords);
  const id = `keyword-cloud-${tone}`;
  const color = tone === 'positive' ? 'text-saramsa-brand' : tone === 'negative' ? 'text-saramsa-gradient-to' : 'text-foreground';
  return <section aria-labelledby={id} className={`p-4 shadow-sm sm:p-6 ${card}`}>
    <h3 id={id} className={cardTitle}>{title}</h3>
    {words.length === 0 ? <p className="mt-4 grid min-h-[140px] place-items-center rounded-xl bg-secondary/40 text-sm text-muted-foreground">No matched themes for this sentiment</p> :
      <ul className="mt-4 flex min-h-[140px] flex-wrap content-center items-baseline justify-center gap-x-5 gap-y-3 rounded-xl bg-secondary/40 px-4 py-6 text-center">
        {words.map((w) => <li key={w.text} className={color} title={`${w.count} feedback ${w.count === 1 ? 'record' : 'records'}`} aria-label={`${w.text}, ${w.count} feedback ${w.count === 1 ? 'record' : 'records'}`} style={{ fontSize: `${(13 + w.weight * 15).toFixed(1)}px`, opacity: 0.85 + w.weight * 0.15, fontWeight: 500 }}>{w.text} <span className="text-xs">({w.count})</span></li>)}
      </ul>}
  </section>;
}

/** Feature names and per-feature sentiment counts are grounded in classified comments. */
export function KeywordClouds({ features, patterns }: { features: FeatureSentiment[]; patterns?: RecurringPattern[] | null }) {
  const counts = (tone: 'positive' | 'negative' | 'mixed') => features.map((f) => ({ text: f.name, count: f.sentiment_counts[tone] ?? 0 }));
  return <section aria-labelledby="word-cloud-title" className="space-y-4">
    {patterns && patterns.length > 0 && (
      <section className="space-y-3" aria-label="Recurring feedback">
        <h3 className={cardTitle}>Recurring issues and praise</h3>
        <p className="text-sm text-muted-foreground">Examples drawn from comments about the same feature.</p>
        {patterns.map((pattern) => {
          const refs = Object.entries(pattern.evidence);
          const feature = features.find((f) => f.featureId === pattern.featureKey);
          return (
            <details key={JSON.stringify([pattern.featureKey, pattern.sentiment, pattern.label])} className={`p-4 ${card}`}>
              <summary className="cursor-pointer break-words">
                <span className="font-medium">{pattern.label}</span>
                <span className="ml-2 text-sm text-muted-foreground">
                  {pattern.sentiment === 'positive' ? 'Praise' : 'Issue'} &middot; {feature?.name ?? pattern.featureKey} &middot; {refs.length} cited comments
                </span>
              </summary>
              {refs.map(([id, quote]) => (
                <blockquote key={id} className="mt-3 break-words border-l pl-3 text-sm">{quote}</blockquote>
              ))}
            </details>
          );
        })}
      </section>
    )}
    <h3 id="word-cloud-title" className={cardTitle}>Feature topics by sentiment</h3>
    <p className="text-sm text-muted-foreground">The top nine feature topics by sentiment expressed about each feature. The number is the comments matched to that topic and sentiment; a comment can appear under more than one topic. Unmatched comments are not shown here.</p>
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
      <Cloud title="Positive themes" keywords={counts('positive')} tone="positive" />
      <Cloud title="Negative themes" keywords={counts('negative')} tone="negative" />
      <Cloud title="Mixed themes" keywords={counts('mixed')} tone="mixed" />
    </div>
  </section>;
}
