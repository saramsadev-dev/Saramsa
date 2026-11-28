import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import rootReducer from '@/store/rootReducer';
import { landingTab, parseTabParam } from './dashboardTabs';

const replaceMock = vi.fn();
const router = { replace: replaceMock, push: vi.fn() };
vi.mock('next/navigation', () => ({
  useRouter: () => router,
  usePathname: () => '/projects/p1/dashboard/',
  useSearchParams: () => new URLSearchParams(),
}));

let runs: unknown[] = [];
vi.mock('@/lib/apiRequest', () => ({
  apiRequest: vi.fn(async () => ({ data: { items: runs, total: runs.length } })),
  getApiErrorMessage: (_e: unknown, fallback: string) => fallback,
}));

vi.mock('./ProjectSettings', () => ({
  ProjectSettings: () => <div data-testid="project-settings" />,
}));
vi.mock('./workItems/WorkItemsReview', () => ({
  WorkItemsReview: () => <div data-testid="work-items" />,
}));
vi.mock('./workItems/useProjectWorkItems', () => ({
  useProjectWorkItems: () => ({ items: [], loading: false, error: null, merge: vi.fn() }),
}));
vi.mock('./NewAnalysisPanel', () => ({
  NewAnalysisPanel: () => <div data-testid="new-analysis" />,
}));

import { DashboardComponent } from './Dashboard';

function renderDashboard(initialTab?: 'overview' | 'work' | 'new' | 'settings') {
  const store = configureStore({ reducer: rootReducer, middleware: (g) => g({ serializableCheck: false }) });
  return render(
    <Provider store={store}>
      <DashboardComponent initialProjectId="p1" initialTab={initialTab} />
    </Provider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  runs = [];
});

describe('landingTab', () => {
  test('an empty project with no requested tab lands on New analysis', () => {
    expect(landingTab({ requested: undefined, runCount: 0 })).toBe('new');
  });
  test('an explicit tab is never overridden', () => {
    expect(landingTab({ requested: 'settings', runCount: 0 })).toBeNull();
    expect(landingTab({ requested: 'work', runCount: 0 })).toBeNull();
  });
  test('a project with runs keeps its tab', () => {
    expect(landingTab({ requested: undefined, runCount: 3 })).toBeNull();
  });
  test('parseTabParam accepts known tabs only', () => {
    expect(parseTabParam('work')).toBe('work');
    expect(parseTabParam('bogus')).toBeUndefined();
    expect(parseTabParam(null)).toBeUndefined();
  });
});

describe('Dashboard on an empty project', () => {
  test('opens on New analysis, with the button marked current', async () => {
    renderDashboard();
    expect(await screen.findByTestId('new-analysis')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New analysis' })).toHaveAttribute('aria-current', 'page');
  });

  test('Settings, Work items and Overview stay put instead of bouncing back', async () => {
    const user = userEvent.setup();
    renderDashboard();
    await screen.findByTestId('new-analysis');

    await user.click(screen.getByRole('button', { name: 'Settings' }));
    expect(await screen.findByTestId('project-settings')).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByTestId('project-settings')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Work items' }));
    expect(await screen.findByTestId('work-items')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Overview' }));
    expect(await screen.findByText('No analysis yet')).toBeInTheDocument();
    expect(screen.queryByTestId('new-analysis')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Overview' })).toHaveAttribute('aria-current', 'page');
  });

  test('an explicit ?tab=settings is kept', async () => {
    renderDashboard('settings');
    expect(await screen.findByTestId('project-settings')).toBeInTheDocument();
    await waitFor(() => expect(replaceMock).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByTestId('project-settings')).toBeInTheDocument();
    expect(screen.queryByTestId('new-analysis')).not.toBeInTheDocument();
  });
});
