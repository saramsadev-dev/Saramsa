'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useTheme } from 'next-themes';
import { FloatingPanel } from '@/components/ui/floating-panel';
import { cn } from '@/components/ui/utils';
import type { User } from '@/lib/auth';
import type { UsageSummary } from '@/lib/billingService';
import { menuDivider, menuItem, menuPanel } from './menu';
import { formatTokens, usageBarColor, usageLevel, usagePercent, usageTextColor } from './usage-ring';

const THEMES = [
  { value: 'dark', label: 'Dark' },
  { value: 'light', label: 'Light' },
  { value: 'system', label: 'Auto' },
] as const;

function initials(user: User): string {
  const fromName = [user.firstName, user.lastName]
    .filter(Boolean)
    .map((part) => part!.charAt(0))
    .join('');
  return (fromName || user.email?.charAt(0) || '?').slice(0, 2).toUpperCase();
}

interface AccountMenuProps {
  user: User;
  usage: UsageSummary | null;
  onLogout: () => void | Promise<void>;
}

export function AccountMenu({ user, usage, onLogout }: AccountMenuProps) {
  const [open, setOpen] = useState(false);
  const [mounted, setMounted] = useState(false);
  const { theme, setTheme } = useTheme();
  const anchorRef = useRef<HTMLButtonElement | null>(null);
  const close = useCallback(() => setOpen(false), []);

  useEffect(() => setMounted(true), []);

  const displayName = [user.firstName, user.lastName].filter(Boolean).join(' ') || user.email || 'User';
  const pct = usage ? usagePercent(usage) : 0;
  const level = usageLevel(pct);

  const logout = async () => {
    setOpen(false);
    try {
      await onLogout();
    } catch (error) {
      console.error('Logout error:', error);
    } finally {
      // Redirect either way: a failed logout must not strand the user signed in.
      window.location.href = '/login';
    }
  };

  return (
    <>
      <button
        ref={anchorRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Account: ${displayName}`}
        className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-zinc-800 text-[11px] font-semibold text-white aria-expanded:ring-2 aria-expanded:ring-zinc-300 dark:bg-zinc-200 dark:text-zinc-900 dark:aria-expanded:ring-zinc-700"
      >
        {initials(user)}
      </button>
      {open && (
        <FloatingPanel anchorRef={anchorRef} onClose={close} role="menu" aria-label="Account" className={`${menuPanel} w-64`}>
          <div className="px-2.5 py-2">
            <div className="truncate text-sm text-zinc-900 dark:text-zinc-100">{displayName}</div>
            <div className="truncate text-xs text-zinc-500">{user.email}</div>
          </div>
          {usage && (
            <>
              <div className={menuDivider} />
              <div className="px-2.5 py-2">
                <div className="flex items-baseline text-xs text-zinc-500 dark:text-zinc-400">
                  Tokens this month
                  <span className={cn('ml-auto font-mono tabular-nums', usageTextColor[level])}>
                    {formatTokens(usage.llmTokens.used)} / {formatTokens(usage.llmTokens.limit)}
                  </span>
                </div>
                <div className="mt-2 h-1 rounded-full bg-zinc-200 dark:bg-zinc-800">
                  <div className={cn('h-1 rounded-full', usageBarColor[level])} style={{ width: `${Math.min(pct, 100)}%` }} />
                </div>
              </div>
            </>
          )}
          <div className={menuDivider} />
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              window.location.href = '/settings';
            }}
            className={menuItem}
          >
            Settings
          </button>
          <div className="flex items-center gap-2.5 px-2.5 py-[5px] text-zinc-700 dark:text-zinc-300">
            <span id="nav-theme-label">Theme</span>
            <div role="group" aria-labelledby="nav-theme-label" className="ml-auto flex gap-0.5 rounded-md bg-zinc-100 p-0.5 text-[11px] dark:bg-zinc-900">
              {THEMES.map((option) => {
                const selected = mounted && theme === option.value;
                return (
                  <button
                    key={option.value}
                    type="button"
                    role="menuitemradio"
                    aria-checked={selected}
                    onClick={() => setTheme(option.value)}
                    className={cn(
                      'rounded px-1.5 py-0.5',
                      selected
                        ? 'bg-white text-zinc-900 shadow-sm dark:bg-zinc-700 dark:text-zinc-100'
                        : 'text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200',
                    )}
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>
          </div>
          <div className={menuDivider} />
          <button type="button" role="menuitem" onClick={logout} className={cn(menuItem, 'text-zinc-500 dark:text-zinc-400')}>
            Log out
          </button>
        </FloatingPanel>
      )}
    </>
  );
}
