'use client';

import { useEffect, useRef, type ReactNode } from 'react';
import { useDialogFocus } from '@/lib/useDialogFocus';

export const primaryBtn =
  'inline-flex h-9 items-center justify-center gap-2 rounded-lg bg-orange-500 px-4 text-sm font-medium text-zinc-950 transition hover:bg-orange-400 disabled:cursor-not-allowed disabled:bg-zinc-200 disabled:text-zinc-500 dark:disabled:bg-zinc-800';
export const dangerBtn =
  'inline-flex h-9 items-center justify-center gap-2 rounded-lg bg-red-600 px-4 text-sm font-medium text-white transition hover:bg-red-500 disabled:cursor-not-allowed disabled:opacity-50';

/**
 * A centred modal panel over a dimmed page. Escape and a click outside call `onClose`
 * (pass `dismissable={false}` while something is in flight). Focus is trapped inside.
 */
export function ModalShell({
  label,
  onClose,
  dismissable = true,
  width = 'max-w-[480px]',
  children,
}: {
  label: string;
  onClose: () => void;
  dismissable?: boolean;
  width?: string;
  children: ReactNode;
}) {
  const panel = useRef<HTMLDivElement | null>(null);
  useDialogFocus(panel);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.stopPropagation();
      if (dismissable) onClose();
    };
    // Capture: the tab's own window-level shortcuts never see keys meant for the dialog.
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [dismissable, onClose]);

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-4" onClick={() => dismissable && onClose()}>
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
        data-modal
        onClick={(e) => e.stopPropagation()}
        className={`max-h-[90vh] w-full overflow-y-auto rounded-2xl bg-white p-6 shadow-xl ring-1 ring-zinc-200 outline-none dark:bg-card dark:ring-zinc-800 ${width}`}
      >
        {children}
      </div>
    </div>
  );
}
