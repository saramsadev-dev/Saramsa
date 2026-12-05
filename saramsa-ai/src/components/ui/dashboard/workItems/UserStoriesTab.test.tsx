import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import rootReducer from '@/store/rootReducer';
import type { ApiProject, WorkItem } from '@/types/api';

vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => '/projects/p1/dashboard/',
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock('@/lib/apiRequest', () => ({
  apiRequest: vi.fn(async () => ({ data: { items: [], total: 0 } })),
  getApiErrorMessage: (_e: unknown, fallback: string) => fallback,
}));

const api = vi.hoisted(() => ({
  listAllWorkItems: vi.fn(),
  listWorkItems: vi.fn(),
  listUserStories: vi.fn(),
  getFeatureTaxonomy: vi.fn(),
  getWorkItemStats: vi.fn(),
  checkWorkItemQuality: vi.fn(),
  pushWorkItems: vi.fn(),
  pushWorkItem: vi.fn(),
  bulkApproveWorkItems: vi.fn(),
  approveWorkItem: vi.fn(),
  deleteWorkItem: vi.fn(),
  bulkDeleteWorkItems: vi.fn(),
  dismissWorkItem: vi.fn(),
  reopenWorkItem: vi.fn(),
  snoozeWorkItem: vi.fn(),
  updateWorkItem: vi.fn(),
  mergeWorkItems: vi.fn(),
  rewriteWorkItem: vi.fn(),
  startGeneration: vi.fn(),
  waitForUserStory: vi.fn(),
}));
vi.mock('@/lib/workItemsApi', () => api);

import { UserStoriesTab } from './UserStoriesTab';

const wi = (over: Partial<WorkItem>): WorkItem =>
  ({
    id: 'w',
    projectId: 'p1',
    userStoryId: 's1',
    title: 'Title',
    description: 'A description long enough',
    acceptanceCriteria: 'Given x then y',
    businessValue: '',
    effort: '',
    type: 'bug',
    priority: 'high',
    severity: 'major',
    category: '',
    featureKey: 'refunds',
    tags: [],
    evidence: [],
    affectedSegments: { plans: {}, personas: {}, platforms: {}, avgRating: null },
    priorityBreakdown: null,
    status: 'pending',
    snoozedUntil: null,
    dismissReason: null,
    mergedIntoId: null,
    statusChangedAt: null,
    statusChangedById: null,
    pushStatus: 'not_pushed',
    pushError: null,
    pushedAt: null,
    external: null,
    createdAt: '2026-11-01T00:00:00Z',
    updatedAt: '2026-11-01T00:00:00Z',
    ...over,
  }) as WorkItem;

const ITEMS = [
  wi({ id: 'a', title: 'Fix refunds', priority: 'critical', type: 'bug' }),
  wi({ id: 'b', title: 'Add dark mode', priority: 'low', type: 'feature', featureKey: null }),
  wi({ id: 'c', title: 'Already sent', pushStatus: 'pushed', status: 'approved', external: { provider: 'jira', id: '1', key: 'WEB-7', url: 'https://x/WEB-7' } }),
];

const project = (linked: boolean): ApiProject => ({
  id: 'p1',
  workspaceId: 'ws',
  name: 'P',
  description: '',
  status: 'active',
  externalLinks: linked ? [{ provider: 'jira', externalId: '10', externalKey: 'WEB', integrationAccountId: 'acc' }] : [],
  role: 'editor',
  lastViewedAt: null,
  canDelete: false,
  createdAt: '',
  updatedAt: '',
});

function renderTab(props: Partial<React.ComponentProps<typeof UserStoriesTab>> = {}) {
  const store = configureStore({ reducer: rootReducer, middleware: (g) => g({ serializableCheck: false }) });
  return render(
    <Provider store={store}>
      <UserStoriesTab
        projectId="p1"
        project={project(true)}
        analysisRunId="run1"
        canEdit
        featureNames={{ refunds: 'Refunds' }}
        {...props}
      />
    </Provider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  Element.prototype.scrollIntoView = vi.fn();
  // Most tests read the one list by impact; the area view has its own tests below.
  window.localStorage.setItem('saramsa.userStories.view', 'impact');
  api.listAllWorkItems.mockResolvedValue(ITEMS);
  api.listWorkItems.mockResolvedValue({ items: ITEMS, total: ITEMS.length, limit: 200, offset: 0 });
  api.listUserStories.mockResolvedValue({ items: [{ id: 's1', status: 'completed' }], total: 1, limit: 20, offset: 0 });
  api.getFeatureTaxonomy.mockResolvedValue({ features: [{ key: 'refunds', name: 'Refunds' }, { key: 'search', name: 'Search' }] });
  api.getWorkItemStats.mockResolvedValue({ pending: 2, snoozed: 0, approved: 1, dismissed: 0, approvedThisWeek: 1, dismissedThisWeek: 0 });
  api.checkWorkItemQuality.mockResolvedValue({ totalItems: 1, itemsWithIssues: 0, issues: [], allowPushWithWarnings: false });
});

describe('UserStoriesTab', () => {
  test('shows when the generation limit omitted proposed items', async () => {
    api.listUserStories.mockResolvedValue({ items: [{ id: 's1', title: 'Finance review', status: 'completed', report: { cappedDropped: 29 } }], total: 1 });
    renderTab();
    expect(await screen.findByText(/Finance review: 29 proposed items were omitted by the generation limit/)).toBeInTheDocument();
  });

  test('scopes to the selected analysis, with nothing ticked by default', async () => {
    renderTab();
    expect(await screen.findByRole('option', { name: /Fix refunds/ })).toBeInTheDocument();
    expect(api.listAllWorkItems).toHaveBeenCalledWith('p1', { analysisRunId: 'run1' });
    expect(screen.getByRole('heading', { name: /User stories/ })).toHaveTextContent('2 draft · 1 sent');
    expect(document.querySelector('[data-destination]')).toHaveTextContent('WEB in Jira');
    // Bulk actions only show once something is ticked.
    expect(document.querySelector('[data-bulk-actions]')).toBeNull();
    expect(screen.getByRole('checkbox', { name: 'Select all 2 drafts' })).toHaveAttribute('aria-checked', 'false');
    for (const box of screen.getAllByRole('checkbox')) expect(box).toHaveAttribute('aria-checked', 'false');
    // Numeric priority badge with the word in the tooltip, and the type badge.
    const row = screen.getByRole('option', { name: /Fix refunds/ });
    expect(within(row).getByLabelText(/Priority 1 · Critical/)).toHaveTextContent('1');
    expect(within(row).getByText('bug')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Push to Jira' })).toBeDisabled();
  });

  test('pushing sends only the ticked stories, without approving them first, and shows the results', async () => {
    const user = userEvent.setup();
    api.pushWorkItem.mockResolvedValue({
      ...ITEMS[0],
      pushStatus: 'pushed',
      status: 'approved',
      external: { provider: 'jira', id: '2', key: 'WEB-8', url: 'https://x/WEB-8' },
    });
    renderTab();
    await user.click(await screen.findByRole('checkbox', { name: 'Select Fix refunds' }));
    await user.click(screen.getByRole('button', { name: 'Push 1 to Jira' }));
    const dialog = await screen.findByRole('dialog', { name: /Send 1 user story to Jira/ });
    expect(dialog).toHaveTextContent("They'll be created in WEB (Jira).");
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Send 1' })).toBeEnabled());
    await user.click(within(dialog).getByRole('button', { name: 'Send 1' }));
    // One story goes through the single push.
    expect(api.pushWorkItem).toHaveBeenCalledWith('p1', 'a');
    expect(await screen.findByRole('dialog', { name: 'Send results' })).toHaveTextContent('Created 1');
    await user.click(screen.getByRole('button', { name: 'Close' }));
    // Closing lands on Sent with the new ticket selected.
    expect(screen.getByRole('tab', { name: /Sent 2/ })).toHaveAttribute('aria-selected', 'true');
    expect(api.bulkApproveWorkItems).not.toHaveBeenCalled();
    expect(api.approveWorkItem).not.toHaveBeenCalled();
  });

  test('bulk push results list created tickets and failures with a retry', async () => {
    const user = userEvent.setup();
    api.checkWorkItemQuality.mockResolvedValue({ totalItems: 2, itemsWithIssues: 0, issues: [], allowPushWithWarnings: false });
    api.pushWorkItems.mockResolvedValueOnce({
      items: [
        { ...ITEMS[0], pushStatus: 'pushed', status: 'approved', external: { provider: 'jira', id: '2', key: 'WEB-8', url: 'https://x/WEB-8' } },
        { ...ITEMS[1], pushStatus: 'failed', pushError: 'Jira said no' },
      ],
      pushed: 1,
      failed: 1,
      skipped: 0,
    });
    renderTab();
    await user.click(await screen.findByRole('checkbox', { name: 'Select all 2 drafts' }));
    expect(screen.getByText('2 selected')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Push 2 to Jira' }));
    const dialog = await screen.findByRole('dialog');
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Send 2' })).toBeEnabled());
    await user.click(within(dialog).getByRole('button', { name: 'Send 2' }));
    expect(api.pushWorkItems).toHaveBeenCalledWith('p1', ['a', 'b']);
    const results = await screen.findByRole('dialog', { name: 'Send results' });
    expect(results).toHaveTextContent('Created 1 · 1 failed');
    expect(within(results).getByRole('link', { name: 'WEB-8' })).toHaveAttribute('href', 'https://x/WEB-8');
    expect(results).toHaveTextContent('Jira said no');
    api.pushWorkItems.mockResolvedValueOnce({
      items: [{ ...ITEMS[1], pushStatus: 'pushed', status: 'approved', external: { provider: 'jira', id: '3', key: 'WEB-9', url: null } }],
      pushed: 1,
      failed: 0,
      skipped: 0,
    });
    await user.click(within(results).getByRole('button', { name: 'Retry failed (1)' }));
    expect(api.pushWorkItems).toHaveBeenLastCalledWith('p1', ['b']);
    await waitFor(() => expect(results).toHaveTextContent('Created 2'));
    expect(api.bulkApproveWorkItems).not.toHaveBeenCalled();
  });

  test('quality issues block sending and Fix opens the story', async () => {
    const user = userEvent.setup();
    api.checkWorkItemQuality.mockResolvedValue({
      totalItems: 1,
      itemsWithIssues: 1,
      issues: [{ id: 'b', title: 'Add dark mode', issues: [{ code: 'description_too_short', message: 'Description is too short.' }] }],
      allowPushWithWarnings: false,
    });
    renderTab();
    await user.click(await screen.findByRole('checkbox', { name: 'Select Add dark mode' }));
    await user.click(screen.getByRole('button', { name: 'Push 1 to Jira' }));
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByText('Description is too short.')).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Send 1' })).toBeDisabled();
    await user.click(within(dialog).getByRole('button', { name: 'Fix' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByRole('option', { name: /Add dark mode/ })).toHaveAttribute('aria-selected', 'true');
  });

  test('Delete selected hard-deletes after a "cannot be undone" confirm', async () => {
    const user = userEvent.setup();
    api.bulkDeleteWorkItems.mockResolvedValue({ deleted: ['a', 'b'], notFound: [] });
    renderTab();
    await user.click(await screen.findByRole('checkbox', { name: 'Select all 2 drafts' }));
    await user.click(screen.getByRole('button', { name: 'Delete selected' }));
    const dialog = await screen.findByRole('dialog', { name: 'Delete 2 user stories?' });
    expect(dialog).toHaveTextContent('This cannot be undone.');
    await user.click(within(dialog).getByRole('button', { name: 'Delete 2' }));
    expect(api.bulkDeleteWorkItems).toHaveBeenCalledWith('p1', ['a', 'b']);
    await waitFor(() => expect(screen.queryByRole('option', { name: /Fix refunds/ })).not.toBeInTheDocument());
    expect(api.dismissWorkItem).not.toHaveBeenCalled();
  });

  test('without a linked tool, Configure & Push links one in place', async () => {
    const user = userEvent.setup();
    renderTab({ project: project(false) });
    expect(await screen.findByText(/No tool linked/)).toBeInTheDocument();
    await user.click(screen.getByRole('checkbox', { name: 'Select Fix refunds' }));
    await user.click(screen.getByRole('button', { name: 'Configure & Push' }));
    expect(await screen.findByRole('dialog', { name: 'Link a work item tool' })).toBeInTheDocument();
    expect(api.checkWorkItemQuality).not.toHaveBeenCalled();
  });

  test('Approve selected approves without pushing', async () => {
    const user = userEvent.setup();
    api.approveWorkItem.mockResolvedValue({ ...ITEMS[0], status: 'approved' });
    renderTab();
    await user.click(await screen.findByRole('checkbox', { name: 'Select Fix refunds' }));
    await user.click(screen.getByRole('button', { name: 'Approve selected' }));
    expect(api.approveWorkItem).toHaveBeenCalledWith('p1', 'a');
    expect(api.pushWorkItems).not.toHaveBeenCalled();
    expect(api.pushWorkItem).not.toHaveBeenCalled();
  });

  test('snoozed stories move to the Snoozed tab', async () => {
    const user = userEvent.setup();
    api.snoozeWorkItem.mockResolvedValue({ ...ITEMS[0], status: 'snoozed', snoozedUntil: '2026-12-05T00:00:00Z' });
    renderTab();
    await screen.findByRole('option', { name: /Fix refunds/ });
    await user.click(await screen.findByRole('button', { name: 'More story actions' }));
    await user.click(await screen.findByRole('menuitem', { name: '7 days' }));
    expect(api.snoozeWorkItem).toHaveBeenCalledWith('p1', 'a', 7);
    await waitFor(() => expect(screen.getByRole('tab', { name: /Snoozed 1/ })).toBeInTheDocument());
  });

  test('snoozing an approved story says it is no longer approved, and Undo re-approves it', async () => {
    const user = userEvent.setup();
    const approved = wi({ id: 'a', title: 'Fix refunds', priority: 'critical', status: 'approved' });
    api.listAllWorkItems.mockResolvedValue([approved, ITEMS[1]]);
    api.snoozeWorkItem.mockResolvedValue({ ...approved, status: 'snoozed', snoozedUntil: '2026-12-05T00:00:00Z' });
    api.approveWorkItem.mockResolvedValue(approved);
    renderTab();
    await screen.findByRole('option', { name: /Fix refunds/ });
    await user.click(await screen.findByRole('button', { name: 'More story actions' }));
    await user.click(await screen.findByRole('menuitem', { name: '7 days' }));
    expect(await screen.findByText('Snoozed for 7 days; no longer approved')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(api.approveWorkItem).toHaveBeenCalledWith('p1', 'a'));
    expect(api.reopenWorkItem).not.toHaveBeenCalled();
  });

  test('All analyses shows the review queue: stats, filters, project-wide list', async () => {
    renderTab({ initialScope: 'all' });
    expect(await screen.findByRole('option', { name: /Fix refunds/ })).toBeInTheDocument();
    expect(api.listWorkItems).toHaveBeenCalledWith('p1', expect.objectContaining({ limit: 200, offset: 0 }));
    expect(api.listAllWorkItems).not.toHaveBeenCalled();
    expect(await screen.findByText('+1 this week')).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Filter by status' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Approve all/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Merge into…' })).toBeDisabled();
  });

  test('a deep link opened before the analysis is known switches to that analysis once it arrives', async () => {
    const store = configureStore({ reducer: rootReducer, middleware: (g) => g({ serializableCheck: false }) });
    const tab = (runId: string | null) => (
      <Provider store={store}>
        <UserStoriesTab projectId="p1" project={project(true)} analysisRunId={runId} canEdit featureNames={{ refunds: 'Refunds' }} />
      </Provider>
    );
    const { rerender } = render(tab(null));
    expect(await screen.findByRole('button', { name: 'Scope: All analyses' })).toBeInTheDocument();
    rerender(tab('run1'));
    expect(await screen.findByRole('button', { name: 'Scope: This analysis' })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'More actions' })).toBeInTheDocument();
    await waitFor(() => expect(api.listAllWorkItems).toHaveBeenCalledWith('p1', { analysisRunId: 'run1' }));
  });

  test('an explicit ?scope=all stays on All analyses when the analysis arrives', async () => {
    const store = configureStore({ reducer: rootReducer, middleware: (g) => g({ serializableCheck: false }) });
    const tab = (runId: string | null) => (
      <Provider store={store}>
        <UserStoriesTab projectId="p1" project={project(true)} analysisRunId={runId} canEdit featureNames={{}} initialScope="all" />
      </Provider>
    );
    const { rerender } = render(tab(null));
    rerender(tab('run1'));
    expect(await screen.findByRole('option', { name: /Fix refunds/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Scope: All analyses' })).toBeInTheDocument();
  });

  test('Regenerate asks the API to regenerate', async () => {
    const user = userEvent.setup();
    api.startGeneration.mockResolvedValue({ id: 's2', status: 'queued' });
    api.waitForUserStory.mockResolvedValue({ id: 's2', status: 'completed' });
    renderTab();
    await screen.findByRole('option', { name: /Fix refunds/ });
    await user.click(screen.getByRole('button', { name: 'More actions' }));
    await user.click(await screen.findByRole('menuitem', { name: /Regenerate user stories/ }));
    await user.click(screen.getByRole('button', { name: 'Regenerate' }));
    await waitFor(() => expect(api.startGeneration).toHaveBeenCalledWith('p1', 'run1', { regenerate: true }));
  });

  test('the scope menu switches to All analyses; ticking shows the bulk bar, which clears', async () => {
    const user = userEvent.setup();
    renderTab();
    await screen.findByRole('option', { name: /Fix refunds/ });
    await user.click(screen.getByRole('checkbox', { name: 'Select Fix refunds' }));
    const bar = screen.getByRole('toolbar', { name: 'Selected user stories' });
    expect(bar).toHaveTextContent('1 selected');
    expect(within(bar).getByRole('button', { name: 'Delete selected' })).toBeInTheDocument();
    await user.click(within(bar).getByRole('button', { name: 'Clear selection' }));
    expect(screen.queryByRole('toolbar', { name: 'Selected user stories' })).toBeNull();

    await user.click(screen.getByRole('button', { name: 'Scope: This analysis' }));
    await user.click(await screen.findByRole('menuitemradio', { name: /All analyses/ }));
    expect(await screen.findByRole('button', { name: 'Scope: All analyses' })).toBeInTheDocument();
    await waitFor(() => expect(api.listWorkItems).toHaveBeenCalled());
  });

  test('the detail footer: Push is primary, Delete sits in More behind a confirm', async () => {
    const user = userEvent.setup();
    renderTab();
    await screen.findByRole('option', { name: /Fix refunds/ });
    await waitFor(() => expect(document.querySelector('[data-detail-footer]')).not.toBeNull());
    const footer = document.querySelector('[data-detail-footer]') as HTMLElement;
    expect(within(footer).getByRole('button', { name: 'Push' })).toHaveAttribute('title', 'Push to Jira (P)');
    expect(within(footer).getByRole('button', { name: /Rewrite with AI/ })).toBeInTheDocument();
    await user.click(within(footer).getByRole('button', { name: 'More story actions' }));
    await user.click(await screen.findByRole('menuitem', { name: 'Delete…' }));
    expect(await screen.findByRole('dialog', { name: 'Delete this user story?' })).toBeInTheDocument();
  });

  test('an analysis without a generation offers Generate user stories', async () => {
    api.listAllWorkItems.mockResolvedValue([]);
    api.listUserStories.mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 });
    renderTab();
    expect(await screen.findByRole('button', { name: 'Generate user stories' })).toBeInTheDocument();
  });

  test('every row shows how many customers it reaches, from the API or the evidence', async () => {
    api.listAllWorkItems.mockResolvedValue([
      wi({ id: 'a', title: 'Fix refunds', priority: 'critical', customerCount: 12 }),
      wi({ id: 'b', title: 'Add dark mode', priority: 'low', customerCount: 1 }),
      // An older response without customerCount: distinct ids across quotes and their copies.
      wi({
        id: 'c',
        title: 'Faster search',
        priority: 'medium',
        evidence: [
          { feedbackItemId: 'f1', quote: 'q', attributes: {}, duplicates: 2, duplicateIds: ['f2', 'f3'] },
          { feedbackItemId: 'f2', quote: 'q', attributes: {} },
        ],
      }),
    ]);
    renderTab();
    const row = (name: RegExp) => screen.findByRole('option', { name });
    expect(within(await row(/Fix refunds/)).getByText('12 customers')).toBeInTheDocument();
    expect(within(await row(/Add dark mode/)).getByText('1 customer')).toBeInTheDocument();
    expect(within(await row(/Faster search/)).getByText('3 customers')).toBeInTheDocument();
  });

  test('rows are ordered by impact whatever the API order', async () => {
    api.listAllWorkItems.mockResolvedValue([
      wi({ id: 'low', title: 'Low but loud', priority: 'low', impactScore: 90, customerCount: 40 }),
      wi({ id: 'h1', title: 'High small', priority: 'high', impactScore: 2, customerCount: 2 }),
      wi({ id: 'h2', title: 'High big', priority: 'high', impactScore: 8, customerCount: 2 }),
      wi({ id: 'h3', title: 'High tie more customers', priority: 'high', impactScore: 2, customerCount: 5 }),
      wi({ id: 'crit', title: 'Critical', priority: 'critical', impactScore: 1, customerCount: 1 }),
    ]);
    renderTab();
    await screen.findByRole('option', { name: /Critical/ });
    expect(screen.getAllByRole('option').map((o) => o.getAttribute('data-wi'))).toEqual(['crit', 'h3', 'h2', 'h1', 'low']); // within a priority: customers, then score
  });

  test('a long list shows the top 25 and collapses the rest behind a toggle; counts and Select all cover every draft', async () => {
    const user = userEvent.setup();
    const many = Array.from({ length: 30 }, (_, i) =>
      wi({ id: `d${i}`, title: `Draft ${String(i).padStart(2, '0')}`, priority: 'medium', impactScore: 100 - i, customerCount: 1 }),
    );
    // The API order is reversed; the list still puts the highest impact first.
    api.listAllWorkItems.mockResolvedValue([...many].reverse());
    renderTab();
    await screen.findByRole('option', { name: /Draft 00/ });
    expect(screen.getAllByRole('option')).toHaveLength(25);
    expect(screen.queryByRole('option', { name: /Draft 25/ })).toBeNull();
    expect(screen.getByRole('option', { name: /Draft 24/ })).toBeInTheDocument();

    // Counts are of every draft, not only the rows shown.
    expect(screen.getByRole('tab', { name: /To send 30/ })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /User stories/ })).toHaveTextContent('30 draft');

    const toggle = screen.getByRole('button', { name: 'Show 5 more lower-impact drafts' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    const region = document.getElementById(toggle.getAttribute('aria-controls')!);
    expect(region).not.toBeNull();
    expect(region).not.toBeVisible();

    // Select all ticks every draft in the tab, the collapsed ones included, and says so.
    await user.click(screen.getByRole('checkbox', { name: 'Select all 30 drafts' }));
    expect(screen.getByRole('toolbar', { name: 'Selected user stories' })).toHaveTextContent('30 selected (5 not shown)');

    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(toggle).toHaveTextContent('Show fewer');
    expect(toggle).toHaveFocus();
    expect(screen.getAllByRole('option')).toHaveLength(30);
    expect(within(region!).getAllByRole('option')).toHaveLength(5);
    expect(screen.getByRole('option', { name: /Draft 29/ })).toBeInTheDocument();
    expect(screen.getByRole('toolbar', { name: 'Selected user stories' })).toHaveTextContent(/^30 selected/);
    expect(screen.getByRole('toolbar', { name: 'Selected user stories' })).not.toHaveTextContent('not shown');

    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getAllByRole('option')).toHaveLength(25);
  });

  test('moving past the top rows with the keyboard expands the list', async () => {
    const user = userEvent.setup();
    api.listAllWorkItems.mockResolvedValue(
      Array.from({ length: 27 }, (_, i) => wi({ id: `d${i}`, title: `Story ${String(i).padStart(2, '0')}`, priority: 'medium', impactScore: 100 - i })),
    );
    renderTab();
    await screen.findByRole('option', { name: /Story 00/ });
    await waitFor(() => expect(screen.getByRole('option', { name: /Story 00/ })).toHaveAttribute('aria-selected', 'true'));
    for (let i = 0; i < 25; i++) await user.keyboard('{ArrowDown}');
    expect(await screen.findByRole('option', { name: /Story 25/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('button', { name: 'Show fewer' })).toHaveAttribute('aria-expanded', 'true');
  });

  test('viewers see stories read-only', async () => {
    renderTab({ canEdit: false });
    await screen.findByRole('option', { name: /Fix refunds/ });
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Push/ })).not.toBeInTheDocument();
    expect(await screen.findByText('You can view user stories in this project.')).toBeInTheDocument();
  });
});

describe('UserStoriesTab by problem area', () => {
  const draft = (id: string, featureKey: string | null, priority: WorkItem['priority'], customerCount: number) =>
    wi({ id, title: `Draft ${id}`, featureKey, priority, customerCount, impactScore: customerCount });

  beforeEach(() => window.localStorage.removeItem('saramsa.userStories.view'));

  test('drafts are grouped by area, most customers first; single mentions fold; small areas start closed', async () => {
    const user = userEvent.setup();
    const areas = ['a1', 'a2', 'a3', 'a4', 'a5', 'a6'];
    api.getFeatureTaxonomy.mockResolvedValue({ features: areas.map((k) => ({ key: k, name: `Area ${k}` })) });
    api.listAllWorkItems.mockResolvedValue([
      // a1: the most customers; one single mention.
      draft('big', 'a1', 'high', 20),
      draft('single', 'a1', 'low', 1),
      ...areas.slice(1).map((k, i) => draft(`main-${k}`, k, 'medium', 10 - i)),
    ]);
    renderTab({ featureNames: {} });

    const headings = await screen.findAllByRole('button', { expanded: true, name: /Area a/ });
    expect(headings.map((h) => h.textContent)).toEqual([
      expect.stringContaining('Area a1'),
      expect.stringContaining('Area a2'),
      expect.stringContaining('Area a3'),
      expect.stringContaining('Area a4'),
      expect.stringContaining('Area a5'),
    ]);
    expect(headings[0]).toHaveTextContent('21 customers · 2 drafts');
    // The sixth area starts closed.
    const closed = screen.getByRole('button', { name: /Area a6/ });
    expect(closed).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('option', { name: /Draft main-a6/ })).toBeNull();

    // The single mention waits behind its toggle; counts and Select all still cover every draft.
    expect(screen.queryByRole('option', { name: /Draft single/ })).toBeNull();
    expect(screen.getByRole('tab', { name: /To send 7/ })).toBeInTheDocument();
    await user.click(screen.getByRole('checkbox', { name: 'Select all 7 drafts' }));
    expect(screen.getByRole('toolbar', { name: 'Selected user stories' })).toHaveTextContent('7 selected (2 not shown)');

    await user.click(screen.getByRole('button', { name: /\+ 1 single mention/ }));
    expect(screen.getByRole('option', { name: /Draft single/ })).toBeInTheDocument();
    await user.click(closed);
    expect(screen.getByRole('option', { name: /Draft main-a6/ })).toBeInTheDocument();
  });

  test('the keyboard walks area by area and opens a closed area; the choice of view is remembered', async () => {
    const user = userEvent.setup();
    api.listAllWorkItems.mockResolvedValue([
      draft('x', 'refunds', 'high', 9),
      draft('y', 'search', 'medium', 3),
      draft('z', 'refunds', 'medium', 2),
    ]);
    renderTab();
    await waitFor(() => expect(screen.getByRole('option', { name: /Draft x/ })).toHaveAttribute('aria-selected', 'true'));
    // Area order is refunds (x, z), then search (y), not impact order (x, y, z).
    expect(screen.getAllByRole('option').map((o) => o.getAttribute('data-wi'))).toEqual(['x', 'z', 'y']);
    await user.click(screen.getByRole('button', { name: /Search/, expanded: true }));
    await user.keyboard('{ArrowDown}{ArrowDown}');
    expect(await screen.findByRole('option', { name: /Draft y/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('button', { name: /Search/, expanded: true })).toBeInTheDocument();

    await user.click(screen.getByRole('radio', { name: 'By impact' }));
    expect(screen.getAllByRole('option').map((o) => o.getAttribute('data-wi'))).toEqual(['x', 'y', 'z']);
    expect(window.localStorage.getItem('saramsa.userStories.view')).toBe('impact');
  });
});
