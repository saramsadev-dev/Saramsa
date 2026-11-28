'use client';

import { useState } from 'react';
import { getApiErrorMessage } from '@/lib/apiRequest';
import type { WorkItem } from '@/types/api';
import { actionBtn } from './WorkItemDetail';
import { ModalShell, dangerBtn } from './ModalShell';

/**
 * Confirm a hard delete of one or more user stories. Unlike Remove (dismiss), this cannot be
 * undone: the stories are gone from Saramsa (tickets already created in the tool stay there).
 */
export function DeleteStoriesModal({
  items,
  onCancel,
  onConfirm,
}: {
  items: WorkItem[];
  onCancel: () => void;
  /** Deletes; rejects with the API error on failure. */
  onConfirm: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const one = items.length === 1;
  const title = one ? 'Delete this user story?' : `Delete ${items.length} user stories?`;

  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      await onConfirm();
    } catch (err) {
      setError(getApiErrorMessage(err, 'Could not delete. Please try again.'));
      setBusy(false);
    }
  };

  return (
    <ModalShell label={title} onClose={onCancel} dismissable={!busy}>
      <div className="text-lg text-zinc-950 dark:text-zinc-50">{title}</div>
      <p className="mt-1 text-sm text-zinc-500">
        This cannot be undone. {one ? 'It is' : 'They are'} deleted for everyone in the project
        {items.some((i) => i.pushStatus === 'pushed') ? '; tickets already created in your tool are kept' : ''}. To hide{' '}
        {one ? 'it' : 'them'} but keep a record, use Remove instead.
      </p>
      <ul className="mt-4 max-h-48 space-y-1 overflow-y-auto text-sm text-zinc-800 dark:text-zinc-200">
        {items.slice(0, 50).map((i) => (
          <li key={i.id} className="truncate">
            – {i.title}
          </li>
        ))}
        {items.length > 50 && <li className="text-zinc-500">and {items.length - 50} more</li>}
      </ul>
      {error && <p className="mt-3 text-sm text-red-600 dark:text-red-400">{error}</p>}
      <div className="mt-6 flex justify-end gap-2">
        <button type="button" disabled={busy} onClick={onCancel} className={actionBtn}>
          Cancel
        </button>
        <button type="button" disabled={busy} onClick={() => void confirm()} className={dangerBtn}>
          {busy ? 'Deleting…' : one ? 'Delete' : `Delete ${items.length}`}
        </button>
      </div>
    </ModalShell>
  );
}
