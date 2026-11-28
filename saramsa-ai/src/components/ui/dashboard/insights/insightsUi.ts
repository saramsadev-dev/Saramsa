/** Shared look of the Insights tab: the 3003 zinc palette with green / zinc / red sentiment. */

export type Tone = 'positive' | 'negative' | 'neutral';

export const POS = '#22c55e';
export const NEG = '#ef4444';
/** Neutral is a CSS variable so it follows the theme; set by `NEU_SCOPE` on a parent. */
export const NEU = 'var(--neutral-slice)';
export const NEU_SCOPE = '[--neutral-slice:#a1a1aa] dark:[--neutral-slice:#52525b]';

export const TONE_COLOR: Record<Tone, string> = { positive: POS, negative: NEG, neutral: NEU };
export const TONE_LABEL: Record<Tone, string> = { positive: 'Positive', negative: 'Negative', neutral: 'Neutral' };
/** Text colours that keep 4.5:1 on white and on the dark surface. */
export const TONE_TEXT: Record<Tone, string> = {
  positive: 'text-green-700 dark:text-green-400',
  negative: 'text-red-600 dark:text-red-400',
  neutral: 'text-zinc-500',
};

export const card = 'rounded-xl bg-white ring-1 ring-zinc-200 dark:bg-transparent dark:ring-zinc-800';
export const cardTitle = 'text-sm text-zinc-800 dark:text-zinc-200';
export const mono = 'font-mono tabular-nums';
export const chip = 'rounded-md bg-zinc-100 px-2 py-0.5 text-xs text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400';
export const linkButton =
  'text-xs text-zinc-600 underline underline-offset-2 transition hover:text-zinc-900 disabled:opacity-60 dark:text-zinc-400 dark:hover:text-zinc-100';

export const fmt = (n: number) => n.toLocaleString('en-US');

/** `count` as a whole percentage of `total` ("0%" when there is nothing to divide). */
export function shareOf(count: number, total: number): number {
  return total > 0 ? Math.round((count / total) * 100) : 0;
}

/** "Nov 1, 2026" (empty for a missing or invalid date). */
export function longDate(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  return isNaN(d.getTime()) ? '' : d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}
