/**
 * The project page's views: the selected analysis' **Insights** and **User stories** tabs, the
 * full-width project **Settings** (sidebar hidden) and **New analysis** (the Feedback Upload panel).
 */
export type Tab = 'insights' | 'user-stories' | 'settings' | 'new';

/** Which user stories the User stories tab lists: the selected analysis' or the whole project's. */
export type UserStoriesScope = 'analysis' | 'all';

/** The tab shown when the URL names none. */
export const DEFAULT_TAB: Tab = 'insights';

const TABS: readonly Tab[] = ['insights', 'user-stories', 'settings', 'new'];

/** Old `?tab=` values, kept working for bookmarks and links. */
const TAB_ALIASES: Record<string, Tab> = { overview: 'insights', work: 'user-stories' };

/**
 * The tab a project opens on once its analysis history has loaded, or null to keep the current
 * one. An empty project lands on "New analysis", but only when nothing asked for a tab: an
 * explicit `?tab=` (or a tab the user already picked) is never overridden.
 */
export function landingTab(opts: { requested: Tab | undefined | null; runCount: number }): Tab | null {
  if (opts.requested) return null;
  return opts.runCount === 0 ? 'new' : null;
}

/** Reads `?tab=` into a tab (old names included), or undefined when absent or unknown. */
export function parseTabParam(value: string | null | undefined): Tab | undefined {
  if (!value) return undefined;
  if ((TABS as readonly string[]).includes(value)) return value as Tab;
  return TAB_ALIASES[value];
}

/** Reads `?scope=`: `all` lists every analysis' user stories; anything else is the selected one's. */
export function parseScopeParam(value: string | null | undefined): UserStoriesScope | undefined {
  if (value === 'all') return 'all';
  if (value === 'analysis') return 'analysis';
  return undefined;
}

/** The `?tab=` value a tab writes: none for the default tab. */
export function tabParam(tab: Tab): string | null {
  return tab === DEFAULT_TAB ? null : tab;
}
