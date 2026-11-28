'use client';

import { useCallback, useRef, useState } from 'react';
import { Check, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { FloatingPanel } from '@/components/ui/floating-panel';
import type { Workspace } from '@/types/api';
import { Chevron } from './chevron';
import { crumbButton, menuDivider, menuItem, menuLabel, menuPanel } from './menu';

interface WorkspaceSwitcherProps {
  workspaces: Workspace[];
  activeWorkspace: Workspace | null;
  workspacesError: string | null;
  switchWorkspace: (id: string) => Promise<{ success: true } | { success: false; error?: string }>;
}

export function WorkspaceSwitcher({ workspaces, activeWorkspace, workspacesError, switchWorkspace }: WorkspaceSwitcherProps) {
  const [open, setOpen] = useState(false);
  const [switchingId, setSwitchingId] = useState<string | null>(null);
  const anchorRef = useRef<HTMLButtonElement | null>(null);
  const close = useCallback(() => setOpen(false), []);

  // The list failed to load: say so and offer a retry, so an empty list doesn't read as "no workspaces".
  if (workspaces.length === 0 && workspacesError) {
    return (
      <button
        type="button"
        onClick={() => window.location.reload()}
        title={`Workspace context unavailable: ${workspacesError}. Click to retry.`}
        className="rounded-md border border-orange-500/40 bg-orange-500/10 px-2 py-1 text-xs font-medium text-orange-700 dark:text-orange-300"
      >
        Workspace unavailable, retry
      </button>
    );
  }

  const activeId = activeWorkspace?.id ?? null;
  const name = activeWorkspace?.name || 'No workspace';

  const handleSwitch = async (id: string) => {
    if (id === activeId) {
      setOpen(false);
      return;
    }
    setSwitchingId(id);
    try {
      const result = await switchWorkspace(id);
      if (result.success) {
        setOpen(false);
        window.location.reload();
      } else {
        toast.error(result.error || "Couldn't switch workspace. Please try again.");
      }
    } catch (err: any) {
      toast.error(err?.message || "Couldn't switch workspace. Please try again.");
    } finally {
      setSwitchingId(null);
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
        aria-label={`Workspace: ${name}`}
        className={`${crumbButton} shrink-0`}
      >
        <span className="grid h-5 w-5 shrink-0 place-items-center rounded bg-zinc-200 text-[11px] font-semibold text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">
          {name.charAt(0).toUpperCase()}
        </span>
        <span className="hidden max-w-[180px] truncate sm:inline">{name}</span>
        <Chevron />
      </button>
      {open && (
        <FloatingPanel anchorRef={anchorRef} onClose={close} align="start" role="menu" aria-label="Workspaces" className={`${menuPanel} w-64`}>
          {workspaces.length > 0 && (
            <>
              <div className={menuLabel}>Workspaces</div>
              <div className="max-h-56 overflow-y-auto">
                {workspaces.map((workspace) => {
                  const isActive = workspace.id === activeId;
                  return (
                    <button
                      key={workspace.id}
                      type="button"
                      role="menuitemradio"
                      aria-checked={isActive}
                      onClick={() => handleSwitch(workspace.id)}
                      disabled={switchingId === workspace.id}
                      className={`${menuItem} ${isActive ? 'bg-zinc-100 dark:bg-zinc-800/70' : ''}`}
                    >
                      <span className="truncate">{workspace.name || workspace.id}</span>
                      {switchingId === workspace.id ? (
                        <Loader2 className="ml-auto h-3.5 w-3.5 animate-spin text-zinc-500" aria-label="Switching" />
                      ) : isActive ? (
                        <Check className="ml-auto h-3.5 w-3.5 text-zinc-500" aria-hidden="true" />
                      ) : null}
                    </button>
                  );
                })}
              </div>
              <div className={menuDivider} />
            </>
          )}
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              window.location.href = '/settings?tab=workspace';
            }}
            className={`${menuItem} text-zinc-500 dark:text-zinc-400`}
          >
            Workspace settings
          </button>
        </FloatingPanel>
      )}
    </>
  );
}
