import { describe, test, expect } from 'vitest';
import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ProjectPanel } from '@/components/projects/ProjectPanel';

function Harness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open panel
      </button>
      {open && <ProjectPanel mode={{ kind: 'create' }} accounts={{}} onClose={() => setOpen(false)} onSaved={() => {}} />}
    </>
  );
}

describe('useDialogFocus (project panel)', () => {
  test('moves focus into the panel, keeps Tab inside, and returns focus on close', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const opener = screen.getByRole('button', { name: 'Open panel' });
    await user.click(opener);
    const dialog = screen.getByRole('dialog', { name: 'New project' });
    expect(dialog.contains(document.activeElement)).toBe(true);

    for (let i = 0; i < 12; i++) await user.tab();
    expect(dialog.contains(document.activeElement)).toBe(true);
    for (let i = 0; i < 12; i++) await user.tab({ shift: true });
    expect(dialog.contains(document.activeElement)).toBe(true);

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });
});
