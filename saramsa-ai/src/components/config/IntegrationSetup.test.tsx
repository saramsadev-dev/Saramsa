import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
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
import { IntegrationSetup } from './IntegrationSetup'

const api = apiRequest as unknown as ReturnType<typeof vi.fn>

type Route = (method: string, path: string, body?: any) => any

/** Route `apiRequest(method, path, body)` calls; anything unrouted rejects. */
function serve(route: Route) {
  api.mockImplementation(async (method: string, path: string, body?: any) => {
    const result = route(method, path, body)
    if (result instanceof Error) throw result
    if (result === undefined) throw new Error(`unexpected ${method} ${path}`)
    return { data: result }
  })
}

function apiError(status: number, code: string, message: string) {
  const err: any = new Error(`Request failed with status code ${status}`)
  err.response = { status, data: { error: { code, message, details: null } } }
  return err
}

const page = (items: unknown[]) => ({ items, total: items.length, limit: items.length, offset: 0 })

function account(provider: string, displayName: string, config: Record<string, string> = {}) {
  return {
    id: `acc-${provider}`,
    workspaceId: 'w1',
    provider,
    displayName,
    config,
    createdById: 'u1',
    createdAt: '2026-11-19T00:00:00Z',
    updatedAt: '2026-11-19T00:00:00Z',
  }
}

const postCalls = () => api.mock.calls.filter((c) => c[0] === 'post')

beforeEach(() => {
  vi.clearAllMocks()
})

describe('IntegrationSetup', () => {
  test('switching the tool changes the heading and the connect form fields', async () => {
    serve((m, p) => (m === 'get' && p === '/integrations' ? page([]) : undefined))
    const user = userEvent.setup()
    render(<IntegrationSetup />)

    expect(await screen.findByRole('heading', { name: 'Send work items to Jira' })).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Connect Jira' }))
    expect(screen.getByLabelText('Site')).toBeInTheDocument()
    expect(screen.getByLabelText('Email')).toBeInTheDocument()
    expect(screen.getByLabelText('API token')).toBeInTheDocument()

    await user.click(screen.getByRole('radio', { name: 'Linear' }))
    expect(screen.getByRole('heading', { name: 'Send work items to Linear' })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Linear' })).toHaveAttribute('aria-checked', 'true')
    await user.click(await screen.findByRole('button', { name: 'Connect Linear' }))
    expect(screen.getByLabelText('API key')).toBeInTheDocument()
    expect(screen.queryByLabelText('Site')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Get token' })).toHaveAttribute(
      'href',
      'https://linear.app/settings/account/security',
    )
  })

  test('arrow keys move the selection through the tools', async () => {
    serve((m, p) => (m === 'get' && p === '/integrations' ? page([]) : undefined))
    const user = userEvent.setup()
    render(<IntegrationSetup />)
    await screen.findByRole('button', { name: 'Connect Jira' })

    screen.getByRole('radio', { name: 'Jira' }).focus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('radio', { name: 'Azure DevOps' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByRole('radio', { name: 'Azure DevOps' })).toHaveFocus()
    expect(screen.getByRole('heading', { name: 'Send work items to Azure DevOps' })).toBeInTheDocument()
    await user.keyboard('{ArrowLeft}{ArrowLeft}')
    expect(screen.getByRole('radio', { name: 'Linear' })).toHaveAttribute('aria-checked', 'true')
  })

  test('connecting Jira posts its site, email and token, then shows the connected state', async () => {
    serve((m, p, body) => {
      if (m === 'get' && p === '/integrations') return page([])
      if (m === 'post' && p === '/integrations') return account('jira', `${body.domain} (Jira)`, { domain: body.domain })
    })
    const user = userEvent.setup()
    render(<IntegrationSetup />)

    await user.click(await screen.findByRole('button', { name: 'Connect Jira' }))
    const connect = screen.getByRole('button', { name: 'Connect' })
    expect(connect).toBeDisabled()
    await user.type(screen.getByLabelText('Site'), 'acme.atlassian.net')
    await user.type(screen.getByLabelText('Email'), 'me@acme.com')
    expect(connect).toBeDisabled()
    await user.type(screen.getByLabelText('API token'), 'tok-123')
    expect(connect).toBeEnabled()
    await user.click(connect)

    expect(postCalls()).toEqual([
      ['post', '/integrations', { provider: 'jira', domain: 'acme.atlassian.net', email: 'me@acme.com', token: 'tok-123' }],
    ])
    expect(await screen.findByRole('button', { name: 'Continue' })).toBeInTheDocument()
    expect(screen.getByText('acme.atlassian.net', { selector: '[data-account]' })).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByLabelText('Site')).not.toBeInTheDocument())
  })

  test('connecting Linear posts only the API key', async () => {
    serve((m, p) => {
      if (m === 'get' && p === '/integrations') return page([])
      if (m === 'post' && p === '/integrations') return account('linear', 'Acme (Linear)')
    })
    const user = userEvent.setup()
    render(<IntegrationSetup />)
    await screen.findByRole('button', { name: 'Connect Jira' })

    await user.click(screen.getByRole('radio', { name: 'Linear' }))
    await user.click(screen.getByRole('button', { name: 'Connect Linear' }))
    await user.type(screen.getByLabelText('API key'), 'lin_api_x')
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    expect(postCalls()).toEqual([['post', '/integrations', { provider: 'linear', token: 'lin_api_x' }]])
    expect(await screen.findByRole('button', { name: 'Continue' })).toBeInTheDocument()
  })

  test('connecting Azure DevOps posts the organization and token', async () => {
    serve((m, p) => {
      if (m === 'get' && p === '/integrations') return page([])
      if (m === 'post' && p === '/integrations') return account('azure', 'acme (Azure DevOps)', { organization: 'acme' })
    })
    const user = userEvent.setup()
    render(<IntegrationSetup />)
    await screen.findByRole('button', { name: 'Connect Jira' })

    await user.click(screen.getByRole('radio', { name: 'Azure DevOps' }))
    await user.click(screen.getByRole('button', { name: 'Connect Azure DevOps' }))
    await user.type(screen.getByLabelText('Organization'), 'acme')
    await user.type(screen.getByLabelText('Personal access token'), 'pat')
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    expect(postCalls()).toEqual([['post', '/integrations', { provider: 'azure', organization: 'acme', token: 'pat' }]])
    expect(await screen.findByText('dev.azure.com/acme', { selector: '[data-account]' })).toBeInTheDocument()
  })

  test('a rejected connection shows the backend message and keeps the inputs for a retry', async () => {
    let attempts = 0
    serve((m, p, body) => {
      if (m === 'get' && p === '/integrations') return page([])
      if (m === 'post' && p === '/integrations') {
        attempts += 1
        if (attempts === 1) return apiError(422, 'provider_rejected', 'Jira rejected the credentials')
        return account('jira', `${body.domain} (Jira)`, { domain: body.domain })
      }
    })
    const user = userEvent.setup()
    render(<IntegrationSetup />)

    await user.click(await screen.findByRole('button', { name: 'Connect Jira' }))
    await user.type(screen.getByLabelText('Site'), 'acme')
    await user.type(screen.getByLabelText('Email'), 'me@acme.com')
    await user.type(screen.getByLabelText('API token'), 'bad')
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Jira rejected the credentials')
    expect(screen.getByLabelText('Site')).toHaveValue('acme')
    expect(screen.getByLabelText('Email')).toHaveValue('me@acme.com')
    expect(screen.getByLabelText('API token')).toHaveValue('bad')

    await user.click(screen.getByRole('button', { name: 'Connect' }))
    expect(await screen.findByRole('button', { name: 'Continue' })).toBeInTheDocument()
  })

  test('a 403 for non-admins shows the backend message', async () => {
    serve((m, p) => {
      if (m === 'get' && p === '/integrations') return page([])
      if (m === 'post' && p === '/integrations')
        return apiError(403, 'forbidden', 'Only workspace owners and admins can do this')
    })
    const user = userEvent.setup()
    render(<IntegrationSetup />)
    await screen.findByRole('button', { name: 'Connect Jira' })

    await user.click(screen.getByRole('radio', { name: 'Linear' }))
    await user.click(screen.getByRole('button', { name: 'Connect Linear' }))
    await user.type(screen.getByLabelText('API key'), 'k')
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Only workspace owners and admins can do this')
  })

  test('an already-connected provider is preselected and offers Continue', async () => {
    serve((m, p) =>
      m === 'get' && p === '/integrations' ? page([account('linear', 'Acme (Linear)', { teamName: 'ENG' })]) : undefined,
    )
    const user = userEvent.setup()
    render(<IntegrationSetup />)

    const cont = await screen.findByRole('button', { name: 'Continue' })
    expect(screen.getByRole('heading', { name: 'Send work items to Linear' })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Linear' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByText('Acme', { selector: '[data-account]' })).toBeInTheDocument()

    await user.click(cont)
    expect(pushMock).toHaveBeenCalledWith('/')
    expect(postCalls()).toEqual([])
  })

  test('Skip leaves the setup', async () => {
    serve((m, p) => (m === 'get' && p === '/integrations' ? page([]) : undefined))
    const user = userEvent.setup()
    render(<IntegrationSetup />)
    await user.click(screen.getByRole('button', { name: 'Skip' }))
    expect(pushMock).toHaveBeenCalledWith('/')
  })

  test('Asana lists the workspaces for the token, then connects the chosen one', async () => {
    serve((m, p, body) => {
      if (m === 'get' && p === '/integrations') return page([])
      if (m === 'post' && p === '/integrations/asana-workspaces')
        return page([
          { id: 'g1', name: 'Acme' },
          { id: 'g2', name: 'Side project' },
        ])
      if (m === 'post' && p === '/integrations')
        return account('asana', 'Side project (Asana)', { workspaceGid: body.workspaceGid, workspaceName: 'Side project' })
    })
    const user = userEvent.setup()
    render(<IntegrationSetup />)
    await screen.findByRole('button', { name: 'Connect Jira' })

    await user.click(screen.getByRole('radio', { name: 'Asana' }))
    await user.click(screen.getByRole('button', { name: 'Connect Asana' }))
    expect(screen.queryByLabelText('Workspace')).not.toBeInTheDocument()
    await user.type(screen.getByLabelText('Personal access token'), 'asana-pat')
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    const workspace = await screen.findByLabelText('Workspace')
    expect(postCalls()).toEqual([['post', '/integrations/asana-workspaces', { token: 'asana-pat' }]])
    await user.selectOptions(workspace, 'g2')
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    await waitFor(() =>
      expect(postCalls()[1]).toEqual([
        'post',
        '/integrations',
        { provider: 'asana', token: 'asana-pat', workspaceGid: 'g2' },
      ]),
    )
    expect(await screen.findByRole('button', { name: 'Continue' })).toBeInTheDocument()
    expect(screen.getByText('Side project', { selector: '[data-account]' })).toBeInTheDocument()
  })

  test('Asana with a single workspace connects it straight away', async () => {
    serve((m, p, body) => {
      if (m === 'get' && p === '/integrations') return page([])
      if (m === 'post' && p === '/integrations/asana-workspaces') return page([{ id: 'g1', name: 'Acme' }])
      if (m === 'post' && p === '/integrations')
        return account('asana', 'Acme (Asana)', { workspaceGid: body.workspaceGid, workspaceName: 'Acme' })
    })
    const user = userEvent.setup()
    render(<IntegrationSetup />)
    await screen.findByRole('button', { name: 'Connect Jira' })

    await user.click(screen.getByRole('radio', { name: 'Asana' }))
    await user.click(screen.getByRole('button', { name: 'Connect Asana' }))
    await user.type(screen.getByLabelText('Personal access token'), 'asana-pat')
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    expect(await screen.findByRole('button', { name: 'Continue' })).toBeInTheDocument()
    expect(postCalls()[1]).toEqual(['post', '/integrations', { provider: 'asana', token: 'asana-pat', workspaceGid: 'g1' }])
  })
  test('a reply to an earlier tool is ignored after switching to another tool', async () => {
    const user = userEvent.setup()
    let rejectJira: (err: unknown) => void = () => {}
    api.mockImplementation((method: string, path: string) => {
      if (method === 'get' && path.endsWith('/integrations')) return Promise.resolve({ data: page([]) })
      if (method === 'post' && path.endsWith('/integrations')) {
        return new Promise((_resolve, reject) => {
          rejectJira = reject
        })
      }
      return Promise.reject(new Error(`unexpected ${method} ${path}`))
    })
    render(<IntegrationSetup />)

    await user.click(await screen.findByRole('button', { name: 'Connect Jira' }))
    await user.type(screen.getByLabelText('Site'), 'acme.atlassian.net')
    await user.type(screen.getByLabelText('Email'), 'me@acme.com')
    await user.type(screen.getByLabelText('API token'), 'tok-123')
    await user.click(screen.getByRole('button', { name: 'Connect' }))

    await user.click(screen.getByRole('radio', { name: 'Linear' }))
    await user.click(await screen.findByRole('button', { name: 'Connect Linear' }))
    rejectJira(apiError(422, 'provider_rejected', 'Jira site "acme.atlassian.net" was not found'))

    await waitFor(() => expect(screen.queryByText('Checking…')).not.toBeInTheDocument())
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByLabelText('API key')).toBeInTheDocument()
  })

  describe('?returnTo=', () => {
    afterEach(() => window.history.replaceState(null, '', '/'))

    const connectLinear = async () => {
      serve((m, p) => {
        if (m === 'get' && p === '/integrations') return page([])
        if (m === 'post' && p === '/integrations') return account('linear', 'Acme (Linear)')
      })
      const user = userEvent.setup()
      render(<IntegrationSetup />)
      await user.click(await screen.findByRole('button', { name: 'Connect Linear' }))
      await user.type(screen.getByLabelText('API key'), 'lin_api_x')
      await user.click(screen.getByRole('button', { name: 'Connect' }))
      return user
    }

    test('after connecting, it goes straight back to returnTo', async () => {
      const back = '/projects/p1/dashboard?tab=user-stories&push=1'
      window.history.replaceState(null, '', `/config?tool=linear&returnTo=${encodeURIComponent(back)}`)
      await connectLinear()
      await waitFor(() => expect(pushMock).toHaveBeenCalledWith(back))
      expect(pushMock).toHaveBeenCalledTimes(1)
    })

    test('Skip also returns to returnTo', async () => {
      window.history.replaceState(null, '', '/config?returnTo=%2Fprojects%2Fp1%2Fdashboard')
      serve((m, p) => (m === 'get' && p === '/integrations' ? page([]) : undefined))
      const user = userEvent.setup()
      render(<IntegrationSetup />)
      await screen.findByRole('button', { name: 'Connect Jira' })
      await user.click(screen.getByRole('button', { name: 'Skip' }))
      expect(pushMock).toHaveBeenCalledWith('/projects/p1/dashboard')
    })

    test.each(['https://evil.example/x', '//evil.example/x', '/\\evil.example', 'javascript:alert(1)'])(
      'an off-site returnTo (%s) is ignored',
      async (bad) => {
        window.history.replaceState(null, '', `/config?tool=linear&returnTo=${encodeURIComponent(bad)}`)
        const user = await connectLinear()
        expect(await screen.findByRole('button', { name: 'Continue' })).toBeInTheDocument()
        expect(pushMock).not.toHaveBeenCalled()
        await user.click(screen.getByRole('button', { name: 'Continue' }))
        expect(pushMock).toHaveBeenCalledWith('/')
      },
    )
  })
})
