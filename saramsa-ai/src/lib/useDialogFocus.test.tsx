import { describe, test, expect } from 'vitest';
import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { FeaturePanel } from '@/components/ui/dashboard/FeaturePanel';
import type { FeatureSentiment } from '@/types/analysis';

const feature = {
  featureId: 'f1',
  name: 'Search',
  description: '',
  sentiment: { positive: 50, negative: 50, neutral: 0 },
  sentiment_counts: { positive: 1, negative: 0, neutral: 0 },
  keywords: [],
  comment_count: 1,
} as FeatureSentiment;

function Harness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open feature
      </button>
      {open && <FeaturePanel feature={feature} workItems={[]} onClose={() => setOpen(false)} />}
    </>
  );
}

describe('useDialogFocus (feature panel)', () => {
  test('moves focus into the panel, keeps Tab inside, and returns focus on close', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const opener = screen.getByRole('button', { name: 'Open feature' });
    await user.click(opener);
    const dialog = screen.getByRole('dialog', { name: 'Search' });
    expect(dialog.contains(document.activeElement)).toBe(true);

    await user.tab();
    expect(dialog.contains(document.activeElement)).toBe(true);
    await user.tab({ shift: true });
    await user.tab({ shift: true });
    expect(dialog.contains(document.activeElement)).toBe(true);

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  test('says "1 mention", not "1 mentions"', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole('button', { name: 'Open feature' }));
    expect(screen.getByRole('dialog').textContent).toMatch(/1 mention ·/);
  });
});
