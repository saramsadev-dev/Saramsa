'use client';

import { useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';

const GAP = 6;
const EDGE = 8;

interface FloatingPanelProps {
  /** The element the panel is attached to (e.g. the button that opened it). */
  anchorRef: RefObject<HTMLElement | null>;
  onClose: () => void;
  children: ReactNode;
  className?: string;
  role?: string;
  'aria-label'?: string;
  /** Line the panel up with the anchor's left edge (`start`) or right edge (`end`). */
  align?: 'start' | 'end';
}

/**
 * A panel that floats above the page next to its anchor, rendered in a portal so
 * it never stretches or scrolls the container the anchor sits in. It opens below
 * the anchor, flips above when there is no room, stays inside the viewport, and
 * closes on an outside click, Escape, scroll or resize.
 */
export function FloatingPanel({ anchorRef, onClose, children, className, role, align = 'end', ...aria }: FloatingPanelProps) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const [position, setPosition] = useState<{ top: number; left: number } | null>(null);

  useLayoutEffect(() => {
    const anchor = anchorRef.current;
    const panel = panelRef.current;
    if (!anchor || !panel) return;
    const a = anchor.getBoundingClientRect();
    const { width, height } = panel.getBoundingClientRect();
    const fitsBelow = a.bottom + GAP + height <= window.innerHeight - EDGE;
    const top = fitsBelow ? a.bottom + GAP : Math.max(EDGE, a.top - GAP - height);
    const preferred = align === 'start' ? a.left : a.right - width;
    const left = Math.min(Math.max(EDGE, preferred), window.innerWidth - width - EDGE);
    setPosition({ top, left });
  }, [anchorRef, align]);

  useLayoutEffect(() => {
    const onPointer = (event: MouseEvent) => {
      const target = event.target as Node;
      if (panelRef.current?.contains(target) || anchorRef.current?.contains(target)) return;
      onClose();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    const onMove = (event: Event) => {
      if (panelRef.current?.contains(event.target as Node)) return;
      onClose();
    };
    document.addEventListener('mousedown', onPointer);
    document.addEventListener('keydown', onKey);
    window.addEventListener('scroll', onMove, true);
    window.addEventListener('resize', onMove);
    return () => {
      document.removeEventListener('mousedown', onPointer);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', onMove, true);
      window.removeEventListener('resize', onMove);
    };
  }, [anchorRef, onClose]);

  if (typeof document === 'undefined') return null;
  return createPortal(
    <div
      ref={panelRef}
      role={role}
      {...aria}
      // React events bubble through portals to the React parent; keep clicks here from reaching it.
      onClick={(e) => e.stopPropagation()}
      style={{ position: 'fixed', top: position?.top ?? 0, left: position?.left ?? 0, visibility: position ? 'visible' : 'hidden' }}
      className={className}
    >
      {children}
    </div>,
    document.body,
  );
}
