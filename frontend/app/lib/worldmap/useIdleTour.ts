import { useEffect, useRef } from 'react';

type IdleTourOptions = {
  /** ISO2 of every country the tour may show; an empty list disables it. */
  countries: string[];
  /** ISO2 of the country shown now, so a pick never repeats it; null when none. */
  current: string | null;
  /** Called with the next country when the tour advances. */
  onPick: (iso2: string) => void;
  /** Idle time before the tour starts, in ms. */
  startDelayMs?: number;
  /** Time between picks once the tour is running, in ms. */
  intervalMs?: number;
  /** The tour's switch (the header's play button). */
  enabled: boolean;
};

/**
 * What counts as the visitor using the page: any of these stops the tour and restarts the idle clock.
 * The tour's own map pans do not fire them on `window`, so it never mistakes its own motion for activity.
 */
const INTERACTION_EVENTS = ['pointerdown', 'mousemove', 'keydown', 'wheel', 'touchstart'] as const;

/**
 * The slideshow: after `startDelayMs` without interaction it shows a random country (never the current one),
 * then another every `intervalMs`. Any real interaction stops it and restarts the idle clock; it also waits
 * while the tab is hidden. Carried over from the dashboard's first version (its `useIdleTour`).
 */
export function useIdleTour({ countries, current, onPick, startDelayMs = 5000, intervalMs = 40000, enabled }: IdleTourOptions): void {
  // The inputs are read through refs so the listeners attach once, not again after every pick.
  const countriesRef = useRef(countries);
  const currentRef = useRef(current);
  const onPickRef = useRef(onPick);
  countriesRef.current = countries;
  currentRef.current = current;
  onPickRef.current = onPick;

  useEffect(() => {
    if (!enabled) return;

    let startTimer: number | undefined;
    let cycleTimer: number | undefined;

    const pickNext = () => {
      const list = countriesRef.current;
      if (list.length === 0) return;
      const pool = list.length > 1 ? list.filter((iso2) => iso2 !== currentRef.current) : list;
      const next = pool[Math.floor(Math.random() * pool.length)];
      if (next) onPickRef.current(next);
    };

    const stopCycle = () => {
      window.clearInterval(cycleTimer);
      cycleTimer = undefined;
    };

    const startCycle = () => {
      pickNext();
      cycleTimer = window.setInterval(pickNext, intervalMs);
    };

    /** Stop any running tour and start the idle clock again. */
    const resetIdle = () => {
      stopCycle();
      window.clearTimeout(startTimer);
      startTimer = window.setTimeout(startCycle, startDelayMs);
    };

    const onVisibility = () => {
      if (document.hidden) {
        // Nothing moves while the tab is hidden, so countries do not change unseen.
        stopCycle();
        window.clearTimeout(startTimer);
        startTimer = undefined;
      } else {
        resetIdle();
      }
    };

    for (const event of INTERACTION_EVENTS) window.addEventListener(event, resetIdle, { passive: true });
    document.addEventListener('visibilitychange', onVisibility);
    resetIdle();

    return () => {
      for (const event of INTERACTION_EVENTS) window.removeEventListener(event, resetIdle);
      document.removeEventListener('visibilitychange', onVisibility);
      stopCycle();
      window.clearTimeout(startTimer);
    };
  }, [enabled, startDelayMs, intervalMs]);
}
