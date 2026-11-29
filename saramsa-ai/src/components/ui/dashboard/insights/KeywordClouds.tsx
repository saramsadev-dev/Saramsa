'use client';

import type { FeatureSentiment } from '@/types/analysis';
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
export function KeywordClouds({ features }: { features: FeatureSentiment[] }) {
  const counts = (tone: 'positive' | 'negative' | 'mixed') => features.map((f) => ({ text: f.name, count: f.sentiment_counts[tone] ?? 0 }));
  return <section aria-labelledby="word-cloud-title" className="space-y-4">
    <h3 id="word-cloud-title" className={cardTitle}>Feature topics by sentiment</h3>
    <p className="text-sm text-muted-foreground">The top nine feature topics by sentiment expressed about each feature. The number is the comments matched to that topic and sentiment; a comment can appear under more than one topic. Unmatched comments are not shown here.</p>
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
      <Cloud title="Positive themes" keywords={counts('positive')} tone="positive" />
      <Cloud title="Negative themes" keywords={counts('negative')} tone="negative" />
      <Cloud title="Mixed themes" keywords={counts('mixed')} tone="mixed" />
    </div>
  </section>;
}
