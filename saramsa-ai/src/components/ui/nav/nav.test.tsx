import { describe, test, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('next-themes', () => ({
  useTheme: () => ({ theme: 'dark', setTheme: vi.fn() }),
}))

import { encryptProjectId } from '@/lib/encryption'
import type { User } from '@/lib/auth'
import type { UsageSummary } from '@/lib/billingService'
import { projectIdFromPath } from './project-switcher'
import { UsageRing } from './usage-ring'
import { AccountMenu } from './account-menu'

function usage(used: number, limit: number): UsageSummary {
  const quota = { used, limit }
  return { period: '2026-11', analysis: quota, workItemGeneration: quota, llmTokens: quota } as unknown as UsageSummary
}

describe('navbar', () => {
  test('the project crumb only appears inside a /projects/{id}/... route', () => {
    expect(projectIdFromPath('/projects')).toBeNull()
    expect(projectIdFromPath('/settings')).toBeNull()
    expect(projectIdFromPath(`/projects/${encryptProjectId('p1')}/dashboard/`)).toBe('p1')
  })

  test('the usage ring turns orange at 80%', () => {
    const { unmount } = render(<UsageRing usage={usage(16_500, 500_000)} />)
    expect(screen.getByTestId('usage-ring')).toHaveAttribute('data-level', 'normal')
    unmount()
    render(<UsageRing usage={usage(415_000, 500_000)} />)
    const ring = screen.getByTestId('usage-ring')
    expect(ring).toHaveAttribute('data-level', 'warning')
    expect(ring.className).toContain('text-orange-500')
    expect(ring).toHaveTextContent('83%')
  })

  test('the avatar menu shows the email and logs out', async () => {
    const onLogout = vi.fn()
    const user = { id: 'u1', email: 'admin@saramsa.local', firstName: 'Dev', lastName: 'Admin' } as unknown as User
    render(<AccountMenu user={user} usage={usage(415_000, 500_000)} onLogout={onLogout} />)
    await userEvent.click(screen.getByRole('button', { name: 'Account: Dev Admin' }))
    const menu = screen.getByRole('menu', { name: 'Account' })
    expect(within(menu).getByText('admin@saramsa.local')).toBeInTheDocument()
    await userEvent.click(within(menu).getByRole('menuitem', { name: 'Log out' }))
    expect(onLogout).toHaveBeenCalledTimes(1)
  })
})
