import { useEffect, useRef } from 'react';

/**
 * Call `fn` now and every `intervalMs`, but only while the tab is visible and
 * `enabled` is true. When a hidden tab becomes visible again, `fn` runs once
 * straight away and polling resumes.
 *
 * A background tab that keeps polling keeps the API and the database busy for
 * nobody (Neon only scales to zero after 5 minutes without queries), so every
 * timer-driven refresh in the app goes through this hook.
 */
export function useVisiblePolling(fn: () => void, intervalMs: number, enabled = true): void {
  const fnRef = useRef(fn);
  fnRef.current = fn;

  useEffect(() => {
    if (!enabled) return;
    let timer: ReturnType<typeof setInterval> | undefined;

    const stop = () => {
      if (timer !== undefined) {
        clearInterval(timer);
        timer = undefined;
      }
    };
    const start = () => {
      stop();
      fnRef.current();
      timer = setInterval(() => fnRef.current(), intervalMs);
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') start();
      else stop();
    };

    if (document.visibilityState === 'visible') start();
    document.addEventListener('visibilitychange', onVisibilityChange);
    return () => {
      stop();
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, [intervalMs, enabled]);
}
