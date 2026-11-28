import { describe, test, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

// ─── Mocks ──────────────────────────────────────────────────────────────────
// The login page pulls in many things that don't make sense in a unit test:
// the Next router, search params, the useAuth hook, animations, dynamic imports.
// We replace each with a minimal fake so we can focus on the FORM behavior.

const pushMock = vi.fn()
const loginMock = vi.fn()

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: pushMock }),
  useSearchParams: () => new URLSearchParams(),  // no invite token
}))

vi.mock('@/lib/useAuth', () => ({
  useAuth: () => ({ login: loginMock }),
}))

vi.mock('@/lib/apiRequest', () => ({
  apiRequest: vi.fn().mockResolvedValue({ data: { projects: [] } }),
}))

vi.mock('@/lib/auth', () => ({
  acceptInviteAsLoggedInUser: vi.fn(),
}))

// next/dynamic returns a component that renders a placeholder.
// In tests we don't care about the actual logo/theme toggle visuals.
vi.mock('next/dynamic', () => ({
  default: () => () => null,
}))

// framer-motion has SSR quirks; replace its `motion.X` with plain divs/spans.
vi.mock('framer-motion', () => ({
  motion: new Proxy(
    {},
    { get: () => (props: any) => <div {...props} /> }
  ),
}))

// Animation components used inside the page — render nothing.
vi.mock('@/components/ui/animations', () => ({
  DataStream: () => null,
  TaskCards: () => null,
  AIProcessing: () => null,
}))

// ─── System under test (imported AFTER mocks so they take effect) ───────────
import LoginPage from './page'
import { apiRequest } from '@/lib/apiRequest'

beforeEach(() => {
  vi.clearAllMocks()
})

describe('LoginPage — rendering', () => {
  test('renders email and password fields plus a Sign in button', async () => {
    render(<LoginPage />)

    // Wait for the inner Suspense to mount the form
    expect(await screen.findByLabelText(/email address/i)).toBeInTheDocument()
    expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /sign in/i })).toBeInTheDocument()
  })

  test('the forgot-password link uses the AA brand text colour', async () => {
    render(<LoginPage />)
    const link = await screen.findByRole('link', { name: 'Forgot password?' })
    expect(link.className).toContain('text-saramsa-brand-text')
  })

  test('the password visibility toggle is a named button', async () => {
    const user = userEvent.setup()
    render(<LoginPage />)
    const toggle = await screen.findByRole('button', { name: 'Show password' })
    expect(screen.getByLabelText(/^password$/i)).toHaveAttribute('type', 'password')
    await user.click(toggle)
    expect(screen.getByRole('button', { name: 'Hide password' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByLabelText(/^password$/i)).toHaveAttribute('type', 'text')
  })

  test('a server error is announced as an alert', async () => {
    loginMock.mockResolvedValue({ success: false, error: 'Invalid credentials' })
    const user = userEvent.setup()
    render(<LoginPage />)
    await user.type(await screen.findByLabelText(/email address/i), 'a@b.com')
    await user.type(screen.getByLabelText(/^password$/i), 'secret123')
    await user.click(screen.getByRole('button', { name: /sign in/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid credentials')
  })
})

describe('LoginPage — client-side validation (zod)', () => {
  test('shows error when email is invalid', async () => {
    const user = userEvent.setup()
    render(<LoginPage />)

    // `foo@bar` passes HTML5 type="email" (which jsdom enforces) but fails
    // zod's stricter .email() format check — exactly what we want to verify.
    const emailInput = await screen.findByLabelText(/email address/i)
    await user.type(emailInput, 'foo@bar')
    await user.type(screen.getByLabelText(/^password$/i), 'secret123')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    expect(
      await screen.findByText(/please enter a valid email address/i)
    ).toBeInTheDocument()
    expect(loginMock).not.toHaveBeenCalled()
  })

  test('shows error when password is too short', async () => {
    const user = userEvent.setup()
    render(<LoginPage />)

    await user.type(
      await screen.findByLabelText(/email address/i),
      'a@b.com'
    )
    await user.type(screen.getByLabelText(/^password$/i), 'short')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    expect(
      await screen.findByText(/password must be at least 6 characters/i)
    ).toBeInTheDocument()
    expect(loginMock).not.toHaveBeenCalled()
  })
})

describe('LoginPage — submit flow', () => {
  test('calls login() with the form values on submit', async () => {
    loginMock.mockResolvedValue({ success: true })
    const user = userEvent.setup()
    render(<LoginPage />)

    await user.type(
      await screen.findByLabelText(/email address/i),
      'lathiesh@corvusapp.com'
    )
    await user.type(screen.getByLabelText(/^password$/i), 'secret123')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    await waitFor(() => {
      expect(loginMock).toHaveBeenCalledWith({
        email: 'lathiesh@corvusapp.com',
        password: 'secret123',
      })
    })
  })

  test('shows server error message when login fails', async () => {
    loginMock.mockResolvedValue({
      success: false,
      error: 'Invalid email or password.',
    })
    const user = userEvent.setup()
    render(<LoginPage />)

    await user.type(
      await screen.findByLabelText(/email address/i),
      'a@b.com'
    )
    await user.type(screen.getByLabelText(/^password$/i), 'wrongpass')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    expect(
      await screen.findByText(/invalid email or password\./i)
    ).toBeInTheDocument()
  })
})

describe('LoginPage — routing after login', () => {
  async function logIn(integrations: Array<{ provider: string }>) {
    loginMock.mockResolvedValue({ success: true })
    ;(apiRequest as unknown as ReturnType<typeof vi.fn>).mockImplementation(async (_method: string, path: string) =>
      path.includes('integration') ? { data: { items: integrations } } : { data: { items: [] } },
    )
    const user = userEvent.setup()
    render(<LoginPage />)
    await user.type(await screen.findByLabelText(/email address/i), 'a@b.com')
    await user.type(screen.getByLabelText(/^password$/i), 'secret123')
    await user.click(screen.getByRole('button', { name: /sign in/i }))
  }

  test.each(['jira', 'linear', 'asana', 'azure'])('with no projects but a %s connection, goes home', async (provider) => {
    await logIn([{ provider }])
    await waitFor(() => expect(pushMock).toHaveBeenCalledWith('/'))
  })

  test('with no projects and no work item tool (Slack only), goes to setup', async () => {
    await logIn([{ provider: 'slack' }])
    await waitFor(() => expect(pushMock).toHaveBeenCalledWith('/config/'))
  })
})
