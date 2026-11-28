import { describe, test, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('next-themes', () => ({
  useTheme: () => ({ theme: 'dark', setTheme: vi.fn() }),
}))

import type { User } from '@/lib/auth'
import type { UsageSummary } from '@/lib/billingService'
import { projectIdFromPath } from '@/lib/projectRoutes'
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
    const id = '11d1d1ff-ec5a-4c7f-8b87-7a04d16a4c09'
    expect(projectIdFromPath(`/projects/${id}/dashboard/`)).toBe(id)
  })

  test('the usage ring turns orange at 80%', () => {
    const { unmount } = render(<UsageRing usage={usage(16_500, 500_000)} />)
    expect(screen.getByTestId('usage-ring')).toHaveAttribute('data-level', 'normal')
    unmount()
    render(<UsageRing usage={usage(415_000, 500_000)} />)
    const ring = screen.getByTestId('usage-ring')
    expect(ring).toHaveAttribute('data-level', 'warning')
    expect(ring.className).toContain('text-saramsa-brand')
    expect(ring).toHaveTextContent('83%')
    expect(ring).toHaveTextContent('415K / 500K')
  })

  test('over the limit the ring reads "Over limit", explains in the tooltip and links to Billing', () => {
    render(<UsageRing usage={usage(9_575_000, 500_000)} />)
    const ring = screen.getByTestId('usage-ring')
    expect(ring).toHaveAttribute('data-level', 'over')
    expect(ring).toHaveTextContent('Over limit')
    expect(ring).not.toHaveTextContent('%')
    expect(ring).toHaveAttribute(
      'title',
      'Over limit: 9,575,000 / 500,000 tokens this month\nAnalyses 9,575,000 / 500,000 · User stories 9,575,000 / 500,000',
    )
    expect(ring).toHaveAttribute('href', '/settings?tab=billing')
  })

  test('the ring tooltip also shows analyses and user-story generations used / limit', () => {
    const summary = {
      period: '2026-11',
      analysis: { used: 3, limit: 10 },
      workItemGeneration: { used: 12, limit: 1_000 },
      llmTokens: { used: 16_500, limit: 500_000 },
    } as UsageSummary
    render(<UsageRing usage={summary} />)
    const ring = screen.getByTestId('usage-ring')
    expect(ring).toHaveAttribute('title', '16,500 / 500,000 tokens this month\nAnalyses 3 / 10 · User stories 12 / 1,000')
    expect(ring).toHaveAccessibleName(
      'Token usage: 16,500 / 500,000 tokens this month. Analyses 3 / 10 · User stories 12 / 1,000. Open Billing.',
    )
    // The visible label stays compact: only the token percentage.
    expect(ring).not.toHaveTextContent('Analyses')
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
