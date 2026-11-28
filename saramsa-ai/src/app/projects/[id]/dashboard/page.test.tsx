import { describe, test, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import AES from 'crypto-js/aes'

const replaceMock = vi.fn()
const pushMock = vi.fn()
let routeId = ''
let query = new URLSearchParams()
// Next's router object is stable across renders; the page's effects rely on that.
const router = { replace: replaceMock, push: pushMock }

vi.mock('next/navigation', () => ({
  useParams: () => ({ id: routeId }),
  useRouter: () => router,
  useSearchParams: () => query,
}))

const dispatchMock = vi.fn()
type State = {
  projects: { projects: Array<{ id: string; name: string }>; loading: boolean }
  analysis: { historyLoading: boolean }
}
let state: State

vi.mock('react-redux', () => ({
  useDispatch: () => dispatchMock,
  useSelector: (select: (s: State) => unknown) => select(state),
}))

vi.mock('@/components/ui/dashboard/Dashboard', () => ({
  DashboardComponent: (props: { initialProjectId: string }) => (
    <div data-testid="dashboard">{props.initialProjectId}</div>
  ),
}))

import ProjectDashboardPage from './page'

const ID = '11d1d1ff-ec5a-4c7f-8b87-7a04d16a4c09'

function legacyEncrypt(plain: string, key = 'saramsa-ai-project-encryption-key-2024'): string {
  return AES.encrypt(plain, key).toString().replace(/\+/g, '-').replace(/\//g, '_').replace(/=/g, '')
}

beforeEach(() => {
  vi.clearAllMocks()
  query = new URLSearchParams()
  state = {
    projects: { projects: [{ id: ID, name: 'Alpha' }], loading: false },
    analysis: { historyLoading: false },
  }
})

describe('ProjectDashboardPage', () => {
  test('renders the dashboard for a UUID route', async () => {
    routeId = ID
    render(<ProjectDashboardPage />)
    expect(await screen.findByTestId('dashboard')).toHaveTextContent(ID)
    expect(replaceMock).not.toHaveBeenCalled()
  })

  test('a legacy encrypted id redirects to the UUID URL, keeping the query string', async () => {
    routeId = legacyEncrypt(ID)
    query = new URLSearchParams('analysisId=run-1&tab=work')
    render(<ProjectDashboardPage />)
    await waitFor(() =>
      expect(replaceMock).toHaveBeenCalledWith(`/projects/${ID}/dashboard/?analysisId=run-1&tab=work`),
    )
    expect(pushMock).not.toHaveBeenCalled()
  })

  test('a legacy id that does not decode shows the error screen instead of spinning', async () => {
    routeId = legacyEncrypt(ID, 'wrong-key')
    render(<ProjectDashboardPage />)
    expect(await screen.findByText(/invalid or corrupted/i)).toBeInTheDocument()
    expect(screen.queryByText(/initializing dashboard/i)).not.toBeInTheDocument()
    expect(replaceMock).not.toHaveBeenCalled()
  })

  test('an unknown project shows "not found" after the refetch comes back without it', async () => {
    routeId = '22d1d1ff-ec5a-4c7f-8b87-7a04d16a4c09'
    const { rerender } = render(<ProjectDashboardPage />)
    expect(dispatchMock).toHaveBeenCalledTimes(1) // one refetch, in case it was just created
    state = { ...state, projects: { projects: [{ id: ID, name: 'Alpha' }], loading: false } }
    rerender(<ProjectDashboardPage />)
    expect(await screen.findByText(/may have been deleted/i)).toBeInTheDocument()
    expect(screen.queryByText(/initializing dashboard/i)).not.toBeInTheDocument()
  })
})
