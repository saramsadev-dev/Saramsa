/**
 * Shared look of the Insights tab: the original Saramsa colour code. Positive is the brand orange,
 * negative the brand red (--saramsa-gradient-to), neutral a grey; all three are theme tokens in globals.css.
 */

export type Tone = 'positive' | 'negative' | 'neutral' | 'mixed' | 'none';

export const POS = 'var(--sentiment-positive)';
export const NEG = 'var(--sentiment-negative)';
export const NEU = 'var(--sentiment-neutral)';
/** Kept for callers that scoped the neutral colour; the token already follows the theme. */
export const NEU_SCOPE = '';

export const TONE_COLOR: Record<Tone, string> = { positive: POS, negative: NEG, neutral: NEU, mixed: '#8b5cf6', none: '#64748b' };
export const TONE_LABEL: Record<Tone, string> = { positive: 'Positive', negative: 'Negative', neutral: 'Neutral', mixed: 'Mixed', none: 'No opinion' };
export const TONE_TEXT: Record<Tone, string> = {
  positive: 'text-saramsa-brand',
  negative: 'text-saramsa-gradient-to',
  neutral: 'text-muted-foreground',
  mixed: 'text-violet-600',
  none: 'text-slate-500',
};

/** The original card: soft border, translucent card fill, 16px radius. */
export const card = 'rounded-2xl border border-border/60 bg-card/80';
/** Section heading inside a card ("Feature Level Sentiments", "Overall Sentiment Distribution", ...). */
export const cardTitle = 'text-lg font-semibold text-foreground';
export const mono = 'font-mono tabular-nums';
export const chip = 'inline-flex items-center rounded-full bg-secondary/70 px-2 py-0.5 text-xs text-foreground';
export const linkButton =
  'text-xs text-muted-foreground underline underline-offset-2 transition hover:text-foreground disabled:opacity-60';

export const fmt = (n: number) => n.toLocaleString('en-US');

/** `count` as a whole percentage of `total` ("0%" when there is nothing to divide). */
export function shareOf(count: number, total: number): number {
  return total > 0 ? Math.round((count / total) * 100) : 0;
}

/** "November 1, 2026 at 09:30 AM", as the original footer (empty for a missing or invalid date). */
export function longDate(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  return isNaN(d.getTime())
    ? ''
    : d.toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}
