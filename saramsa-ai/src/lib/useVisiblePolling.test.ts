import { renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useVisiblePolling } from './useVisiblePolling';

function setVisibility(state: 'visible' | 'hidden') {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state });
  document.dispatchEvent(new Event('visibilitychange'));
}

describe('useVisiblePolling', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    setVisibility('visible');
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('fetches immediately and then on every interval while the tab is visible', () => {
    const fn = vi.fn();
    renderHook(() => useVisiblePolling(fn, 30_000));
    expect(fn).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(90_000);
    expect(fn).toHaveBeenCalledTimes(4);
  });

  it('stops polling while the tab is hidden and refreshes once when it comes back', () => {
    const fn = vi.fn();
    renderHook(() => useVisiblePolling(fn, 30_000));
    setVisibility('hidden');
    vi.advanceTimersByTime(10 * 60_000);
    expect(fn).toHaveBeenCalledTimes(1);

    setVisibility('visible');
    expect(fn).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(30_000);
    expect(fn).toHaveBeenCalledTimes(3);
  });

  it('does not poll at all while disabled', () => {
    const fn = vi.fn();
    const { rerender } = renderHook(({ enabled }) => useVisiblePolling(fn, 30_000, enabled), {
      initialProps: { enabled: false },
    });
    vi.advanceTimersByTime(5 * 60_000);
    expect(fn).not.toHaveBeenCalled();

    rerender({ enabled: true });
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it('stops polling after unmount', () => {
    const fn = vi.fn();
    const { unmount } = renderHook(() => useVisiblePolling(fn, 30_000));
    unmount();
    vi.advanceTimersByTime(5 * 60_000);
    expect(fn).toHaveBeenCalledTimes(1);
  });
});
