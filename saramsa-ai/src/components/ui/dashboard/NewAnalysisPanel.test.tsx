import '@testing-library/jest-dom/vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, test, vi } from 'vitest';
import { NewAnalysisPanel } from './NewAnalysisPanel';

test('feature rediscovery is optional and explains the project-wide change', async () => {
  const change = vi.fn();
  render(<NewAnalysisPanel slack={null} file={new File(['comment'], 'feedback.txt')} onFileChange={vi.fn()}
    error={null} isAnalysing={false} onAnalyseFile={vi.fn()} onOpenSources={vi.fn()}
    rediscoverFeatures={false} onRediscoverFeaturesChange={change} />);
  const checkbox = screen.getByRole('checkbox', { name: /Discover features from this file/ });
  expect(checkbox).not.toBeChecked();
  expect(screen.getByText(/Replaces the project's current features for future analyses/)).toBeInTheDocument();
  await userEvent.click(checkbox);
  expect(change).toHaveBeenCalledWith(true);
});
