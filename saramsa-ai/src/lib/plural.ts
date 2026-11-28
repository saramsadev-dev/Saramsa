/**
 * The noun for a count: `plural(1, 'mention')` is "mention", `plural(3, 'mention')` "mentions".
 * Pass the plural form when it isn't the singular plus "s" (`plural(n, 'analysis', 'analyses')`).
 */
export function plural(count: number, one: string, many = `${one}s`): string {
  return count === 1 ? one : many;
}

/** The count and its noun: `countOf(1, 'mention')` is "1 mention". */
export function countOf(count: number, one: string, many?: string): string {
  return `${count.toLocaleString('en-US')} ${plural(count, one, many)}`;
}
