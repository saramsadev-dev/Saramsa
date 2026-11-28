'use client';

import { card, cardTitle } from './insightsUi';

/** One step darker than the tiles' colours, so the faded small words keep 4.5:1. */
const CLOUD_TEXT = {
  positive: 'text-green-800 dark:text-green-400',
  negative: 'text-red-700 dark:text-red-400',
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
    <section aria-labelledby={id} className={`p-4 sm:p-5 ${card}`}>
      <h3 id={id} className={`font-normal ${cardTitle}`}>
        {title}
      </h3>
      <p className="mt-0.5 text-xs text-zinc-500">{subtitle}</p>
      {words.length === 0 ? (
        <p className="grid min-h-[140px] place-items-center text-sm text-zinc-500">No {tone} keywords in this analysis</p>
      ) : (
        <ul className="mt-4 flex min-h-[140px] flex-wrap content-center items-baseline justify-center gap-x-5 gap-y-2 px-2 text-center leading-none">
          {words.map((w) => (
            <li
              key={w.text}
              className={CLOUD_TEXT[tone]}
              style={{
                // At least 13px and 85% opacity: the smallest words stay above 4.5:1.
                fontSize: `${(13 + w.weight * 15).toFixed(1)}px`,
                opacity: 0.85 + w.weight * 0.15,
                fontWeight: w.weight > 0.5 ? 500 : 400,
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
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
      <Cloud title="Positive keywords" subtitle="What people praise most" keywords={positive} tone="positive" />
      <Cloud title="Negative keywords" subtitle="What people complain about most" keywords={negative} tone="negative" />
    </div>
  );
}
