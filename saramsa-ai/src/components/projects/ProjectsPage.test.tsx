import { describe, test, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

const pushMock = vi.fn()

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: pushMock }),
}))

vi.mock('@/lib/apiRequest', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiRequest')>()),
  apiRequest: vi.fn(),
}))

import { apiRequest } from '@/lib/apiRequest'
import { ProjectsPage } from './ProjectsPage'

const api = apiRequest as unknown as ReturnType<typeof vi.fn>

type Route = (method: string, path: string, body?: any) => any

function serve(route: Route) {
  api.mockImplementation(async (method: string, path: string, body?: any) => {
    const result = route(method, path, body)
    if (result instanceof Error) throw result
    if (result === undefined) throw new Error(`unexpected ${method} ${path}`)
    return { data: result }
  })
}

const page = (items: unknown[], total = items.length, offset = 0) => ({ items, total, limit: 20, offset })

function project(id: string, name: string, extra: Record<string, unknown> = {}) {
  return {
    id,
    workspaceId: 'w1',
    name,
    description: '',
    status: 'active',
    externalLinks: [],
    role: 'owner',
    lastViewedAt: null,
    canDelete: true,
    createdAt: '2026-11-01T00:00:00Z',
    updatedAt: '2026-11-01T00:00:00Z',
    ...extra,
  }
}

function summary(projectId: string, extra: Record<string, unknown> = {}) {
  return { projectId, lastAnalysedAt: null, sentiment: null, commentCount: 0, workItemCount: 0, ...extra }
}

const jiraAccount = {
  id: 'acc-jira',
  workspaceId: 'w1',
  provider: 'jira',
  displayName: 'acme.atlassian.net (Jira)',
  config: { domain: 'acme.atlassian.net' },
  createdById: 'u1',
  createdAt: '2026-11-19T00:00:00Z',
  updatedAt: '2026-11-19T00:00:00Z',
}

const WEB = { id: '10001', key: 'WEB', name: 'Web Platform', url: 'https://acme.atlassian.net/browse/WEB', description: '' }

const calls = (method: string, path: string) => api.mock.calls.filter((c) => c[0] === method && c[1] === path)
const listCalls = () => calls('get', '/projects').map((c) => c[2])

/** A workspace with `count` projects named "Project 1".. served 20 at a time; `q` filters by name. */
function workspace(count: number, { accounts = [] as unknown[], summaries = {} as Record<string, unknown> } = {}) {
  const all = Array.from({ length: count }, (_, i) => project(`p${i + 1}`, `Project ${i + 1}`))
  const state = { all }
  serve((m, p, body) => {
    if (m === 'get' && p === '/projects') {
      const matching = body.q ? state.all.filter((x) => x.name.toLowerCase().includes(body.q.toLowerCase())) : state.all
      return page(matching.slice(body.offset, body.offset + body.limit), matching.length, body.offset)
    }
    if (m === 'get' && p === '/project-summaries') {
      return page(body.projectIds.map((id: string) => summaries[id] ?? summary(id)))
    }
    if (m === 'get' && p === '/integrations') return page(accounts)
    if (m === 'get' && p === '/integrations/acc-jira/projects') return page([WEB])
    if (m === 'post' && p === '/projects') {
      const created = project('new', body.name, { externalLinks: body.externalLinks })
      state.all = [created, ...state.all]
      return created
    }
    if (m === 'delete' && p.startsWith('/projects/')) {
      state.all = state.all.filter((x) => `/projects/${x.id}` !== p)
      return {}
    }
    return undefined
  })
  return state
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('ProjectsPage', () => {
  test('rows show the tracker, sentiment, comments and work items from the summaries', async () => {
    serve((m, p, body) => {
      if (m === 'get' && p === '/projects')
        return page([
          project('p1', 'Checkout App', {
            externalLinks: [{ provider: 'jira', externalId: '10001', externalKey: 'WEB', url: '', integrationAccountId: 'acc-jira' }],
          }),
          project('p2', 'Payments v2'),
        ])
      if (m === 'get' && p === '/project-summaries') {
        expect(body.projectIds).toEqual(['p1', 'p2'])
        return page([
          summary('p1', {
            lastAnalysedAt: new Date(Date.now() - 2 * 3600_000).toISOString(),
            sentiment: { positive: 308, neutral: 231, negative: 745 },
            commentCount: 1284,
            workItemCount: 8,
          }),
          summary('p2'),
        ])
      }
      if (m === 'get' && p === '/integrations') return page([])
      return undefined
    })
    render(<ProjectsPage />)

    const checkout = (await screen.findByText('Checkout App')).closest('[data-row]') as HTMLElement
    await waitFor(() => expect(within(checkout).getByText('1,284')).toBeInTheDocument())
    expect(within(checkout).getByText('8')).toBeInTheDocument()
    expect(within(checkout).getByText('WEB')).toBeInTheDocument()
    expect(within(checkout).getByText('58%')).toBeInTheDocument()
    expect(within(checkout).getByText('2 h ago')).toBeInTheDocument()

    const payments = screen.getByText('Payments v2').closest('[data-row]') as HTMLElement
    expect(within(payments).getByText('No analysis yet')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /Projects\s*2/ })).toBeInTheDocument()
    // The column is named for what it is in the product: the work item tool, not a "tracker".
    expect(screen.getByText('Work item tool')).toBeInTheDocument()
    expect(screen.queryByText('Tracker')).not.toBeInTheDocument()
  })

  test('clicking a row opens the project', async () => {
    workspace(1)
    const user = userEvent.setup()
    render(<ProjectsPage />)

    await user.click(await screen.findByText('Project 1'))

    expect(pushMock).toHaveBeenCalledWith(expect.stringMatching(/^\/projects\/.+\/dashboard\/$/))
    expect(calls('put', '/projects/p1/last-viewed')).toHaveLength(1)
  })

  test('Next and Previous page through 20 at a time', async () => {
    workspace(57)
    const user = userEvent.setup()
    render(<ProjectsPage />)

    expect(await screen.findByText('1–20 of 57')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('21–40 of 57')).toBeInTheDocument()
    expect(screen.getByText('Project 21')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('41–57 of 57')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Previous' }))
    expect(await screen.findByText('21–40 of 57')).toBeInTheDocument()

    expect(listCalls().map((c) => c.offset)).toEqual([0, 20, 40, 20])
    expect(listCalls().every((c) => c.limit === 20)).toBe(true)
  })

  test('search asks the server with q and goes back to the first page', async () => {
    workspace(45)
    const user = userEvent.setup()
    render(<ProjectsPage />)

    await screen.findByText('1–20 of 45')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await screen.findByText('21–40 of 45')

    await user.type(screen.getByRole('searchbox', { name: 'Search projects' }), 'project 4')

    expect(await screen.findByText('1–7 of 7')).toBeInTheDocument()
    expect(listCalls().at(-1)).toEqual({ limit: 20, offset: 0, q: 'project 4' })
    // Debounced: one request for the whole word, not one per keystroke.
    expect(listCalls().filter((c) => c.q)).toHaveLength(1)
  })

  test('a search with no results says so', async () => {
    workspace(3)
    const user = userEvent.setup()
    render(<ProjectsPage />)

    await screen.findByText('Project 1')
    await user.type(screen.getByRole('searchbox', { name: 'Search projects' }), 'zzz')

    expect(await screen.findByText('No projects match “zzz”')).toBeInTheDocument()
    expect(screen.queryByText('Start your first project')).not.toBeInTheDocument()
  })

  test('the "/" key focuses the search field', async () => {
    workspace(2)
    const user = userEvent.setup()
    render(<ProjectsPage />)

    await screen.findByText('Project 1')
    await user.keyboard('/')

    expect(screen.getByRole('searchbox', { name: 'Search projects' })).toHaveFocus()
  })

  test('an empty workspace offers New project, and Import from Jira only when Jira is connected', async () => {
    workspace(0)
    const { unmount } = render(<ProjectsPage />)
    expect(await screen.findByText('Start your first project')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New project' })).toBeInTheDocument()
    await waitFor(() => expect(calls('get', '/integrations')).toHaveLength(1))
    expect(screen.queryByRole('button', { name: /Import from/ })).not.toBeInTheDocument()
    unmount()

    vi.clearAllMocks()
    workspace(0, { accounts: [jiraAccount] })
    render(<ProjectsPage />)
    expect(await screen.findByRole('button', { name: 'Import from Jira' })).toBeInTheDocument()
  })

  test('creating a project without a tracker posts it and shows it in the list', async () => {
    workspace(2)
    const user = userEvent.setup()
    render(<ProjectsPage />)
    await screen.findByText('Project 1')

    await user.click(screen.getByRole('button', { name: 'New project' }))
    const panel = await screen.findByRole('dialog', { name: 'New project' })
    await user.type(within(panel).getByLabelText('Name'), 'Checkout App')
    await user.type(within(panel).getByLabelText(/Description/), 'Web checkout')
    await user.click(within(panel).getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(calls('post', '/projects')).toHaveLength(1))
    expect(calls('post', '/projects')[0][2]).toEqual({ name: 'Checkout App', description: 'Web checkout', externalLinks: [] })
    expect(await screen.findByText('Checkout App')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.getByRole('heading', { name: /Projects\s*3/ })).toBeInTheDocument()
  })

  test('creating a project linked to a Jira project sends the link', async () => {
    workspace(1, { accounts: [jiraAccount] })
    const user = userEvent.setup()
    render(<ProjectsPage />)
    await screen.findByText('Project 1')

    await user.click(screen.getByRole('button', { name: 'New project' }))
    const panel = await screen.findByRole('dialog', { name: 'New project' })
    await user.click(within(panel).getByRole('radio', { name: 'Jira' }))
    const picker = await within(panel).findByRole('combobox', { name: 'Jira project' })
    await waitFor(() => expect(within(picker).getByRole('option', { name: 'WEB · Web Platform' })).toBeInTheDocument())
    await user.selectOptions(picker, '10001')
    // An empty name takes the tracker project's name.
    expect(within(panel).getByLabelText('Name')).toHaveValue('Web Platform')
    await user.click(within(panel).getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(calls('post', '/projects')).toHaveLength(1))
    expect(calls('post', '/projects')[0][2]).toEqual({
      name: 'Web Platform',
      description: '',
      externalLinks: [
        {
          provider: 'jira',
          externalId: '10001',
          externalKey: 'WEB',
          url: 'https://acme.atlassian.net/browse/WEB',
          integrationAccountId: 'acc-jira',
        },
      ],
    })
  })

  test('Import from Jira opens the panel with Jira chosen', async () => {
    workspace(0, { accounts: [jiraAccount] })
    const user = userEvent.setup()
    render(<ProjectsPage />)

    await user.click(await screen.findByRole('button', { name: 'Import from Jira' }))

    const panel = await screen.findByRole('dialog', { name: 'New project' })
    expect(within(panel).getByRole('radio', { name: 'Jira' })).toHaveAttribute('aria-checked', 'true')
    expect(await within(panel).findByRole('combobox', { name: 'Jira project' })).toBeInTheDocument()
  })

  test('Edit opens the panel filled in and saves with PATCH', async () => {
    serve((m, p, body) => {
      if (m === 'get' && p === '/projects') return page([project('p1', 'Project 1', { description: 'Old' })])
      if (m === 'get' && p === '/project-summaries') return page([summary('p1')])
      if (m === 'get' && p === '/integrations') return page([])
      if (m === 'patch' && p === '/projects/p1') return project('p1', body.name, { description: body.description })
      return undefined
    })
    const user = userEvent.setup()
    render(<ProjectsPage />)
    await screen.findByText('Project 1')

    await user.click(screen.getByRole('button', { name: 'Actions for Project 1' }))
    await user.click(screen.getByRole('menuitem', { name: 'Edit' }))
    const panel = await screen.findByRole('dialog', { name: 'Edit project' })
    expect(within(panel).getByLabelText('Name')).toHaveValue('Project 1')
    expect(within(panel).getByLabelText(/Description/)).toHaveValue('Old')
    await user.clear(within(panel).getByLabelText('Name'))
    await user.type(within(panel).getByLabelText('Name'), 'Renamed')
    await user.click(within(panel).getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(calls('patch', '/projects/p1')).toHaveLength(1))
    expect(calls('patch', '/projects/p1')[0][2]).toEqual({ name: 'Renamed', description: 'Old', externalLinks: [] })
  })

  test('the menu offers Delete only when the project can be deleted by the caller', async () => {
    serve((m, p) => {
      if (m === 'get' && p === '/projects')
        return page([
          project('p1', 'Project 1', { role: 'admin', canDelete: false }),
          project('p2', 'Project 2', { role: 'editor', canDelete: false }),
        ])
      if (m === 'get' && p === '/project-summaries') return page([summary('p1'), summary('p2')])
      if (m === 'get' && p === '/integrations') return page([])
      return undefined
    })
    const user = userEvent.setup()
    render(<ProjectsPage />)
    await screen.findByText('Project 1')

    expect(screen.queryByRole('button', { name: 'Actions for Project 2' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Actions for Project 1' }))
    expect(screen.getByRole('menuitem', { name: 'Edit' })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: 'Delete' })).not.toBeInTheDocument()
  })

  test('Delete asks for confirmation, then removes the row', async () => {
    workspace(2)
    const user = userEvent.setup()
    render(<ProjectsPage />)
    await screen.findByText('Project 2')

    await user.click(screen.getByRole('button', { name: 'Actions for Project 2' }))
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    const confirm = screen.getByRole('alertdialog', { name: 'Delete Project 2?' })
    expect(calls('delete', '/projects/p2')).toHaveLength(0)
    await user.click(within(confirm).getByRole('button', { name: 'Delete' }))

    await waitFor(() => expect(calls('delete', '/projects/p2')).toHaveLength(1))
    await waitFor(() => expect(screen.queryByText('Project 2')).not.toBeInTheDocument())
    expect(screen.getByText('Project 1')).toBeInTheDocument()
  })

  test('a row shows the description and a labelled sentiment bar', async () => {
    serve((m, p, body) => {
      if (m === 'get' && p === '/projects') return page([project('p1', 'Mobile app', { description: 'iOS and Android reviews' })])
      if (m === 'get' && p === '/project-summaries') {
        return page(
          body.projectIds.map((id: string) => ({
            ...summary(id),
            sentiment: { positive: 50, neutral: 25, negative: 25 },
          })),
        )
      }
      if (m === 'get' && p === '/integrations') return page([])
      return undefined
    })
    render(<ProjectsPage />)
    expect(await screen.findByText('iOS and Android reviews')).toBeInTheDocument()
    expect(
      await screen.findByRole('img', { name: 'Sentiment: 50% positive, 25% neutral, 25% negative, 0% mixed, 0% no opinion' }),
    ).toBeInTheDocument()
  })

  test('a failed delete shows the server message', async () => {
    workspace(1)
    const message = 'Projects with linked work items cannot be deleted'
    const conflict = Object.assign(new Error(message), {
      response: { status: 409, data: { error: { code: 'conflict', message } } },
    })
    const route = api.getMockImplementation() as (...args: unknown[]) => Promise<unknown>
    api.mockImplementation(async (method: string, path: string, body?: unknown) => {
      if (method === 'delete') throw conflict
      return route(method, path, body)
    })
    const user = userEvent.setup()
    render(<ProjectsPage />)
    await screen.findByText('Project 1')
    await user.click(screen.getByRole('button', { name: 'Actions for Project 1' }))
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Delete' }))
    expect(await screen.findByText('Projects with linked work items cannot be deleted')).toBeInTheDocument()
  })
})
