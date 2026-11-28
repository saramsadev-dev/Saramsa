import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const resetMock = vi.fn();
vi.mock('@/lib/auth', () => ({ requestPasswordReset: (email: string) => resetMock(email) }));
vi.mock('@/lib/useAuth', () => ({
  useAuth: () => ({
    user: { id: 'u1', email: 'me@example.com', firstName: 'Me', lastName: 'Person' },
    refreshUser: vi.fn(),
    logout: vi.fn(),
  }),
}));
vi.mock('@/lib/apiRequest', () => ({ apiRequest: vi.fn(), getApiErrorMessage: (_e: unknown, f: string) => f }));

import { AccountSection } from './AccountSection';

beforeEach(() => resetMock.mockReset().mockResolvedValue(undefined));

describe('AccountSection password reset', () => {
  test('asks before sending, then confirms it was sent', async () => {
    const user = userEvent.setup();
    render(<AccountSection />);
    await user.click(screen.getByRole('button', { name: 'Email me a password reset link' }));
    expect(resetMock).not.toHaveBeenCalled();
    expect(screen.getByText(/Send a reset link to/)).toHaveTextContent('me@example.com');

    await user.click(screen.getByRole('button', { name: 'Send link' }));
    expect(resetMock).toHaveBeenCalledWith('me@example.com');
    expect(await screen.findByRole('status')).toHaveTextContent('Reset link sent to me@example.com');
  });

  test('Cancel backs out without sending', async () => {
    const user = userEvent.setup();
    render(<AccountSection />);
    await user.click(screen.getByRole('button', { name: 'Email me a password reset link' }));
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(resetMock).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Email me a password reset link' })).toBeInTheDocument();
  });
});
