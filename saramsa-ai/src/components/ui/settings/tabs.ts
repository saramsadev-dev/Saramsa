export type SettingsTab = 'account' | 'workspace' | 'members' | 'billing' | 'sources' | 'tools' | 'prompts';

export const SETTINGS_NAV: { group: string; items: { key: SettingsTab; label: string }[] }[] = [
  { group: 'You', items: [{ key: 'account', label: 'Account' }] },
  {
    group: 'Workspace',
    items: [
      { key: 'workspace', label: 'General' },
      { key: 'members', label: 'Members' },
      { key: 'billing', label: 'Billing' },
    ],
  },
  {
    group: 'Connections',
    items: [
      { key: 'sources', label: 'Feedback sources' },
      { key: 'tools', label: 'Work item tools' },
    ],
  },
];

/** Tab values from links that predate the current menu. */
const LEGACY_TABS: Record<string, SettingsTab> = {
  general: 'account',
  profile: 'account',
  integrations: 'tools',
};

const TABS = new Set<string>(SETTINGS_NAV.flatMap((g) => g.items.map((i) => i.key)));

/** The tab a /settings URL opens. The Slack install callback lands on /settings without a tab. */
export function tabFromQuery(params: URLSearchParams, canSeePrompts: boolean): SettingsTab {
  if (params.has('slack_connected') || params.has('slack_error')) return 'sources';
  const tab = params.get('tab') ?? '';
  if (tab === 'prompts') return canSeePrompts ? 'prompts' : 'account';
  if (TABS.has(tab)) return tab as SettingsTab;
  return LEGACY_TABS[tab] ?? 'account';
}
