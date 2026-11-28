"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/lib/useAuth";
import { shouldShowNavbar } from "@/lib/auth-pages";
import { BrandLogo } from "./brand-logo";
import { AccountMenu } from "./nav/account-menu";
import { AnalysesMenu } from "./nav/analyses-menu";
import { ProjectSwitcher } from "./nav/project-switcher";
import { projectIdFromPath } from "@/lib/projectRoutes";
import { UsageRing, useUsage } from "./nav/usage-ring";
import { WorkspaceSwitcher } from "./nav/workspace-switcher";

function Separator() {
  return (
    <span aria-hidden="true" className="mx-0.5 shrink-0 text-lg font-light text-zinc-300 dark:text-zinc-700">
      /
    </span>
  );
}

export function Navbar() {
  const pathname = usePathname();
  const { user, isAuthenticated, loading, logout, workspaces, activeWorkspace, workspacesError, switchWorkspace } = useAuth();
  const usage = useUsage(isAuthenticated && !loading);

  if (loading || !shouldShowNavbar(pathname, isAuthenticated)) return null;

  const projectId = projectIdFromPath(pathname);

  return (
    <nav className="sticky top-0 z-100 w-full border-b border-zinc-200 bg-white dark:border-zinc-800/80 dark:bg-background">
      <div className="flex h-13 items-center gap-1 px-4 sm:gap-2 sm:px-5">
        <Link href="/projects" className="shrink-0" aria-label="Projects">
          <BrandLogo size="xs" />
        </Link>
        {isAuthenticated && user && (
          <>
            <Separator />
            <WorkspaceSwitcher
              workspaces={workspaces}
              activeWorkspace={activeWorkspace}
              workspacesError={workspacesError}
              switchWorkspace={switchWorkspace}
            />
            {pathname?.startsWith('/settings') && (
              <>
                <Separator />
                <span className="truncate px-2 py-1 text-sm text-zinc-900 dark:text-zinc-100">Settings</span>
              </>
            )}
            {projectId && (
              <>
                <Separator />
                <ProjectSwitcher projectId={projectId} />
              </>
            )}
            <div className="flex-1" />
            <AnalysesMenu enabled={isAuthenticated && !loading} workspaceId={activeWorkspace?.id ?? null} />
            {usage && <UsageRing usage={usage} />}
            <AccountMenu user={user} usage={usage} onLogout={logout} />
          </>
        )}
      </div>
    </nav>
  );
}
