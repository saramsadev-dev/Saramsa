'use client';

import { card, cardTitle } from './insightsUi';

/** The original cloud colours: brand orange for praise, brand red for complaints. */
const CLOUD_TEXT = {
  positive: 'text-saramsa-brand',
  negative: 'text-saramsa-gradient-to',
} as const;

/** Words per cloud, ranked by the number of feedback records containing each word. */
export const CLOUD_SIZE = 9;

export type WordCount = { text: string; count: number };
export type CloudWord = WordCount & { weight: number };

/**
 * The top keywords sized by rank (1 = first, 0 = last), ordered so the biggest
 * sit in the middle and the smallest at the edges.
 */
export function cloudWords(keywords: WordCount[], limit = CLOUD_SIZE): CloudWord[] {
  const seen = new Set<string>();
  const top = [...keywords].filter((k) => k.text.trim() && k.count > 0).sort((a, b) => b.count - a.count || a.text.localeCompare(b.text))
    .filter((k) => { const key = k.text.trim().toLowerCase(); if (seen.has(key)) return false; seen.add(key); return true; }).slice(0, limit);
  const ordered: CloudWord[] = [];
  const max = top[0]?.count ?? 1;
  top.forEach((item, i) => {
    const word = { ...item, text: item.text.trim(), weight: item.count / max };
    if (i % 2 === 0) ordered.push(word);
    else ordered.unshift(word);
  });
  return ordered;
}

function Cloud({ title, subtitle, keywords, tone }: { title: string; subtitle: string; keywords: WordCount[]; tone: 'positive' | 'negative' }) {
  const words = cloudWords(keywords);
  const id = `keyword-cloud-${tone}`;
  return (
    <section aria-labelledby={id} className={`p-4 shadow-sm sm:p-6 ${card}`}>
      <h3 id={id} className={cardTitle}>
        {title}
      </h3>
      <p className="mt-1.5 text-sm text-muted-foreground">{subtitle}</p>
      {words.length === 0 ? (
        <p className="mt-4 grid min-h-[180px] place-items-center rounded-xl bg-secondary/40 text-sm text-muted-foreground">
          No {tone} keywords in this analysis
        </p>
      ) : (
        <ul className="mt-4 flex min-h-[180px] flex-wrap content-center items-baseline justify-center gap-x-5 gap-y-2 rounded-xl bg-secondary/40 px-4 py-6 text-center leading-none">
          {words.map((w) => (
            <li
              key={w.text}
              className={CLOUD_TEXT[tone]}
              title={`${w.count} feedback ${w.count === 1 ? 'record' : 'records'}`}
              aria-label={`${w.text}, ${w.count} feedback ${w.count === 1 ? 'record' : 'records'}`}
              style={{
                // At least 13px and 85% opacity: the smallest words stay above 4.5:1.
                fontSize: `${(13 + w.weight * 15).toFixed(1)}px`,
                opacity: 0.85 + w.weight * 0.15,
                fontWeight: 500,
                letterSpacing: '-0.01em',
              }}
            >
              {w.text}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Two clouds of the run's praise and complaint keywords. */
export function KeywordClouds({ counts }: { counts: { positive: WordCount[]; negative: WordCount[] } | null }) {
  return (
    <section aria-labelledby="word-cloud-title" className="space-y-4">
      <h3 id="word-cloud-title" className={cardTitle}>
        Word Cloud Analysis
      </h3>
      {!counts ? <p className="text-sm text-muted-foreground">Word frequencies are unavailable for this analysis. Run a new analysis to see them.</p> : <>
      <p className="text-sm text-muted-foreground">English words occurring in feedback classified by overall sentiment. Word size shows how many feedback records contain the word; an individual word may express a different sentiment from the whole comment.</p>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Cloud
          title="Words in Positive Feedback"
          subtitle="Number of positive feedback records containing each word"
          keywords={counts.positive}
          tone="positive"
        />
        <Cloud
          title="Words in Negative Feedback"
          subtitle="Number of negative feedback records containing each word"
          keywords={counts.negative}
          tone="negative"
        />
      </div>
      </>}
    </section>
  );
}
