'use client';

import { card, cardTitle } from './insightsUi';

/** The original cloud colours: brand orange for praise, brand red for complaints. */
const CLOUD_TEXT = {
  positive: 'text-saramsa-brand',
  negative: 'text-saramsa-gradient-to',
} as const;

/** Keywords per cloud (the backend lists them most frequent first). */
export const CLOUD_SIZE = 9;

export type CloudWord = { text: string; weight: number };

/**
 * The top keywords sized by rank (1 = first, 0 = last), ordered so the biggest
 * sit in the middle and the smallest at the edges.
 */
export function cloudWords(keywords: string[], limit = CLOUD_SIZE): CloudWord[] {
  const top = Array.from(new Set(keywords.map((k) => k.trim()).filter(Boolean))).slice(0, limit);
  const ordered: CloudWord[] = [];
  top.forEach((text, i) => {
    const word = { text, weight: top.length > 1 ? 1 - i / (top.length - 1) : 0.6 };
    if (i % 2 === 0) ordered.push(word);
    else ordered.unshift(word);
  });
  return ordered;
}

function Cloud({ title, subtitle, keywords, tone }: { title: string; subtitle: string; keywords: string[]; tone: 'positive' | 'negative' }) {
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
export function KeywordClouds({ positive, negative }: { positive: string[]; negative: string[] }) {
  return (
    <section aria-labelledby="word-cloud-title" className="space-y-4">
      <h3 id="word-cloud-title" className={cardTitle}>
        Word Cloud Analysis
      </h3>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Cloud
          title="Positive Sentiments"
          subtitle="Display top sentiments which has a positive tone in the feedback"
          keywords={positive}
          tone="positive"
        />
        <Cloud
          title="Negative Sentiments"
          subtitle="Display top sentiments which has a negative tone in the feedback"
          keywords={negative}
          tone="negative"
        />
      </div>
    </section>
  );
}
