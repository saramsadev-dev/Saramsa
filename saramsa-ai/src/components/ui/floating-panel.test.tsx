import { describe, test, expect, vi } from 'vitest';
import { useRef, useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { FloatingPanel } from './floating-panel';

function Menu({ onPick }: { onPick: (v: string) => void }) {
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLButtonElement | null>(null);
  const pick = (v: string) => {
    setOpen(false);
    onPick(v);
  };
  return (
    <>
      <button ref={anchor} type="button" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        Open
      </button>
      <button type="button">After</button>
      {open && (
        <FloatingPanel anchorRef={anchor} onClose={() => setOpen(false)} role="menu" aria-label="Things">
          <button type="button" role="menuitem" onClick={() => pick('one')}>
            One
          </button>
          <button type="button" role="menuitem" disabled>
            Disabled
          </button>
          <button type="button" role="menuitem" onClick={() => pick('two')}>
            Two
          </button>
          <a href="#three" role="menuitem" onClick={(e) => { e.preventDefault(); pick('three'); }}>
            Three
          </a>
        </FloatingPanel>
      )}
    </>
  );
}

const item = (name: string) => screen.getByRole('menuitem', { name });

describe('FloatingPanel menu keyboard', () => {
  test('opening focuses the first item; arrows, Home and End move and wrap, skipping disabled items', async () => {
    const user = userEvent.setup();
    render(<Menu onPick={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    expect(item('One')).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    expect(item('Two')).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    expect(item('Three')).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    expect(item('One')).toHaveFocus();
    await user.keyboard('{ArrowUp}');
    expect(item('Three')).toHaveFocus();
    await user.keyboard('{Home}');
    expect(item('One')).toHaveFocus();
    await user.keyboard('{End}');
    expect(item('Three')).toHaveFocus();
  });

  test('Enter and Space activate the focused item, including links', async () => {
    const user = userEvent.setup();
    const onPick = vi.fn();
    render(<Menu onPick={onPick} />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    await user.keyboard('{ArrowDown}{Enter}');
    expect(onPick).toHaveBeenLastCalledWith('two');
    await user.click(screen.getByRole('button', { name: 'Open' }));
    await user.keyboard('{End} ');
    expect(onPick).toHaveBeenLastCalledWith('three');
    expect(onPick).toHaveBeenCalledTimes(2);
  });

  test('Escape closes and returns focus to the trigger', async () => {
    const user = userEvent.setup();
    render(<Menu onPick={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open' })).toHaveFocus();
  });

  test('Tab closes the menu and returns focus to the trigger', async () => {
    const user = userEvent.setup();
    render(<Menu onPick={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    await user.tab();
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open' })).toHaveFocus();
  });
});
