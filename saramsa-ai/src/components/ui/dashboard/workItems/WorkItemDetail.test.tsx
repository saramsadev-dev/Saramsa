import { describe, test, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { WorkItem } from '@/types/api';
import { WorkItemDetail } from './WorkItemDetail';

vi.mock('@/lib/workItemsApi', () => ({ rewriteWorkItem: vi.fn() }));

const item = {
  id: 'w1',
  title: 'Original title',
  description: 'Original description',
  acceptanceCriteria: 'First criterion',
  priority: 'high',
  type: 'bug',
  status: 'pending',
  pushStatus: 'not_pushed',
  evidence: [],
} as unknown as WorkItem;

function setup(edited = false) {
  const onSave = vi.fn(async () => true);
  const onWindowKey = vi.fn();
  window.addEventListener('keydown', onWindowKey);
  const utils = render(
    <WorkItemDetail
      projectId="p1"
      item={item}
      feature="Search"
      canEdit
      edited={edited}
      rewriteOpen={false}
      onRewriteOpenChange={vi.fn()}
      onSave={onSave}
    />,
  );
  return { ...utils, onSave, onWindowKey };
}

describe('WorkItemDetail editing', () => {
  test('Escape in the title reverts it and does not save', async () => {
    const user = userEvent.setup();
    const { onSave, onWindowKey } = setup();
    const title = screen.getByLabelText('Title');
    await user.click(title);
    await user.clear(title);
    await user.type(title, 'Changed');
    await user.keyboard('{Escape}');
    expect(title).toHaveValue('Original title');
    expect(title).not.toHaveFocus();
    expect(onSave).not.toHaveBeenCalled();
    // The review's window-level Escape handler never sees it.
    expect(onWindowKey.mock.calls.some(([e]) => (e as KeyboardEvent).key === 'Escape')).toBe(false);
    window.removeEventListener('keydown', onWindowKey);
  });

  test('Escape in the description reverts it and does not save', async () => {
    const user = userEvent.setup();
    const { onSave } = setup();
    const desc = screen.getByLabelText('Description');
    await user.click(desc);
    await user.type(desc, ' more');
    await user.keyboard('{Escape}');
    expect(desc).toHaveValue('Original description');
    expect(onSave).not.toHaveBeenCalled();
  });

  test('Escape in a criterion reverts the list and does not save', async () => {
    const user = userEvent.setup();
    const { onSave } = setup();
    const line = screen.getByLabelText('Acceptance criterion 1');
    await user.click(line);
    await user.type(line, ' extra');
    await user.keyboard('{Escape}');
    expect(line).toHaveValue('First criterion');
    expect(onSave).not.toHaveBeenCalled();
  });

  test('leaving the title with a change still saves it', async () => {
    const user = userEvent.setup();
    const { onSave } = setup();
    const title = screen.getByLabelText('Title');
    await user.click(title);
    await user.type(title, '!');
    await user.tab();
    expect(onSave).toHaveBeenCalledWith({ title: 'Original title!' });
  });

  test('the AI draft badge hides once the item was edited', () => {
    const { unmount } = setup(false);
    expect(screen.getByText('AI draft')).toBeInTheDocument();
    unmount();
    setup(true);
    expect(screen.queryByText('AI draft')).not.toBeInTheDocument();
  });
});
