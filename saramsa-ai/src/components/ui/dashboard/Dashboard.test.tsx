import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import rootReducer from '@/store/rootReducer';
import { landingTab, parseScopeParam, parseTabParam, tabParam, type Tab } from './dashboardTabs';

const replaceMock = vi.fn();
const router = { replace: replaceMock, push: vi.fn() };
let search = new URLSearchParams();
vi.mock('next/navigation', () => ({
  useRouter: () => router,
  usePathname: () => '/projects/p1/dashboard/',
  useSearchParams: () => search,
}));

let runs: any[] = [];
const apiRequest = vi.fn(async (method: string, url: string) => {
  const detail = url.match(/analysis-runs\/([^/]+)$/);
  if (method === 'get' && detail) return { data: runs.find((r) => r.id === detail[1]) };
  return { data: { items: runs, total: runs.length } };
});
vi.mock('@/lib/apiRequest', () => ({
  apiRequest: (...args: any[]) => (apiRequest as any)(...args),
  getApiErrorMessage: (_e: unknown, fallback: string) => fallback,
}));

vi.mock('./ProjectSettings', () => ({
  ProjectSettings: ({ initialSection, onSectionChange }: { initialSection?: string; onSectionChange?: (s: string) => void }) => (
    <div data-testid="project-settings" data-section={initialSection ?? ''}>
      <button type="button" onClick={() => onSectionChange?.('sources')}>
        Open sources
      </button>
    </div>
  ),
  parseSettingsSection: (raw: string | null) => (raw === 'sources' || raw === 'tool' ? raw : null),
}));
vi.mock('./workItems/UserStoriesTab', () => ({
  UserStoriesTab: (props: any) => (
    <div data-testid="user-stories" data-run={props.analysisRunId ?? ''} data-scope={props.initialScope ?? ''} data-item={props.initialWorkItemId ?? ''} />
  ),
}));
vi.mock('./insights', () => ({
  InsightsTab: (props: any) => (
    <div data-testid="insights" data-run={props.run.id}>
      <button type="button" onClick={() => props.onOpenUserStory('wi-7')}>
        Open story
      </button>
    </div>
  ),
}));
vi.mock('./NewAnalysisPanel', () => ({
  NewAnalysisPanel: () => <div data-testid="new-analysis" />,
  validateUploadFile: () => null,
}));

import { DashboardComponent } from './Dashboard';

const run = (over: any = {}) => ({
  id: 'run-1',
  projectId: 'p1',
  datasetId: 'ds-1',
  datasetIds: ['ds-1'],
  taxonomyId: null,
  displayNumber: 1,
  name: 'Analysis #1',
  status: 'completed',
  error: null,
  rediscoverFeatures: false,
  generateUserStories: false,
  userStoryGeneration: null,
  progress: { itemsTotal: 2, itemsClassified: 2, itemsFailed: 0, batchesTotal: 1, batchesDone: 1, batchesFailed: 0 },
  requestedById: null,
  startedAt: null,
  completedAt: '2026-11-20T10:00:00Z',
  createdAt: '2026-11-20T10:00:00Z',
  updatedAt: '2026-11-20T10:00:00Z',
  results: {
    totals: { items: 2, classified: 2, failed: 0, mapped: 2, unmapped: 0, positive: 1, negative: 1, neutral: 0, notFeedback: 0 },
    overall: { positive: 50, negative: 50, neutral: 0 },
    features: [],
    positiveKeywords: [],
    negativeKeywords: [],
    insights: [],
    dimensions: {},
    domain: null,
  },
  ...over,
});

function renderDashboard(props: { initialTab?: Tab; initialScope?: 'analysis' | 'all' } = {}) {
  const store = configureStore({ reducer: rootReducer, middleware: (g) => g({ serializableCheck: false }) });
  store.dispatch({
    type: 'projects/fetchProjects/fulfilled',
    payload: [{
      id: 'p1', workspaceId: 'w1', name: 'Checkout', description: '', status: 'active', externalLinks: [],
      role: 'owner', lastViewedAt: null, canDelete: true, createdAt: '', updatedAt: '',
    }],
  });
  render(
    <Provider store={store}>
      <DashboardComponent initialProjectId="p1" {...props} />
    </Provider>,
  );
  return store;
}

beforeEach(() => {
  vi.clearAllMocks();
  runs = [];
  search = new URLSearchParams();
});

describe('dashboardTabs', () => {
  test('an empty project with no requested tab lands on New analysis', () => {
    expect(landingTab({ requested: undefined, runCount: 0 })).toBe('new');
  });
  test('an explicit tab is never overridden', () => {
    expect(landingTab({ requested: 'settings', runCount: 0 })).toBeNull();
    expect(landingTab({ requested: 'user-stories', runCount: 0 })).toBeNull();
  });
  test('a project with runs keeps its tab', () => {
    expect(landingTab({ requested: undefined, runCount: 3 })).toBeNull();
  });
  test('parseTabParam accepts the tabs and the old names', () => {
    expect(parseTabParam('insights')).toBe('insights');
    expect(parseTabParam('user-stories')).toBe('user-stories');
    expect(parseTabParam('overview')).toBe('insights');
    expect(parseTabParam('work')).toBe('user-stories');
    expect(parseTabParam('bogus')).toBeUndefined();
    expect(parseTabParam(null)).toBeUndefined();
  });
  test('scope and the default tab', () => {
    expect(parseScopeParam('all')).toBe('all');
    expect(parseScopeParam('x')).toBeUndefined();
    expect(tabParam('insights')).toBeNull();
    expect(tabParam('user-stories')).toBe('user-stories');
  });
});

describe('Dashboard on an empty project', () => {
  test('shows the Feedback Upload panel, with "New analysis" marked current', async () => {
    renderDashboard();
    expect(await screen.findByTestId('new-analysis')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /New analysis/ })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByText('Checkout')).toBeInTheDocument();
    expect(screen.queryByText('Work items')).not.toBeInTheDocument();
  });

  test("adds no main landmark of its own: the layout's <main> is the page's only one", async () => {
    renderDashboard();
    await screen.findByTestId('new-analysis');
    expect(screen.queryByRole('main')).toBeNull();
  });

  test('the gear opens Project settings full width, without the sidebar, and comes back', async () => {
    const user = userEvent.setup();
    renderDashboard();
    await screen.findByTestId('new-analysis');

    await user.click(screen.getByRole('button', { name: 'Project settings' }));
    expect(await screen.findByTestId('project-settings')).toBeInTheDocument();
    expect(screen.queryByRole('complementary', { name: 'Analyses' })).not.toBeInTheDocument();
    await waitFor(() => expect(replaceMock).toHaveBeenLastCalledWith('/projects/p1/dashboard/?tab=settings', { scroll: false }));

    await user.click(screen.getByRole('button', { name: /Analyses/ }));
    expect(await screen.findByTestId('new-analysis')).toBeInTheDocument();
  });

  test('a settings section click goes into the URL', async () => {
    const user = userEvent.setup();
    renderDashboard({ initialTab: 'settings' });
    await user.click(await screen.findByRole('button', { name: 'Open sources' }));
    await waitFor(() =>
      expect(replaceMock).toHaveBeenLastCalledWith('/projects/p1/dashboard/?tab=settings&section=sources', { scroll: false }),
    );
  });

  test('an explicit ?tab=settings is kept', async () => {
    renderDashboard({ initialTab: 'settings' });
    expect(await screen.findByTestId('project-settings')).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByTestId('project-settings')).toBeInTheDocument();
    expect(screen.queryByTestId('new-analysis')).not.toBeInTheDocument();
  });

  test('?section= picks the settings section', async () => {
    search = new URLSearchParams('tab=settings&section=sources');
    renderDashboard({ initialTab: 'settings' });
    expect(await screen.findByTestId('project-settings')).toHaveAttribute('data-section', 'sources');
  });
});

describe('Dashboard with an analysis', () => {
  test('opens the newest analysis on Insights, with the Insights | User stories switcher', async () => {
    runs = [run()];
    renderDashboard();
    expect(await screen.findByTestId('insights')).toHaveAttribute('data-run', 'run-1');
    const tabs = screen.getByRole('tablist', { name: 'Analysis' });
    expect(within(tabs).getByRole('tab', { name: 'Insights' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('heading', { name: 'Analysis #1' })).toBeInTheDocument();
    // The selected row is marked as viewed.
    expect(screen.getByText('Viewing')).toBeInTheDocument();
  });

  test('User stories mounts the tab for the selected analysis', async () => {
    runs = [run()];
    const user = userEvent.setup();
    renderDashboard();
    await screen.findByTestId('insights');
    await user.click(screen.getByRole('tab', { name: 'User stories' }));
    expect(screen.getByTestId('user-stories')).toHaveAttribute('data-run', 'run-1');
    await waitFor(() => expect(replaceMock).toHaveBeenLastCalledWith('/projects/p1/dashboard/?tab=user-stories', { scroll: false }));
  });

  test('a story link in Insights opens User stories with that story', async () => {
    runs = [run()];
    const user = userEvent.setup();
    renderDashboard();
    await user.click(await screen.findByRole('button', { name: 'Open story' }));
    expect(screen.getByTestId('user-stories')).toHaveAttribute('data-item', 'wi-7');
    await waitFor(() =>
      expect(replaceMock).toHaveBeenLastCalledWith('/projects/p1/dashboard/?tab=user-stories&workItemId=wi-7', { scroll: false }),
    );
  });

  test('?scope=all reaches the User stories tab', async () => {
    runs = [run()];
    renderDashboard({ initialTab: 'user-stories', initialScope: 'all' });
    expect(await screen.findByTestId('user-stories')).toHaveAttribute('data-scope', 'all');
  });

  test('on User stories the sidebar folds to a rail and remembers the choice; Insights keeps it open', async () => {
    runs = [run()];
    localStorage.setItem('saramsa.storiesSidebar', 'collapsed');
    const user = userEvent.setup();
    renderDashboard({ initialTab: 'user-stories' });
    await screen.findByTestId('user-stories');
    const aside = screen.getByRole('complementary', { name: 'Analyses' });
    expect(aside).toHaveAttribute('data-collapsed');
    await user.click(screen.getByRole('button', { name: 'Expand sidebar' }));
    expect(screen.getByRole('complementary', { name: 'Analyses' })).not.toHaveAttribute('data-collapsed');
    expect(localStorage.getItem('saramsa.storiesSidebar')).toBe('expanded');
    await user.click(screen.getByRole('button', { name: 'Collapse sidebar' }));
    expect(localStorage.getItem('saramsa.storiesSidebar')).toBe('collapsed');
    await user.click(screen.getByRole('tab', { name: 'Insights' }));
    expect(await screen.findByTestId('insights')).toBeInTheDocument();
    expect(screen.getByRole('complementary', { name: 'Analyses' })).not.toHaveAttribute('data-collapsed');
    expect(screen.queryByRole('button', { name: 'Collapse sidebar' })).toBeNull();
    localStorage.removeItem('saramsa.storiesSidebar');
  });

  test('a partial analysis offers Retry in the header and in the row menu', async () => {
    runs = [run({ status: 'partial' })];
    const user = userEvent.setup();
    renderDashboard();
    await screen.findByTestId('insights');
    expect(screen.getByText('Some comments could not be analysed.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Actions for/ }));
    expect(screen.getByRole('menuitem', { name: 'Retry' })).toBeInTheDocument();
  });

  test('a running analysis shows its real progress and polls it', async () => {
    runs = [run({
      status: 'running',
      completedAt: null,
      results: null,
      progress: { itemsTotal: 517, itemsClassified: 120, itemsFailed: 0, batchesTotal: 6, batchesDone: 1, batchesFailed: 0 },
    })];
    renderDashboard();
    expect(await screen.findByText(/^120 \/ 517 comments · You can leave this page\.$/)).toBeInTheDocument();
    expect(screen.getByText(/You can leave this page/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
  });

  test('does not show empty results while the selected run is still running', async () => {
    const active = run({ status: 'running', completedAt: null, results: null,
      progress: { itemsTotal: 101, itemsClassified: 80, itemsFailed: 0, batchesTotal: 5, batchesDone: 4, batchesFailed: 0 } });
    runs = [run()]; // The history and detail requests can complete at different times.
    apiRequest.mockImplementation(async (method: string, url: string) => {
      if (method === 'get' && url.endsWith('/analysis-runs/run-1')) return { data: active };
      return { data: { items: runs, total: runs.length } };
    });
    renderDashboard();
    expect(await screen.findByText(/80 \/ 101 comments/)).toBeInTheDocument();
    expect(screen.queryByTestId('insights')).toBeNull();
    expect(screen.queryByText('No comment in this analysis could be analysed.')).toBeNull();
  });

  test('keeps a loading message when a completed run has not returned results yet', async () => {
    runs = [run({ results: null })];
    apiRequest.mockImplementation(async (method: string, url: string) => {
      if (method === 'get' && url.endsWith('/analysis-runs/run-1')) return { data: runs[0] };
      return { data: { items: runs, total: runs.length } };
    });
    renderDashboard();
    expect(await screen.findByText('Loading analysis…')).toBeInTheDocument();
    expect(screen.queryByTestId('insights')).toBeNull();
  });
});
