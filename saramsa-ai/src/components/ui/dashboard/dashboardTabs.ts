export type Tab = 'overview' | 'work' | 'new' | 'settings';

/**
 * The tab a project opens on once its analysis history has loaded, or null to keep the current
 * one. An empty project lands on "New analysis", but only when nothing asked for a tab: an
 * explicit `?tab=` (or a tab the user already picked) is never overridden.
 */
export function landingTab(opts: { requested: Tab | undefined | null; runCount: number }): Tab | null {
  if (opts.requested) return null;
  return opts.runCount === 0 ? 'new' : null;
}

/** Reads `?tab=` into a tab, or undefined when absent or unknown. */
export function parseTabParam(value: string | null | undefined): Tab | undefined {
  return value === 'settings' || value === 'work' || value === 'new' || value === 'overview' ? value : undefined;
}
