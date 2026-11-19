/** Data rows of a CSV text (header excluded, blank lines skipped, quoted line breaks kept in their row). */
export function countCsvRows(text: string): number {
  let rows = 0;
  let inQuotes = false;
  let rowHasContent = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '"') {
      inQuotes = !inQuotes;
      rowHasContent = true;
    } else if (ch === '\n' && !inQuotes) {
      if (rowHasContent) rows++;
      rowHasContent = false;
    } else if (ch !== '\r' && ch.trim() !== '') {
      rowHasContent = true;
    }
  }
  if (rowHasContent) rows++;
  return Math.max(0, rows - 1);
}
