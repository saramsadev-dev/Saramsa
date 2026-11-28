import { describe, test, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

vi.mock('@/lib/useAuth', () => ({ useAuth: () => ({ user: null, activeWorkspace: null }) }));
vi.mock('@/lib/workspacesApi', () => ({ createInvite: vi.fn() }));

import { InvitePane } from './MembersSection';
import { avatarColor } from '@/lib/avatarColor';

describe('InvitePane', () => {
  test('counts only valid addresses and names the invalid one', async () => {
    const user = userEvent.setup();
    render(<InvitePane workspaceId="w1" onInvited={vi.fn(async () => {})} />);
    await user.type(screen.getByLabelText('Email addresses'), 'a@example.com, b@example.com, not-an-email,');
    expect(screen.getByRole('alert')).toHaveTextContent('Not a valid email address: not-an-email');
    expect(screen.getByRole('button', { name: 'Send 2 invites' })).toBeDisabled();

    await user.click(screen.getByRole('button', { name: 'Remove not-an-email' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send 2 invites' })).toBeEnabled();
  });
});

describe('avatarColor', () => {
  test('is stable for a user id', () => {
    expect(avatarColor('user-123')).toBe(avatarColor('user-123'));
  });
});
