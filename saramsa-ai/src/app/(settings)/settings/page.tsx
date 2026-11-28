"use client";

import { useEffect, useState } from "react";
import { cn } from "@/components/ui/utils";
import { AccountSection } from "@/components/ui/settings/AccountSection";
import { BillingSection } from "@/components/ui/settings/BillingSection";
import { FeedbackSourcesSection, WorkItemToolsSection } from "@/components/ui/settings/ConnectionsSections";
import { MembersSection } from "@/components/ui/settings/MembersSection";
import { PromptSettingsPage } from "@/components/ui/settings/PromptSettingsPage";
import { WorkspaceSection } from "@/components/ui/settings/WorkspaceSection";
import { SETTINGS_NAV, tabFromQuery, type SettingsTab } from "@/components/ui/settings/tabs";
import { useAuth } from "@/lib/useAuth";

/** Master switch for the Prompts settings tab. Off while the raw prompt text
 *  is considered internal. Nothing else needs changing to restore it. */
const SHOW_PROMPT_SETTINGS = false;

export default function SettingsPage() {
  const { user } = useAuth();
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    setMounted(true);
  }, []);
  // Compute superadmin only after client mount so the Prompts tab can't
  // appear on the SSR pass and disappear on the client — that swap was
  // triggering a hydration mismatch.
  const isSuperadmin = mounted && !!user?.isPlatformAdmin;
  // Temporarily hidden: this tab renders our raw system/technical prompts in
  // the UI. The page component is deliberately left in place — flip this to
  // `true` to bring the tab back (see settings/PromptSettingsPage.tsx).
  // Hiding it here covers the menu, the ?tab=prompts deep link, and the
  // rendered panel; the /work-items/prompts API is unaffected.
  const canSeePrompts = SHOW_PROMPT_SETTINGS && isSuperadmin;
  const [activeTab, setActiveTab] = useState<SettingsTab | null>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const tab = tabFromQuery(params, canSeePrompts);
    setActiveTab(tab);
    // A hidden, retired or unknown ?tab= (e.g. ?tab=prompts) opens another tab: make the URL say so.
    const asked = params.get("tab");
    if (asked !== null && asked !== tab) {
      params.set("tab", tab);
      window.history.replaceState(window.history.state, "", `${window.location.pathname}?${params.toString()}`);
    }
  }, [canSeePrompts]);

  const nav = canSeePrompts
    ? [...SETTINGS_NAV, { group: "Platform", items: [{ key: "prompts" as const, label: "Prompts" }] }]
    : SETTINGS_NAV;

  const select = (key: SettingsTab) => {
    setActiveTab(key);
    const params = new URLSearchParams(window.location.search);
    params.set("tab", key);
    window.history.replaceState({}, "", `${window.location.pathname}?${params.toString()}`);
  };

  return (
    <div className="flex h-full flex-col bg-background text-foreground sm:flex-row">
      <nav
        aria-label="Settings"
        className="flex-none overflow-x-auto border-b border-zinc-200 bg-zinc-50 px-4 py-2 sm:w-[240px] sm:overflow-y-auto sm:border-b-0 sm:border-r sm:px-3 sm:py-5 dark:border-zinc-800 dark:bg-card"
      >
        <div className="flex min-w-max gap-1 sm:block sm:min-w-0">
          {nav.map(({ group, items }, gi) => (
            <div key={group} role="group" aria-labelledby={`settings-group-${gi}`} className="flex gap-1 sm:block">
              <div
                id={`settings-group-${gi}`}
                className={cn(
                  "hidden px-3 pb-2 text-[11px] font-medium uppercase tracking-[.08em] text-zinc-500 sm:block",
                  gi ? "mt-4 border-t border-zinc-200 pt-4 dark:border-zinc-800/80" : "pt-1",
                )}
              >
                {group}
              </div>
              {items.map(({ key, label }) => {
                const selected = activeTab === key;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => select(key)}
                    aria-current={selected ? "page" : undefined}
                    className={cn(
                      "block w-full whitespace-nowrap rounded-lg px-3 py-[7px] text-left text-[14px] transition",
                      selected
                        ? "bg-zinc-200/70 font-medium text-zinc-900 dark:bg-zinc-800/70 dark:text-zinc-50"
                        : "text-zinc-600 hover:text-zinc-900 dark:text-zinc-300 dark:hover:text-zinc-50",
                    )}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </nav>

      <div className="min-h-0 min-w-0 flex-1 overflow-y-auto px-4 py-6 sm:px-8 sm:py-8 lg:px-12">
        <div className={activeTab === "members" ? "max-w-[1060px]" : "max-w-[720px]"}>
          {activeTab === "account" && <AccountSection />}
          {activeTab === "workspace" && <WorkspaceSection />}
          {activeTab === "members" && <MembersSection />}
          {activeTab === "billing" && <BillingSection />}
          {activeTab === "sources" && <FeedbackSourcesSection />}
          {activeTab === "tools" && <WorkItemToolsSection />}
          {activeTab === "prompts" && canSeePrompts && <PromptSettingsPage />}
        </div>
      </div>
    </div>
  );
}
