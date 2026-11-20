/**
 * The name to show for an analysis run. Runs used to be auto-named "Run 2026-11-19 21:23 UTC";
 * those (and nameless ones) show as "Analysis #n", the API's default name; any other stored
 * name (users can rename runs) is shown as is.
 */
export function runName(name: string | null | undefined, displayNumber: number | null | undefined): string {
  const raw = name?.trim();
  const looksAuto = !!raw && (/^run\s+\d{4}-\d{2}-\d{2}/i.test(raw) || /\butc\b/i.test(raw) || /^\d{4}-\d{2}-\d{2}/.test(raw));
  if (raw && !looksAuto) return raw;
  return displayNumber != null ? `Analysis #${displayNumber}` : 'Analysis';
}
