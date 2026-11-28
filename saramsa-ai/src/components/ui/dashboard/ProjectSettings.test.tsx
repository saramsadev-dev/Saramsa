import { describe, test, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Provider } from 'react-redux'
import { configureStore } from '@reduxjs/toolkit'
import rootReducer from '@/store/rootReducer'

let query = new URLSearchParams()
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => query,
}))

vi.mock('@/lib/apiRequest', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiRequest')>()),
  apiRequest: vi.fn(),
}))

import { apiRequest } from '@/lib/apiRequest'
import { ProjectSettings, parseSettingsSection } from './ProjectSettings'

const api = apiRequest as unknown as ReturnType<typeof vi.fn>
const page = (items: unknown[]) => ({ items, total: items.length, limit: 50, offset: 0 })

const RULES = {
  requireAcceptanceCriteria: true,
  minAcceptanceCriteriaLength: 20,
  requirePriority: true,
  requireTags: false,
  minDescriptionLength: 30,
  allowPushWithWarnings: false,
}

function project(role: string, overrides: Record<string, unknown> = {}) {
  return {
    id: 'p1',
    workspaceId: 'w1',
    name: 'Checkout App',
    description: 'Feedback about checkout',
    status: 'active',
    externalLinks: [],
    role,
    lastViewedAt: null,
    canDelete: role === 'owner' || role === 'admin',
    createdAt: '2026-11-01T00:00:00Z',
    updatedAt: '2026-11-01T00:00:00Z',
    ...overrides,
  }
}

type Route = (method: string, path: string, body?: Record<string, unknown>) => unknown

function serve(role: string, extra: Route = () => undefined) {
  api.mockImplementation(async (method: string, path: string, body?: Record<string, unknown>) => {
    const custom = extra(method, path, body)
    if (custom instanceof Error) throw custom
    if (custom !== undefined) return { data: custom }
    if (method === 'get' && path === '/projects/p1') return { data: project(role) }
    if (method === 'get' && path === '/projects/p1/work-item-quality-rules') return { data: RULES }
    if (method === 'get') return { data: page([]) }
    throw new Error(`unexpected ${method} ${path}`)
  })
}

function renderSettings(props: Partial<Parameters<typeof ProjectSettings>[0]> = {}) {
  const store = configureStore({ reducer: rootReducer, middleware: (g) => g({ serializableCheck: false }) })
  return render(
    <Provider store={store}>
      <ProjectSettings projectId="p1" {...props} />
    </Provider>,
  )
}

const navButton = (name: string) => screen.getByRole('button', { name })

beforeEach(() => {
  vi.clearAllMocks()
  query = new URLSearchParams()
})

describe('parseSettingsSection', () => {
  test('accepts known sections only', () => {
    expect(parseSettingsSection('sources')).toBe('sources')
    expect(parseSettingsSection('quality')).toBe('quality')
    expect(parseSettingsSection('bogus')).toBeNull()
    expect(parseSettingsSection(null)).toBeNull()
  })
})

describe('ProjectSettings', () => {
  test('?section=sources opens on Feedback sources', async () => {
    query = new URLSearchParams('tab=settings&section=sources')
    serve('admin')
    renderSettings()
    expect(await screen.findByRole('heading', { name: 'Feedback sources' })).toBeInTheDocument()
    expect(navButton('Feedback sources')).toHaveAttribute('aria-current', 'page')
  })

  test('initialSection wins over ?section=', async () => {
    query = new URLSearchParams('section=members')
    serve('admin')
    renderSettings({ initialSection: 'sources' })
    expect(await screen.findByRole('heading', { name: 'Feedback sources' })).toBeInTheDocument()
  })

  test('opening a section reports it, so the page can put it in the URL', async () => {
    serve('admin')
    const onSectionChange = vi.fn()
    const user = userEvent.setup()
    renderSettings({ onSectionChange })
    await screen.findByRole('heading', { name: 'General' })
    await user.click(navButton('Feedback sources'))
    expect(onSectionChange).toHaveBeenCalledWith('sources')
    expect(await screen.findByRole('heading', { name: 'Feedback sources' })).toBeInTheDocument()
  })

  test('an unknown ?section= falls back to General', async () => {
    query = new URLSearchParams('section=nope')
    serve('admin')
    renderSettings()
    expect(await screen.findByRole('heading', { name: 'General' })).toBeInTheDocument()
  })

  test('the description is a textarea with a counter near the 5000 limit', async () => {
    serve('admin', (m, p, body) => (m === 'patch' && p === '/projects/p1' ? project('admin', body) : undefined))
    const user = userEvent.setup()
    renderSettings()
    const description = (await screen.findByLabelText('Description')) as HTMLTextAreaElement
    expect(description.tagName).toBe('TEXTAREA')
    expect(description).toHaveAttribute('maxLength', '5000')
    expect(screen.queryByText(/\/ 5,000/)).not.toBeInTheDocument()

    fireEvent.change(description, { target: { value: 'x'.repeat(4600) } })
    expect(screen.getByText('4,600 / 5,000')).toBeInTheDocument()
    expect(description).toHaveAccessibleDescription('4,600 / 5,000')

    fireEvent.change(description, { target: { value: 'Line one\nLine two' } })
    expect(screen.queryByText(/\/ 5,000/)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith('patch', '/projects/p1', { name: 'Checkout App', description: 'Line one\nLine two' }),
    )
  })

  test('admins edit and save the quality rules', async () => {
    serve('admin', (m, p, body) => (m === 'put' && p === '/projects/p1/work-item-quality-rules' ? body : undefined))
    const user = userEvent.setup()
    renderSettings()
    await user.click(await screen.findByRole('button', { name: 'Quality rules' }))

    const save = await screen.findByRole('button', { name: 'Save' })
    expect(screen.getByLabelText('Require acceptance criteria')).toBeChecked()
    expect(screen.getByLabelText('Minimum acceptance criteria length')).toHaveValue(20)
    expect(screen.getByLabelText('Minimum description length')).toHaveValue(30)
    expect(screen.getByLabelText('Require tags')).not.toBeChecked()
    expect(save).toBeDisabled()

    await user.click(screen.getByLabelText('Require tags'))
    await user.click(screen.getByLabelText('Allow sending with warnings'))
    fireEvent.change(screen.getByLabelText('Minimum description length'), { target: { value: '50' } })
    expect(save).toBeEnabled()
    await user.click(save)

    await waitFor(() =>
      expect(api).toHaveBeenCalledWith('put', '/projects/p1/work-item-quality-rules', {
        ...RULES,
        requireTags: true,
        allowPushWithWarnings: true,
        minDescriptionLength: 50,
      }),
    )
    await waitFor(() => expect(save).toBeDisabled())
  })

  test('turning off acceptance criteria disables its minimum length', async () => {
    serve('owner')
    const user = userEvent.setup()
    renderSettings({ initialSection: 'quality' })
    const ac = await screen.findByLabelText('Require acceptance criteria')
    await user.click(ac)
    expect(screen.getByLabelText('Minimum acceptance criteria length')).toBeDisabled()
  })

  test('a failed save shows the error', async () => {
    const err = new Error('Request failed with status code 422') as Error & { response?: unknown }
    err.response ={ status: 422, data: { error: { code: 'validation_error', message: 'Bad rules', details: null } } }
    serve('admin', (m, p) => (m === 'put' && p === '/projects/p1/work-item-quality-rules' ? err : undefined))
    const user = userEvent.setup()
    renderSettings({ initialSection: 'quality' })
    await user.click(await screen.findByLabelText('Require tags'))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Bad rules')
  })

  test('editors do not see Quality rules, even when asked for it', async () => {
    serve('editor')
    renderSettings({ initialSection: 'quality' })
    expect(await screen.findByRole('heading', { name: 'General' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Quality rules' })).not.toBeInTheDocument()
    expect(api).not.toHaveBeenCalledWith('get', '/projects/p1/work-item-quality-rules')
  })
})
