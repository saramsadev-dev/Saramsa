'use client';

import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';

const GAP = 6;
const EDGE = 8;

/** The focusable items of a `role="menu"` panel, in order. */
const MENU_ITEMS = '[role="menuitem"],[role="menuitemradio"],[role="menuitemcheckbox"]';

export function menuItemsOf(panel: HTMLElement | null): HTMLElement[] {
  if (!panel) return [];
  return Array.from(panel.querySelectorAll<HTMLElement>(MENU_ITEMS)).filter(
    (el) => !el.hasAttribute('disabled') && el.getAttribute('aria-disabled') !== 'true',
  );
}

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
 * closes on an outside click, Escape, scroll or resize. Escape hands focus back to the anchor.
 *
 * With `role="menu"` it follows the WAI-ARIA menu pattern: focus moves to the first item on
 * open, ArrowUp/ArrowDown (wrapping), Home and End move between items, Enter/Space activate
 * the focused item, and Tab closes the menu and returns focus to the anchor. Items need
 * role="menuitem" (or menuitemradio/menuitemcheckbox).
 */
export function FloatingPanel({ anchorRef, onClose, children, className, role, align = 'end', ...aria }: FloatingPanelProps) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const [position, setPosition] = useState<{ top: number; left: number } | null>(null);
  const isMenu = role === 'menu';
  const focusedOnOpen = useRef(false);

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
      if (event.key !== 'Escape') return;
      onClose();
      anchorRef.current?.focus();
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

  // A menu takes focus once it is visible (a hidden element can't be focused).
  useEffect(() => {
    if (!isMenu || !position || focusedOnOpen.current) return;
    focusedOnOpen.current = true;
    if (panelRef.current?.contains(document.activeElement)) return;
    menuItemsOf(panelRef.current)[0]?.focus();
  }, [isMenu, position]);

  const onMenuKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    const items = menuItemsOf(panelRef.current);
    if (items.length === 0) return;
    const index = items.indexOf(document.activeElement as HTMLElement);
    let next: number | null = null;
    switch (event.key) {
      case 'ArrowDown':
        next = index < 0 ? 0 : (index + 1) % items.length;
        break;
      case 'ArrowUp':
        next = index < 0 ? items.length - 1 : (index - 1 + items.length) % items.length;
        break;
      case 'Home':
        next = 0;
        break;
      case 'End':
        next = items.length - 1;
        break;
      case 'Tab':
        event.preventDefault();
        onClose();
        anchorRef.current?.focus();
        return;
      case 'Enter':
      case ' ': {
        const current = items[index];
        // Buttons activate themselves; links and other elements get a click.
        if (current && current.tagName !== 'BUTTON') {
          event.preventDefault();
          current.click();
        }
        return;
      }
      default:
        return;
    }
    event.preventDefault();
    items[next]?.focus();
  };

  if (typeof document === 'undefined') return null;
  return createPortal(
    <div
      ref={panelRef}
      role={role}
      {...aria}
      // React events bubble through portals to the React parent; keep clicks here from reaching it.
      onClick={(e) => e.stopPropagation()}
      onKeyDown={isMenu ? onMenuKeyDown : undefined}
      style={{ position: 'fixed', top: position?.top ?? 0, left: position?.left ?? 0, visibility: position ? 'visible' : 'hidden' }}
      className={className}
    >
      {children}
    </div>,
    document.body,
  );
}
